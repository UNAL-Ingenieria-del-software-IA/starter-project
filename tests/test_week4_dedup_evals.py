"""Suite offline de la Semana 4: evaluaciones de duplicados (spec 011, E1–E9).

Recorre la cadena corpus → guarda de `EVAL_DATABASE_URL` → dataset golden → scorers → juez →
reporte Markdown sin Gemini, Docker, PostgreSQL ni servidor MLflow: una fixture `autouse`
bloquea la red y limpia el entorno (FR-002), de modo que cualquier llamada externa
accidental hace fallar la prueba.
"""

from __future__ import annotations

import json
import socket
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List

import psycopg
import pytest
from mlflow.entities import Feedback

from evals.inspect_eval import CaseReport, FeedbackReport, RunReport, render_experiment_markdown
from evals.run_dedup_eval import DEFAULT_DATASET_PATH, load_dedup_dataset
from evals.scorers.dedup_scorers import (
    JUDGE_NAME,
    STRATEGY_AGENT,
    STRATEGY_FALLBACK,
    STRATEGY_SHORT_CIRCUIT,
    build_dedup_rationale_judge,
    duplicate_decision_exact,
    short_circuit_strategy,
)
from evals.seed_corpus import (
    CANONICAL_IDS,
    EXCLUDED_IDS,
    EvalSeedError,
    load_eval_corpus,
    load_seed_corpus,
    resolve_eval_database_url,
    seed_eval_corpus,
)
from tests.doubles import InMemoryIncidentRepository, InMemorySemanticSearch

RUNTIME_URL = "postgresql://incidentops:incidentops@127.0.0.1:5433/incidentops"
EVAL_URL_5433 = "postgresql://incidentops:incidentops@127.0.0.1:5433/incidentops_eval"
EVAL_URL_5434 = "postgresql://incidentops:incidentops@127.0.0.1:5434/incidentops_eval"

_ISOLATED_ENV = (
    "GEMINI_API_KEY",
    "GEMINI_JUDGE_MODEL",
    "MLFLOW_TRACKING_URI",
    "DATABASE_URL",
    "EVAL_DATABASE_URL",
)

POSITIVE_CATEGORIES = {"Duplicado léxico", "Duplicado parafraseado"}
NEGATIVE_CATEGORIES = {"Trampa falso positivo", "Incidente único"}


def _no_network(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("sin red: la suite de la Semana 4 es 100 % offline")


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-002: red bloqueada y entorno limpio en todas las pruebas de este archivo."""
    monkeypatch.setattr(socket.socket, "connect", _no_network)
    monkeypatch.setattr(psycopg, "connect", _no_network)
    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    for name in _ISOLATED_ENV:
        monkeypatch.delenv(name, raising=False)


# -- H1: corpus -----------------------------------------------------------------------------


def test_bdd_e1_carga_ocho_canonicos_sin_consultas() -> None:
    """E1. Given sample_incidents.json When load_seed_corpus() Then 8 canónicos sin INC-1006/1008."""
    assert load_seed_corpus is load_eval_corpus

    corpus = load_seed_corpus()

    ids = [item.incident.incident_id for item in corpus]
    assert len(corpus) == 8
    assert tuple(ids) == CANONICAL_IDS
    assert set(EXCLUDED_IDS) == {"INC-1006", "INC-1008"}
    assert not set(ids) & set(EXCLUDED_IDS)
    for item in corpus:
        assert item.incident.status == "OPEN"
        assert item.incident.resolved_at is None
        assert item.raw_text.strip()


def test_bdd_e2_siembra_en_dobles_en_memoria() -> None:
    """E2. Given repositorio y tienda en memoria When seed_eval_corpus Then 8 guardados e indexados."""
    repository = InMemoryIncidentRepository()
    store = InMemorySemanticSearch()

    seeded = seed_eval_corpus(repository, store)

    assert seeded == list(CANONICAL_IDS)
    assert store.index_calls == 8
    for item in load_seed_corpus():
        stored = repository.get_incident(item.incident.incident_id)
        assert stored is not None
        assert stored.title == item.incident.title
        assert stored.severity == item.incident.severity
        assert stored.component == item.incident.component
        assert stored.duplicate_group_key == item.incident.duplicate_group_key
    assert repository.get_incident("INC-1006") is None
    assert repository.get_incident("INC-1008") is None

    only_repository = InMemoryIncidentRepository()
    assert seed_eval_corpus(only_repository) == list(CANONICAL_IDS)
    assert seed_eval_corpus(only_repository) == list(CANONICAL_IDS)  # upsert: idempotente
    assert len(only_repository.list_active_incidents()) == 8


# -- H2: guarda de EVAL_DATABASE_URL --------------------------------------------------------


@pytest.mark.parametrize("eval_url", [EVAL_URL_5433, EVAL_URL_5434])
def test_bdd_e3_acepta_la_base_de_evaluacion(eval_url: str) -> None:
    """E3. Given DATABASE_URL operativa When EVAL_DATABASE_URL es *_eval Then se devuelve recortada."""
    environ = {"EVAL_DATABASE_URL": f"  {eval_url}  ", "DATABASE_URL": RUNTIME_URL}

    assert resolve_eval_database_url(environ) == eval_url


@pytest.mark.parametrize(
    ("environ", "code"),
    [
        ({"EVAL_DATABASE_URL": RUNTIME_URL}, "eval_database_name"),
        (
            {"EVAL_DATABASE_URL": "postgresql://incidentops:incidentops@127.0.0.1:5434/incidentops"},
            "eval_database_name",
        ),
        ({"EVAL_DATABASE_URL": "", "DATABASE_URL": RUNTIME_URL}, "eval_database_url_missing"),
        ({"EVAL_DATABASE_URL": "   ", "DATABASE_URL": RUNTIME_URL}, "eval_database_url_missing"),
        ({"DATABASE_URL": RUNTIME_URL}, "eval_database_url_missing"),
        ({"EVAL_DATABASE_URL": EVAL_URL_5434, "DATABASE_URL": EVAL_URL_5434}, "eval_database_is_runtime"),
    ],
    ids=["operativa-5433", "operativa-5434", "vacia", "espacios", "ausente", "igual-a-runtime"],
)
def test_bdd_e4_rechaza_base_operativa_o_vacia(environ: Dict[str, str], code: str) -> None:
    """E4. Given una URL operativa, vacía o igual al runtime When se resuelve Then ValueError."""
    with pytest.raises(ValueError) as caught:
        resolve_eval_database_url(environ)

    error = caught.value
    assert isinstance(error, EvalSeedError)
    assert error.code == code
    text = str(error)
    assert text.startswith(f"[{code}] EVAL_DATABASE_URL: ")
    for secret in ("postgresql://", "incidentops:incidentops", "127.0.0.1"):
        assert secret not in text


# -- H3: dataset golden ---------------------------------------------------------------------


def test_bdd_e5_golden_ocho_casos_balanceados() -> None:
    """E5. Given dedup_golden.json When se lee Then 8 casos válidos, 2 por cada una de 4 categorías."""
    cases: List[Dict[str, Any]] = json.loads(DEFAULT_DATASET_PATH.read_text(encoding="utf-8"))

    assert len(cases) == 8
    assert len({case["case_id"] for case in cases}) == 8
    assert len({case["inputs"]["incident_id"] for case in cases}) == 8
    assert Counter(case["category"] for case in cases) == {
        "Duplicado léxico": 2,
        "Duplicado parafraseado": 2,
        "Trampa falso positivo": 2,
        "Incidente único": 2,
    }
    for case in cases:
        inputs, expectations = case["inputs"], case["expectations"]
        assert set(inputs) == {"incident_id", "title", "raw_text", "duplicate_group_key"}
        assert all(isinstance(value, str) and value.strip() for value in inputs.values())
        assert {"is_duplicate", "duplicate_of", "expected_agent_strategy", "notes"} <= set(expectations)
        assert inputs["incident_id"] not in CANONICAL_IDS
        assert expectations["expected_agent_strategy"] in {STRATEGY_AGENT, STRATEGY_SHORT_CIRCUIT}
        if case["category"] in POSITIVE_CATEGORIES:
            assert expectations["is_duplicate"] is True
            assert expectations["duplicate_of"]
            assert set(expectations["duplicate_of"]) <= set(CANONICAL_IDS)
        else:
            assert case["category"] in NEGATIVE_CATEGORIES
            assert expectations["is_duplicate"] is False
            assert expectations["duplicate_of"] == []

    assert len(load_dedup_dataset()) == 8


# -- H4: scorers y juez ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("outputs", "expectations", "value"),
    [
        (
            {"is_duplicate": True, "duplicate_of": ["INC-1001"]},
            {"is_duplicate": True, "duplicate_of": ["INC-1001"]},
            "yes",
        ),
        ({"is_duplicate": False, "duplicate_of": []}, {"is_duplicate": False, "duplicate_of": []}, "yes"),
        ({"is_duplicate": False, "duplicate_of": []}, {"is_duplicate": True, "duplicate_of": ["INC-1003"]}, "no"),
        ({"is_duplicate": True, "duplicate_of": ["INC-1005"]}, {"is_duplicate": False, "duplicate_of": []}, "no"),
        (
            {"is_duplicate": True, "duplicate_of": ["INC-1001", "INC-1005"]},
            {"is_duplicate": True, "duplicate_of": ["INC-1001"]},
            "no",
        ),
    ],
    ids=["positivo-ok", "negativo-ok", "falso-negativo", "falso-positivo", "ids-sobrantes"],
)
def test_bdd_e6_duplicate_decision_exact(outputs: dict, expectations: dict, value: str) -> None:
    """E6. Given salidas y expectativas When duplicate_decision_exact Then Feedback yes/no."""
    feedback = duplicate_decision_exact(outputs=outputs, expectations=expectations)

    assert isinstance(feedback, Feedback)
    assert feedback.value == value
    assert feedback.rationale


@pytest.mark.parametrize(
    ("expected", "got", "value"),
    [
        (STRATEGY_AGENT, STRATEGY_AGENT, "yes"),
        (STRATEGY_SHORT_CIRCUIT, STRATEGY_SHORT_CIRCUIT, "yes"),
        (STRATEGY_SHORT_CIRCUIT, STRATEGY_AGENT, "no"),
        (STRATEGY_AGENT, STRATEGY_SHORT_CIRCUIT, "no"),
        (STRATEGY_AGENT, STRATEGY_FALLBACK, "no"),
        (STRATEGY_SHORT_CIRCUIT, STRATEGY_FALLBACK, "no"),
    ],
)
def test_bdd_e7_short_circuit_strategy(expected: str, got: str, value: str) -> None:
    """E7. Given la estrategia esperada y la obtenida When short_circuit_strategy Then Feedback yes/no."""
    feedback = short_circuit_strategy(outputs={"strategy": got}, expectations={"expected_agent_strategy": expected})

    assert isinstance(feedback, Feedback)
    assert feedback.value == value
    assert feedback.rationale


def test_bdd_e8_juez_se_construye_sin_red() -> None:
    """E8. Given la red bloqueada When build_dedup_rationale_judge(...) Then URI gemini:/gemini-3.5-flash-lite."""
    judge = build_dedup_rationale_judge(judge_model="gemini-3.5-flash-lite")

    assert judge.model == "gemini:/gemini-3.5-flash-lite"
    assert judge.name == JUDGE_NAME == "dedup_rationale_groundedness"
    assert judge.aggregations == ["mean"]
    assert set(judge.template_variables) == {"inputs", "outputs", "expectations"}


# -- H5: reporte Markdown -------------------------------------------------------------------


def _feedback_report(name: str, feedback: Feedback) -> FeedbackReport:
    return FeedbackReport(name=name, value=feedback.value, rationale=feedback.rationale)


def _case(case_id: str, incident_id: str, outputs: dict, expectations: dict) -> CaseReport:
    decision = duplicate_decision_exact(outputs=outputs, expectations=expectations)
    strategy = short_circuit_strategy(outputs=outputs, expectations=expectations)
    return CaseReport(
        incident_id=incident_id,
        case_id=case_id,
        inputs={"incident_id": incident_id},
        outputs=outputs,
        expectations=expectations,
        feedbacks=(
            _feedback_report("duplicate_decision_exact", decision),
            _feedback_report("short_circuit_strategy", strategy),
        ),
    )


def test_bdd_e9_reporte_tabla_y_detalle_con_feedback() -> None:
    """E9. Given dos RunReport When render_experiment_markdown Then tabla comparativa y detalle por caso."""
    lexical = {"is_duplicate": True, "duplicate_of": ["INC-1001"], "expected_agent_strategy": STRATEGY_AGENT}
    paraphrase = {"is_duplicate": True, "duplicate_of": ["INC-1003"], "expected_agent_strategy": STRATEGY_AGENT}
    baseline_cases = (  # en desorden a propósito: el render ordena por incident_id
        _case(
            "DEDUP-03", "INC-1008",
            {"is_duplicate": False, "duplicate_of": [], "strategy": STRATEGY_FALLBACK, "rationale": "Sin clave."},
            paraphrase,
        ),
        _case(
            "DEDUP-01", "INC-1006",
            {"is_duplicate": True, "duplicate_of": ["INC-1001"], "strategy": STRATEGY_FALLBACK,
             "rationale": "Comparte la clave con INC-1001."},
            lexical,
        ),
    )
    agent_cases = (
        _case(
            "DEDUP-03", "INC-1008",
            {"is_duplicate": True, "duplicate_of": ["INC-1003"], "strategy": STRATEGY_AGENT,
             "rationale": "Misma lentitud del historial que INC-1003."},
            paraphrase,
        ),
    )
    started = int(datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc).timestamp() * 1000)
    runs = (
        RunReport(
            run_name="dedup_heuristic_baseline",
            run_id="run-base",
            start_time_ms=None,
            metrics={"duplicate_decision_exact/mean": 0.5, "short_circuit_strategy/mean": 0.0},
            cases=baseline_cases,
        ),
        RunReport(
            run_name="dedup_langgraph_agent",
            run_id="run-agent",
            start_time_ms=started,
            metrics={
                "dedup_rationale_groundedness/mean": 0.875,
                "duplicate_decision_exact/mean": 1.0,
                "short_circuit_strategy/mean": 1.0,
            },
            cases=agent_cases,
        ),
    )

    markdown = render_experiment_markdown("incidentops-dedup-evals", runs)

    assert markdown.startswith("# Experimento `incidentops-dedup-evals`\n")
    assert "## Comparación de métricas" in markdown
    assert "| métrica | dedup_heuristic_baseline | dedup_langgraph_agent |" in markdown
    assert "| dedup_rationale_groundedness/mean | — | 0.875 |" in markdown
    assert "| duplicate_decision_exact/mean | 0.500 | 1.000 |" in markdown
    assert "| short_circuit_strategy/mean | 0.000 | 1.000 |" in markdown
    assert "| run_id | run-base | run-agent |" in markdown
    assert "| inicio (UTC) | — | 2026-12-08 15:00:00 |" in markdown

    baseline_at = markdown.index("## dedup_heuristic_baseline")
    agent_at = markdown.index("## dedup_langgraph_agent")
    assert baseline_at < agent_at
    baseline_section = markdown[baseline_at:agent_at]
    assert "casos: 2" in baseline_section
    assert baseline_section.index("### INC-1006 (DEDUP-01)") < baseline_section.index("### INC-1008 (DEDUP-03)")

    assert "| name | value | rationale |" in markdown
    for run in runs:
        for case in run.cases:
            for feedback in case.feedbacks:
                assert f"| {feedback.name} | {feedback.value} | {feedback.rationale} |" in markdown
    values = {feedback.value for run in runs for case in run.cases for feedback in case.feedbacks}
    assert values == {"yes", "no"}
    assert "Misma lentitud del historial que INC-1003." in markdown[agent_at:]

    assert render_experiment_markdown("incidentops-dedup-evals", runs) == markdown
