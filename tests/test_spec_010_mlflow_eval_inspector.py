"""Aceptación de spec 010: inspector de evaluaciones MLflow.

Un escenario de `specs/010-mlflow-eval-inspector/spec.md` ⇄ una función `test_bdd_*`.
E1–E12 son offline: `Run`/`Trace` falsos con `Feedback`/`Expectation` reales y las funciones
de `mlflow` sustituidas; sin red ni servidor MLflow. E13 se marca `eval`.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import mlflow
import pytest
from mlflow.entities import Expectation, Feedback

from evals import inspect_eval
from evals.inspect_eval import (
    EXPERIMENT_NAME,
    CaseReport,
    FeedbackReport,
    InspectEvalError,
    RunReport,
    case_from_trace,
    load_experiment_report,
    main,
    render_experiment_markdown,
)

EXPERIMENT_ID = "17"
BASELINE = "dedup_heuristic_baseline"
AGENT = "dedup_langgraph_agent"


# -- Utilidades ---------------------------------------------------------------------------


def _run(name: str, run_id: str, start: int, metrics: Dict[str, Any]) -> Any:
    return SimpleNamespace(
        info=SimpleNamespace(run_id=run_id, run_name=name, start_time=start),
        data=SimpleNamespace(metrics=metrics, tags={"mlflow.runName": name}),
    )


def _trace(
    inputs: Any,
    outputs: Any,
    expectations: Dict[str, Any],
    feedbacks: List[Feedback],
    trace_id: str = "tr-1",
    spans: Optional[List[Any]] = None,
) -> Any:
    expectation_items = [Expectation(name=name, value=value) for name, value in expectations.items()]

    def search_assessments(name: Optional[str] = None, *, type: Optional[str] = None, **_: Any) -> List[Any]:
        if type == "expectation":
            return list(expectation_items)
        if type == "feedback":
            return list(feedbacks)
        return [*expectation_items, *feedbacks]

    request = inputs if isinstance(inputs, str) else json.dumps(inputs)
    response = outputs if isinstance(outputs, str) else json.dumps(outputs)
    return SimpleNamespace(
        info=SimpleNamespace(trace_id=trace_id),
        data=SimpleNamespace(request=request, response=response, spans=spans or []),
        search_assessments=search_assessments,
    )


def _span(name: str, inputs: Any, outputs: Any) -> Any:
    return SimpleNamespace(name=name, inputs=inputs, outputs=outputs)


def _case(incident_id: str, case_id: str, feedbacks: tuple = ()) -> CaseReport:
    return CaseReport(
        incident_id=incident_id,
        case_id=case_id,
        inputs={"incident_id": incident_id},
        outputs={"is_duplicate": True, "duplicate_of": ["INC-1001"], "rationale": f"Rationale de {incident_id}."},
        expectations={"is_duplicate": True, "duplicate_of": ["INC-1001"], "case_id": case_id},
        feedbacks=feedbacks,
    )


class FakeMlflow:
    """Sustituye las funciones de lectura de `mlflow` y registra las llamadas."""

    def __init__(self, runs: List[Any], traces: Dict[str, List[Any]], experiment: bool = True) -> None:
        self.runs = runs
        self.traces = traces
        self.experiment = experiment
        self.calls: Dict[str, List[Dict[str, Any]]] = {"search_runs": [], "search_traces": []}
        self.tracking_uri: Optional[str] = None

    def install(self, monkeypatch: pytest.MonkeyPatch) -> "FakeMlflow":
        monkeypatch.setattr(mlflow, "set_tracking_uri", self.set_tracking_uri)
        monkeypatch.setattr(mlflow, "get_experiment_by_name", self.get_experiment_by_name)
        monkeypatch.setattr(mlflow, "search_runs", self.search_runs)
        monkeypatch.setattr(mlflow, "search_traces", self.search_traces)
        return self

    def set_tracking_uri(self, uri: str) -> None:
        self.tracking_uri = uri

    def get_experiment_by_name(self, name: str) -> Any:
        return SimpleNamespace(experiment_id=EXPERIMENT_ID, name=name) if self.experiment else None

    def search_runs(self, **kwargs: Any) -> List[Any]:
        self.calls["search_runs"].append(kwargs)
        wanted = kwargs.get("filter_string") or ""
        if wanted:
            name = wanted.split("'")[1]
            return [run for run in self.runs if run.info.run_name == name]
        return list(self.runs)

    def search_traces(self, **kwargs: Any) -> List[Any]:
        self.calls["search_traces"].append(kwargs)
        return list(self.traces.get(kwargs["run_id"], []))


def _standard_fake() -> FakeMlflow:
    runs = [
        _run(AGENT, "run-agent-new", 3_000, {"duplicate_decision_exact/mean": 0.875, "x/count": 8}),
        _run(BASELINE, "run-base", 2_000, {"duplicate_decision_exact/mean": 0.5}),
        _run(AGENT, "run-agent-old", 1_000, {"duplicate_decision_exact/mean": 0.25}),
    ]
    traces = {
        "run-agent-new": [
            _trace(
                {"incident_id": "INC-3102"},
                {"is_duplicate": False, "duplicate_of": [], "rationale": "Decisión: no es duplicado."},
                {"is_duplicate": False, "duplicate_of": [], "case_id": "DEDUP-05"},
                [Feedback(name="duplicate_decision_exact", value="yes", rationale="ids coinciden.")],
            ),
            # Traza autologueada de un embedding: sin expectativas ni feedback.
            _trace({"model": "gemini-embedding-001"}, {"embeddings": []}, {}, [], trace_id="tr-embed"),
        ],
        "run-base": [],
    }
    return FakeMlflow(runs, traces)


# -- Historia 1: render puro --------------------------------------------------------------


def test_bdd_e1_tabla_comparativa() -> None:
    """E1. Given dos corridas con métricas */mean When se renderiza Then tabla con — y run_id."""
    runs = [
        RunReport(BASELINE, "run-base", 1_765_200_000_000, {"duplicate_decision_exact/mean": 0.5}),
        RunReport(
            AGENT,
            "run-agent",
            None,
            {"duplicate_decision_exact/mean": 0.875, "short_circuit_strategy/mean": 1.0},
        ),
    ]
    markdown = render_experiment_markdown(EXPERIMENT_NAME, runs)

    assert markdown.startswith(f"# Experimento `{EXPERIMENT_NAME}`\n")
    assert f"| métrica | {BASELINE} | {AGENT} |" in markdown
    assert "| duplicate_decision_exact/mean | 0.500 | 0.875 |" in markdown
    assert "| short_circuit_strategy/mean | — | 1.000 |" in markdown
    assert "| run_id | run-base | run-agent |" in markdown
    assert "| inicio (UTC) | 2025-12-08 13:20:00 | — |" in markdown
    assert markdown.index("duplicate_decision_exact/mean") < markdown.index("short_circuit_strategy/mean")


def test_bdd_e2_detalle_por_caso_ordenado() -> None:
    """E2. Given casos INC-3102 e INC-1006 When se renderiza Then orden por incident_id y secciones."""
    feedback = FeedbackReport("duplicate_decision_exact", "yes", "ids coinciden (INC-1001).")
    run = RunReport(AGENT, "run-agent", None, {}, (_case("INC-3102", "DEDUP-02"), _case("INC-1006", "DEDUP-01", (feedback,))))
    markdown = render_experiment_markdown(EXPERIMENT_NAME, [run])

    first = markdown.index("### INC-1006 (DEDUP-01)")
    second = markdown.index("### INC-3102 (DEDUP-02)")
    assert first < second
    section = markdown[first:second]
    for heading in ("**Salida estructurada**", "**Rationale del sistema**", "**Expectativas**", "**Feedback**"):
        assert heading in section
    structured = section.split("```json\n", 1)[1].split("\n```", 1)[0]
    assert json.loads(structured) == {"is_duplicate": True, "duplicate_of": ["INC-1001"]}
    assert "Rationale de INC-1006." in section
    assert '"case_id": "DEDUP-01"' in section
    assert "| name | value | rationale |" in section
    assert "| duplicate_decision_exact | yes | ids coinciden (INC-1001). |" in section
    assert f"## {AGENT}" in markdown and "casos: 2" in markdown


def test_bdd_e3_celdas_seguras_y_errores() -> None:
    """E3. Given rationale con | y saltos y un feedback con error When se renderiza Then escapado."""
    feedbacks = (
        FeedbackReport("dedup_rationale_groundedness", "no", "a | b\nlínea 2"),
        FeedbackReport("short_circuit_strategy", None, None, error="RuntimeError"),
    )
    run = RunReport(AGENT, "run-agent", None, {}, (_case("INC-1006", "DEDUP-01", feedbacks),))
    markdown = render_experiment_markdown(EXPERIMENT_NAME, [run])

    assert "| dedup_rationale_groundedness | no | a \\| b<br>línea 2 |" in markdown
    assert "| short_circuit_strategy | error: RuntimeError | — |" in markdown


def test_bdd_e4_determinismo_y_sin_corridas() -> None:
    """E4. Given las mismas entradas When se renderiza dos veces Then idéntico; vacío → aviso."""
    run = RunReport(AGENT, "run-agent", 1_000, {"m/mean": 1.0}, (_case("INC-1006", "DEDUP-01"),))
    assert render_experiment_markdown(EXPERIMENT_NAME, [run]) == render_experiment_markdown(EXPERIMENT_NAME, [run])
    empty = render_experiment_markdown(EXPERIMENT_NAME, [])
    assert "_No hay corridas que mostrar._" in empty
    assert "| métrica |" not in empty


# -- Historia 2: lectura de MLflow --------------------------------------------------------


def test_bdd_e5_normaliza_una_traza() -> None:
    """E5. Given una traza de evaluate When case_from_trace Then ids, expectativas y feedback ordenado."""
    trace = _trace(
        {"incident_id": "INC-1006", "title": "Pasarela caída"},
        {"is_duplicate": True, "duplicate_of": ["INC-1001"], "rationale": "R."},
        {"is_duplicate": True, "duplicate_of": ["INC-1001"], "case_id": "DEDUP-01"},
        [
            Feedback(name="short_circuit_strategy", value="yes", rationale="ok"),
            Feedback(name="duplicate_decision_exact", value="no", error=RuntimeError("secreto")),
        ],
    )
    case = case_from_trace(trace)

    assert case.incident_id == "INC-1006"
    assert case.case_id == "DEDUP-01"
    assert case.inputs["title"] == "Pasarela caída"
    assert case.outputs["duplicate_of"] == ["INC-1001"]
    assert case.expectations == {"is_duplicate": True, "duplicate_of": ["INC-1001"], "case_id": "DEDUP-01"}
    assert [item.name for item in case.feedbacks] == ["duplicate_decision_exact", "short_circuit_strategy"]
    assert case.feedbacks[0].error == "RuntimeError"
    assert "secreto" not in repr(case.feedbacks)

    raw = case_from_trace(_trace("{no es json", "texto plano", {}, [], trace_id="tr-9"))
    assert raw.outputs == {"raw": "texto plano"}
    assert raw.incident_id == "tr-9" and raw.case_id is None

    gemini = {"model": "gemini"}
    nested = _trace(
        gemini,
        gemini,
        {"case_id": "DEDUP-02"},
        [],
        spans=[
            _span("Models.generate_content", gemini, gemini),
            _span("predict_fn", {"incident_id": "INC-3101"}, {"is_duplicate": True, "rationale": "R."}),
        ],
    )
    found = case_from_trace(nested)
    assert found.prediction_found and found.incident_id == "INC-3101"
    assert found.outputs == {"is_duplicate": True, "rationale": "R."}

    orphan = _trace(gemini, gemini, {"case_id": "DEDUP-08"}, [], spans=[_span("Models.generate_content", gemini, gemini)])
    lost = case_from_trace(orphan)
    assert not lost.prediction_found
    assert (lost.inputs, lost.outputs, lost.incident_id) == ({}, {}, "DEDUP-08")
    markdown = render_experiment_markdown(EXPERIMENT_NAME, [RunReport(AGENT, "r", None, {}, (lost,))])
    assert "no conserva el span `predict_fn`" in markdown
    assert "gemini" not in markdown.split("**Salida estructurada**")[1].split("**Expectativas**")[0]
    assert "casos sin `predict_fn`: 1" in markdown


def test_bdd_e6_corrida_mas_reciente_por_nombre(monkeypatch: pytest.MonkeyPatch) -> None:
    """E6. Given dos corridas del agente y una base When se carga Then la más reciente y solo */mean."""
    fake = _standard_fake().install(monkeypatch)
    report = load_experiment_report(EXPERIMENT_NAME)

    assert report.experiment_id == EXPERIMENT_ID
    assert [run.run_name for run in report.runs] == [BASELINE, AGENT]
    agent = report.runs[1]
    assert agent.run_id == "run-agent-new"
    assert agent.metrics == {"duplicate_decision_exact/mean": 0.875}
    assert [case.incident_id for case in agent.cases] == ["INC-3102"]
    assert agent.ignored_traces == 1
    assert "trazas sin evaluación ignoradas: 1" in render_experiment_markdown(EXPERIMENT_NAME, report.runs)

    (runs_call,) = fake.calls["search_runs"]
    assert runs_call["experiment_ids"] == [EXPERIMENT_ID]
    assert runs_call["filter_string"] == ""
    assert runs_call["order_by"] == ["attributes.start_time DESC"]
    assert runs_call["output_format"] == "list"
    assert fake.calls["search_traces"] == [
        {"locations": [EXPERIMENT_ID], "run_id": "run-base", "return_type": "list"},
        {"locations": [EXPERIMENT_ID], "run_id": "run-agent-new", "return_type": "list"},
    ]


def test_bdd_e7_filtro_run_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """E7. Given --run-name When se carga Then filter_string; sin corridas o con ' → error."""
    fake = _standard_fake().install(monkeypatch)
    report = load_experiment_report(EXPERIMENT_NAME, AGENT)
    assert [run.run_id for run in report.runs] == ["run-agent-new"]
    assert fake.calls["search_runs"][0]["filter_string"] == f"tags.mlflow.runName = '{AGENT}'"

    with pytest.raises(InspectEvalError) as missing:
        load_experiment_report(EXPERIMENT_NAME, "no_existe")
    assert (missing.value.code, missing.value.field) == ("eval_runs_not_found", "run_name")

    calls_before = len(fake.calls["search_runs"])
    for bad in ("x' OR '1'='1", "   "):
        with pytest.raises(InspectEvalError) as invalid:
            load_experiment_report(EXPERIMENT_NAME, bad)
        assert invalid.value.code == "eval_run_name_invalid"
    assert len(fake.calls["search_runs"]) == calls_before


# -- Historia 3: comando ------------------------------------------------------------------


def test_bdd_e8_experimento_inexistente(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """E8. Given un experimento inexistente When main Then exit 1 y error con código."""
    FakeMlflow([], {}, experiment=False).install(monkeypatch)
    assert main(["--experiment", "no-existe"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error [eval_experiment_not_found] experiment: ")


def test_bdd_e9_consola_y_archivo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """E9. Given --output When main Then stdout = Markdown = archivo y aviso en stderr."""
    _standard_fake().install(monkeypatch)
    output = tmp_path / "sub" / "reporte.md"
    assert main(["--output", str(output)]) == 0
    captured = capsys.readouterr()

    assert "| duplicate_decision_exact/mean | 0.500 | 0.875 |" in captured.out
    assert "### INC-3102 (DEDUP-05)" in captured.out
    assert output.read_text(encoding="utf-8") == captured.out
    assert f"reporte escrito en {output}" in captured.err


def test_bdd_e10_uri_no_se_imprime(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """E10. Given una URI con credenciales When main Then se usa y nunca se imprime."""
    uri = "http://usuario:s3cr3t@mlflow.local:5000"
    fake = _standard_fake().install(monkeypatch)
    assert main(["--tracking-uri", uri]) == 0
    assert fake.tracking_uri == uri

    monkeypatch.setenv(inspect_eval.TRACKING_URI_ENV, uri.replace("5000", "5001"))
    assert main([]) == 0
    assert fake.tracking_uri == uri.replace("5000", "5001")

    monkeypatch.setenv(inspect_eval.TRACKING_URI_ENV, "  ")
    assert main([]) == 0
    assert fake.tracking_uri == inspect_eval.DEFAULT_TRACKING_URI

    captured = capsys.readouterr()
    for text in (captured.out, captured.err):
        assert "s3cr3t" not in text and "mlflow.local" not in text


def test_bdd_e11_fallo_inesperado(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """E11. Given search_runs falla When main Then exit 1 con solo el tipo de excepción."""
    fake = _standard_fake().install(monkeypatch)

    def broken(**_: Any) -> List[Any]:
        raise RuntimeError("detalle con secreto")

    monkeypatch.setattr(mlflow, "search_runs", broken)
    assert fake is not None
    assert main([]) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "error [eval_inspect_failed]: fallo inesperado (RuntimeError)"
    assert "secreto" not in captured.out + captured.err


def test_bdd_e12_constantes_alineadas_con_spec_009(monkeypatch: pytest.MonkeyPatch) -> None:
    """E12. Given ambos módulos When se comparan Then coinciden y --experiment tiene ese defecto."""
    from evals import run_dedup_eval

    assert inspect_eval.EXPERIMENT_NAME == run_dedup_eval.EXPERIMENT_NAME == "incidentops-dedup-evals"
    assert inspect_eval.DEFAULT_TRACKING_URI == run_dedup_eval.DEFAULT_TRACKING_URI
    assert inspect_eval.TRACKING_URI_ENV == run_dedup_eval.TRACKING_URI_ENV

    seen: List[str] = []
    fake = _standard_fake().install(monkeypatch)
    monkeypatch.setattr(mlflow, "get_experiment_by_name", lambda name: seen.append(name) or fake.get_experiment_by_name(name))
    assert main([]) == 0
    assert seen == [EXPERIMENT_NAME]


# -- E13: integración real ----------------------------------------------------------------


def _mlflow_reachable(uri: str) -> bool:
    try:
        with urllib.request.urlopen(uri.rstrip("/") + "/health", timeout=2) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.eval
def test_bdd_e13_inspeccion_real(capsys: pytest.CaptureFixture[str]) -> None:
    """E13. Given el servidor MLflow con corridas de spec 009 When main Then 0 y métricas."""
    uri = inspect_eval.resolve_tracking_uri()
    if not _mlflow_reachable(uri):
        pytest.skip("El servidor MLflow no responde.")
    mlflow.set_tracking_uri(uri)
    if mlflow.get_experiment_by_name(EXPERIMENT_NAME) is None:
        pytest.skip("No hay corridas de spec 009 en el servidor.")

    assert main([]) == 0
    out = capsys.readouterr().out
    assert "duplicate_decision_exact/mean" in out
    assert os.environ.get(inspect_eval.TRACKING_URI_ENV, uri) not in out
