"""Aceptación de spec 009: evaluación MLflow del detector de duplicados.

Un escenario de `specs/009-dedup-mlflow-evals/spec.md` ⇄ una función `test_bdd_*`.
E1–E18 son offline: dobles en memoria, verificador falso y MLflow sustituido; sin red, sin
PostgreSQL y sin servidor MLflow. E19 se marca `eval` y necesita `db-eval`, `mlflow` y
`GEMINI_API_KEY`.
"""

from __future__ import annotations

import inspect
import json
import os
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

import mlflow
import mlflow.genai
import pytest
from mlflow.entities import Feedback

from evals import run_dedup_eval
from evals.run_dedup_eval import (
    AGENT_RUN_NAME,
    BASELINE_RUN_NAME,
    DEFAULT_DATASET_PATH,
    EXPERIMENT_NAME,
    DetectorRuntime,
    EvalComponents,
    format_summary,
    load_dedup_dataset,
    predict_fn,
    use_detector,
)
from evals.scorers import dedup_scorers
from evals.scorers.dedup_scorers import (
    JUDGE_NAME,
    RESERVED_JUDGE_VARIABLES,
    build_dedup_rationale_judge,
    duplicate_decision_exact,
    judge_template_variables,
    short_circuit_strategy,
)
from evals.seed_corpus import EvalSeedError, load_eval_corpus
from src.application.ports import SemanticSearchUnavailableError, SimilarIncidentMatch
from src.domain.models import Incident
from tests.doubles import InMemoryIncidentRepository, RecordingSemanticSearch

FAKE_KEY = "AIza-clave-falsa-009"
EVAL_URL = "postgresql://incidentops:s3cr3t-pw@localhost:5434/incidentops_eval"


# -- Utilidades ---------------------------------------------------------------------------


class FakeVerifier:
    """Verificador sin red: confirma los ids indicados y cuenta las llamadas."""

    def __init__(self, confirm: Sequence[str] = ()) -> None:
        self._confirm = list(confirm)
        self.calls = 0

    def verify(self, title: str, raw_text: str, candidates: Sequence[SimilarIncidentMatch]) -> Sequence[str]:
        self.calls += 1
        return list(self._confirm)


class WriteCountingRepository(InMemoryIncidentRepository):
    """Repositorio en memoria que cuenta las escrituras posteriores a la siembra."""

    def __init__(self, incidents: Sequence[Incident] = ()) -> None:
        super().__init__(incidents)
        self.writes = 0

    def save_incident(self, incident: Incident) -> None:
        self.writes = getattr(self, "writes", 0) + 1
        super().save_incident(incident)

    def add_incident(self, incident: Incident) -> None:
        self.writes += 1
        super().add_incident(incident)


def _corpus_repository() -> WriteCountingRepository:
    repository = WriteCountingRepository([item.incident for item in load_eval_corpus()])
    repository.writes = 0
    return repository


def _case(case_id: str) -> Dict[str, Any]:
    for row in load_dedup_dataset():
        if row["expectations"]["case_id"] == case_id:
            return row
    raise KeyError(case_id)


def _match(incident_id: str = "INC-1003", score: float = 0.81) -> SimilarIncidentMatch:
    return SimilarIncidentMatch(
        incident_id,
        "Dashboard de reportes históricos lento con más de 10.000 órdenes",
        "application-performance",
        "OPEN",
        score,
        "El dashboard de reportes tarda más de 3 segundos con más de 10.000 órdenes.",
    )


@pytest.fixture(autouse=True)
def _no_active_detector() -> Iterator[None]:
    use_detector(None)
    yield
    use_detector(None)


def _write_dataset(tmp_path: Path, mutate: Any) -> Path:
    items = json.loads(DEFAULT_DATASET_PATH.read_text(encoding="utf-8"))
    mutate(items[0])
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return path


class FakeMlflow:
    """Sustituye las funciones de MLflow que usa el runner y registra las llamadas."""

    def __init__(self) -> None:
        self.events: List[Any] = []
        self.runs: List[str] = []
        self.params: Dict[str, Dict[str, Any]] = {}
        self.scorers: Dict[str, List[str]] = {}
        self._current: Optional[str] = None

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mlflow, "set_tracking_uri", lambda uri: self.events.append(("uri", uri)))
        monkeypatch.setattr(mlflow, "set_experiment", lambda name: self.events.append(("experiment", name)))
        monkeypatch.setattr(mlflow, "start_run", self.start_run)
        monkeypatch.setattr(mlflow, "log_params", self.log_params)
        monkeypatch.setattr(mlflow, "trace", self.trace)
        monkeypatch.setattr(mlflow.genai, "evaluate", self.evaluate)

    @contextmanager
    def start_run(self, run_name: str) -> Iterator[Any]:
        self.runs.append(run_name)
        self._current = run_name

        class _Info:
            run_id = f"id-{run_name}"

        class _Run:
            info = _Info()

        yield _Run()
        self._current = None

    def trace(self, func: Any, name: Optional[str] = None) -> Any:
        """Sin exportar trazas: registra el nombre del span y devuelve la función tal cual."""
        self.events.append(("trace", name))
        return func

    def log_params(self, params: Dict[str, Any]) -> None:
        assert self._current is not None
        self.params[self._current] = dict(params)

    def evaluate(self, *, data: List[Dict[str, Any]], predict_fn: Any, scorers: List[Any]) -> Any:
        assert self._current is not None
        self.scorers[self._current] = [scorer.name for scorer in scorers]
        totals: Dict[str, List[float]] = {}
        for row in data:
            outputs = predict_fn(**row["inputs"])
            for scorer in scorers:
                feedback = scorer(outputs=outputs, expectations=row["expectations"])
                totals.setdefault(scorer.name, []).append(1.0 if feedback.value == "yes" else 0.0)

        class _Result:
            metrics = {f"{name}/mean": sum(values) / len(values) for name, values in totals.items()}

        return _Result()


def _components(repository: InMemoryIncidentRepository, search: Any, verifier: Any) -> EvalComponents:
    return EvalComponents(repository, search, verifier, "chat-falso", "embedding-falso")


@pytest.fixture
def fake_mlflow(monkeypatch: pytest.MonkeyPatch) -> FakeMlflow:
    fake = FakeMlflow()
    fake.install(monkeypatch)
    monkeypatch.setenv(run_dedup_eval.MAX_WORKERS_ENV, "1")
    monkeypatch.setenv(run_dedup_eval.TRACKING_URI_ENV, "http://mlflow-falso:5000")
    return fake


# -- Historia 1: scorers deterministas ----------------------------------------------------


def test_bdd_e1_decision_exacta_da_yes() -> None:
    """E1. Given salidas y expectativas iguales When duplicate_decision_exact Then yes."""
    feedback = duplicate_decision_exact(
        outputs={"is_duplicate": True, "duplicate_of": ["INC-1001"]},
        expectations={"is_duplicate": True, "duplicate_of": ["INC-1001"]},
    )
    assert isinstance(feedback, Feedback)
    assert feedback.value == "yes"
    assert "decisión coincide" in feedback.rationale
    assert "ids coinciden (INC-1001)" in feedback.rationale


def test_bdd_e2_decision_errada_da_no() -> None:
    """E2. Given is_duplicate opuesto When duplicate_decision_exact Then no, con ambas decisiones."""
    feedback = duplicate_decision_exact(
        outputs={"is_duplicate": False, "duplicate_of": []},
        expectations={"is_duplicate": True, "duplicate_of": []},
    )
    assert feedback.value == "no"
    assert "esperada: duplicado" in feedback.rationale
    assert "obtenida: no duplicado" in feedback.rationale


def test_bdd_e3_ids_faltantes_o_sobrantes_dan_no() -> None:
    """E3. Given la decisión correcta pero otros ids When duplicate_decision_exact Then no."""
    feedback = duplicate_decision_exact(
        outputs={"is_duplicate": True, "duplicate_of": ["INC-1001", "INC-1005"]},
        expectations={"is_duplicate": True, "duplicate_of": ["INC-1001", "INC-1003"]},
    )
    assert feedback.value == "no"
    assert "faltan: INC-1003" in feedback.rationale
    assert "sobran: INC-1005" in feedback.rationale


@pytest.mark.parametrize("expected", ["langgraph_semantic_agent", "semantic_short_circuit"])
def test_bdd_e4_respaldo_heuristico_da_no(expected: str) -> None:
    """E4. Given strategy=heuristic_fallback When short_circuit_strategy Then no."""
    feedback = short_circuit_strategy(
        outputs={"strategy": "heuristic_fallback"}, expectations={"expected_agent_strategy": expected}
    )
    assert feedback.value == "no"
    assert "respaldo" in feedback.rationale


@pytest.mark.parametrize(
    ("expected", "got", "value"),
    [
        ("semantic_short_circuit", "semantic_short_circuit", "yes"),
        ("semantic_short_circuit", "langgraph_semantic_agent", "no"),
        ("langgraph_semantic_agent", "langgraph_semantic_agent", "yes"),
        ("langgraph_semantic_agent", "semantic_short_circuit", "no"),
        ("otra", "langgraph_semantic_agent", "yes"),
    ],
)
def test_bdd_e5_estrategia_esperada(expected: str, got: str, value: str) -> None:
    """E5. Given la estrategia esperada When llega otra o la misma Then no / yes."""
    feedback = short_circuit_strategy(outputs={"strategy": got}, expectations={"expected_agent_strategy": expected})
    assert feedback.value == value


# -- Historia 2: juez LLM ----------------------------------------------------------------


def test_bdd_e6_juez_solo_variables_reservadas() -> None:
    """E6. Given las instrucciones del juez When se extraen sus variables Then son las tres reservadas."""
    assert judge_template_variables() == RESERVED_JUDGE_VARIABLES == {"inputs", "outputs", "expectations"}
    judge = build_dedup_rationale_judge("modelo-x")
    assert set(judge.template_variables) == {"inputs", "outputs", "expectations"}


def test_bdd_e7_modelo_del_juez_desde_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    """E7. Given GEMINI_JUDGE_MODEL vacía / con valor When se construye Then el modelo correspondiente."""
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sin red"))
    )
    monkeypatch.setenv(dedup_scorers.JUDGE_MODEL_ENV, "  ")
    judge = build_dedup_rationale_judge()
    assert judge.name == JUDGE_NAME
    assert judge.model == "gemini:/gemini-3.5-flash-lite"
    assert judge.aggregations == ["mean"]

    monkeypatch.setenv(dedup_scorers.JUDGE_MODEL_ENV, "gemini-2.5-pro")
    assert build_dedup_rationale_judge().model == "gemini:/gemini-2.5-pro"
    assert build_dedup_rationale_judge("explicito").model == "gemini:/explicito"


# -- Historia 3: dataset y predict_fn -----------------------------------------------------


def test_bdd_e8_dataset_encaja_con_predict_fn() -> None:
    """E8. Given el golden When se carga Then 8 casos y las llaves de inputs = parámetros de predict_fn."""
    dataset = load_dedup_dataset()
    assert len(dataset) == 8
    parameters = set(inspect.signature(predict_fn).parameters)
    for row in dataset:
        assert set(row) == {"inputs", "expectations"}
        assert set(row["inputs"]) == parameters
        assert {"is_duplicate", "duplicate_of", "expected_agent_strategy", "case_id"} <= set(row["expectations"])


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (lambda item: item["inputs"].update(extra="x"), "inputs"),
        (lambda item: item["inputs"].pop("title"), "inputs"),
        (lambda item: item["expectations"].pop("is_duplicate"), "expectations.is_duplicate"),
    ],
)
def test_bdd_e9_dataset_alterado_se_rechaza(tmp_path: Path, mutate: Any, field: str) -> None:
    """E9. Given un caso alterado When se carga Then eval_dataset_invalid, con caso y campo."""
    path = _write_dataset(tmp_path, mutate)
    with pytest.raises(EvalSeedError) as excinfo:
        load_dedup_dataset(path)
    assert excinfo.value.code == "eval_dataset_invalid"
    assert excinfo.value.field == field
    assert "DEDUP-01" in excinfo.value.message


def test_bdd_e10_linea_base_solo_clave() -> None:
    """E10. Given el detector heurístico When DEDUP-02 y DEDUP-04 Then [INC-1001] y []."""
    use_detector(DetectorRuntime("heuristic", _corpus_repository()))

    lexical = predict_fn(**_case("DEDUP-02")["inputs"])
    assert lexical["duplicate_of"] == ["INC-1001"]
    assert lexical["is_duplicate"] is True
    assert lexical["strategy"] == "heuristic_baseline"
    assert lexical["semantic_search"] == "disabled"

    paraphrase = predict_fn(**_case("DEDUP-04")["inputs"])
    assert paraphrase["duplicate_of"] == []
    assert paraphrase["is_duplicate"] is False
    assert "Línea base heurística" in paraphrase["rationale"]


def test_bdd_e11_agente_confirma_candidato_semantico() -> None:
    """E11. Given búsqueda con INC-1003 y verificador que lo confirma When DEDUP-03 Then agente."""
    verifier = FakeVerifier(confirm=["INC-1003"])
    search = RecordingSemanticSearch([_match("INC-1003", 0.81), _match("INC-1009", 0.55)])
    use_detector(DetectorRuntime("langgraph", _corpus_repository(), search, verifier))

    outputs = predict_fn(**_case("DEDUP-03")["inputs"])
    assert outputs["is_duplicate"] is True
    assert outputs["duplicate_of"] == ["INC-1003"]
    assert outputs["possible_duplicates"] == ["INC-1003"]
    assert outputs["strategy"] == "langgraph_semantic_agent"
    assert outputs["semantic_search"] == "enabled"
    assert [item["incident_id"] for item in outputs["candidates"]] == ["INC-1003", "INC-1009"]
    assert "INC-1003" in outputs["rationale"]
    assert "0.81" in outputs["rationale"]
    assert "confirmó como misma falla: INC-1003" in outputs["rationale"]
    assert "descartó por describir otra falla: INC-1009" in outputs["rationale"]
    assert verifier.calls == 1


def test_bdd_e12_agente_sin_candidatos_cortocircuita() -> None:
    """E12. Given búsqueda vacía When DEDUP-07 Then semantic_short_circuit y sin verificador."""
    verifier = FakeVerifier()
    use_detector(DetectorRuntime("langgraph", _corpus_repository(), RecordingSemanticSearch([]), verifier))

    outputs = predict_fn(**_case("DEDUP-07")["inputs"])
    assert outputs["strategy"] == "semantic_short_circuit"
    assert outputs["is_duplicate"] is False
    assert outputs["candidates"] == []
    assert verifier.calls == 0
    assert "sin consultar al verificador LLM" in outputs["rationale"]


def test_bdd_e13_agente_cae_al_respaldo() -> None:
    """E13. Given búsqueda que falla When DEDUP-01 Then heuristic_fallback y solo la clave."""
    search = RecordingSemanticSearch(raises=SemanticSearchUnavailableError("caído"))
    use_detector(DetectorRuntime("langgraph", _corpus_repository(), search, FakeVerifier(["INC-1001"])))

    outputs = predict_fn(**_case("DEDUP-01")["inputs"])
    assert outputs["strategy"] == "heuristic_fallback"
    assert outputs["semantic_search"] == "unavailable"
    assert outputs["duplicate_of"] == ["INC-1001"]
    assert outputs["key_duplicate_of"] == ["INC-1001"]
    assert outputs["possible_duplicates"] == []
    assert "SemanticSearchUnavailableError" in outputs["rationale"]


@pytest.mark.parametrize("mode", ["heuristic", "langgraph"])
def test_bdd_e14_predict_fn_no_persiste_ni_indexa(mode: str) -> None:
    """E14. Given dobles que cuentan escrituras When los 8 casos Then ninguna escritura ni indexación."""
    repository = _corpus_repository()
    search = RecordingSemanticSearch([_match("INC-1001", 0.9)])
    runtime = (
        DetectorRuntime("heuristic", repository)
        if mode == "heuristic"
        else DetectorRuntime("langgraph", repository, search, FakeVerifier(["INC-1001"]))
    )
    use_detector(runtime)
    before = {incident.incident_id for incident in repository.list_active_incidents()}

    for row in load_dedup_dataset():
        predict_fn(**row["inputs"])

    assert repository.writes == 0
    assert search.index_calls == 0
    assert {incident.incident_id for incident in repository.list_active_incidents()} == before


def test_predict_fn_sin_detector_falla() -> None:
    """FR-006: sin detector configurado, predict_fn lanza RuntimeError."""
    with pytest.raises(RuntimeError):
        predict_fn(**_case("DEDUP-01")["inputs"])


# -- Historia 4: corridas y resumen -------------------------------------------------------


def test_bdd_e15_dos_corridas_nombradas(fake_mlflow: FakeMlflow) -> None:
    """E15. Given MLflow y entorno sustituidos When --skip-judge Then dos corridas con sus scorers."""
    prepared: List[str] = []
    repository = _corpus_repository()
    search = RecordingSemanticSearch([_match("INC-1001", 0.9)])
    results = run_dedup_eval.run_evaluation(
        skip_judge=True,
        prepare=lambda: prepared.append("ok"),
        open_components=lambda: _components(repository, search, FakeVerifier(["INC-1001"])),
        judge_factory=lambda: pytest.fail("no debe construirse el juez"),
    )

    assert prepared == ["ok"]
    assert ("experiment", EXPERIMENT_NAME) in fake_mlflow.events
    assert ("uri", "http://mlflow-falso:5000") in fake_mlflow.events
    assert fake_mlflow.runs == [BASELINE_RUN_NAME, AGENT_RUN_NAME]
    assert fake_mlflow.events.count(("trace", "predict_fn")) == 2  # una traza explícita por corrida
    assert fake_mlflow.scorers[BASELINE_RUN_NAME] == ["duplicate_decision_exact"]
    assert fake_mlflow.scorers[AGENT_RUN_NAME] == ["duplicate_decision_exact", "short_circuit_strategy"]
    for run in (BASELINE_RUN_NAME, AGENT_RUN_NAME):
        params = fake_mlflow.params[run]
        assert params["judge_model"] == "skipped"
        assert params["num_cases"] == 8
        assert params["dataset"] == "dedup_golden.json"
    assert fake_mlflow.params[BASELINE_RUN_NAME]["detector"] == "HeuristicDuplicateDetector"
    assert fake_mlflow.params[AGENT_RUN_NAME]["detector"] == "LangGraphDuplicateDetector"
    assert results[BASELINE_RUN_NAME]["run_id"] == f"id-{BASELINE_RUN_NAME}"
    assert "duplicate_decision_exact/mean" in results[BASELINE_RUN_NAME]
    assert "short_circuit_strategy/mean" in results[AGENT_RUN_NAME]
    assert repository.writes == 0


def test_bdd_e16_resumen_comparativo_sin_secretos(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """E16. Given métricas de dos corridas When termina el comando Then tabla sin secretos."""
    monkeypatch.setenv("EVAL_DATABASE_URL", EVAL_URL)
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    results = {
        BASELINE_RUN_NAME: {"run_id": "r1", "duplicate_decision_exact/mean": 0.25},
        AGENT_RUN_NAME: {"run_id": "r2", "duplicate_decision_exact/mean": 0.875, "short_circuit_strategy/mean": 1.0},
    }
    monkeypatch.setattr(run_dedup_eval, "run_evaluation", lambda **kwargs: results)

    assert run_dedup_eval.main(["--skip-judge"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert any(BASELINE_RUN_NAME in line and AGENT_RUN_NAME in line for line in lines)
    assert any(line.startswith("duplicate_decision_exact/mean") and "0.250" in line and "0.875" in line
               for line in lines)
    assert any(line.startswith("short_circuit_strategy/mean") and "—" in line for line in lines)
    assert "run_id=r1" in out and "run_id=r2" in out
    for secret in (EVAL_URL, "s3cr3t-pw", FAKE_KEY):
        assert secret not in out
    for row in load_dedup_dataset():
        assert row["inputs"]["title"] not in out
        assert row["inputs"]["raw_text"] not in out
    assert format_summary(results) in out


def test_bdd_e17_juez_que_falla_no_tumba_la_evaluacion(
    fake_mlflow: FakeMlflow, capsys: pytest.CaptureFixture[str]
) -> None:
    """E17. Given un juez que no se construye When sin --skip-judge Then aviso, disabled y dos corridas."""

    def broken_judge() -> Any:
        raise ImportError("dependencia ausente con texto sensible")

    run_dedup_eval.run_evaluation(
        skip_judge=False,
        prepare=lambda: None,
        open_components=lambda: _components(_corpus_repository(), RecordingSemanticSearch([]), FakeVerifier()),
        judge_factory=broken_judge,
    )
    err = capsys.readouterr().err
    assert "aviso: juez desactivado (ImportError)" in err
    assert "texto sensible" not in err
    assert fake_mlflow.runs == [BASELINE_RUN_NAME, AGENT_RUN_NAME]
    assert all(params["judge_model"] == "disabled" for params in fake_mlflow.params.values())
    assert JUDGE_NAME not in fake_mlflow.scorers[AGENT_RUN_NAME]


def test_bdd_e18_fallo_del_entorno_sale_con_1(
    fake_mlflow: FakeMlflow, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """E18. Given prepare_eval_environment con EvalSeedError When el comando Then 1 y ninguna corrida."""
    monkeypatch.setenv("EVAL_DATABASE_URL", EVAL_URL)

    def failing_prepare() -> Any:
        raise EvalSeedError("eval_store_unavailable", "db-eval no responde.", "EVAL_DATABASE_URL")

    monkeypatch.setattr(run_dedup_eval, "prepare_eval_environment", failing_prepare)
    assert run_dedup_eval.main(["--skip-judge"]) == 1
    captured = capsys.readouterr()
    assert "error [eval_store_unavailable] EVAL_DATABASE_URL: db-eval no responde." in captured.err
    assert EVAL_URL not in captured.err + captured.out
    assert fake_mlflow.runs == []


# -- E19: integración real ---------------------------------------------------------------


def _mlflow_reachable(uri: str) -> bool:
    try:
        with urllib.request.urlopen(uri.rstrip("/") + "/health", timeout=2) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.eval
def test_bdd_e19_corrida_real(capsys: pytest.CaptureFixture[str]) -> None:
    """E19. Given db-eval, mlflow y GEMINI_API_KEY When --skip-judge Then 0 y métricas en ambas corridas."""
    if not (os.environ.get("EVAL_DATABASE_URL") and os.environ.get("GEMINI_API_KEY")):
        pytest.skip("Faltan EVAL_DATABASE_URL o GEMINI_API_KEY.")
    uri = os.environ.get(run_dedup_eval.TRACKING_URI_ENV) or run_dedup_eval.DEFAULT_TRACKING_URI
    if not _mlflow_reachable(uri):
        pytest.skip("El servidor MLflow no responde.")

    results = run_dedup_eval.run_evaluation(skip_judge=True)
    assert "duplicate_decision_exact/mean" in results[BASELINE_RUN_NAME]
    assert "duplicate_decision_exact/mean" in results[AGENT_RUN_NAME]
    assert "short_circuit_strategy/mean" in results[AGENT_RUN_NAME]
