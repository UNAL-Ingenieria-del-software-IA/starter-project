"""Inspector de las evaluaciones MLflow de duplicados (spec 010).

Uso, desde la raíz del repositorio y con el servidor `mlflow` levantado
(`docker compose --profile eval up -d --wait`) y corridas previas de
`python -m evals.run_dedup_eval`:

    uv run --env-file .env python -X utf8 -m evals.inspect_eval \
        [--experiment incidentops-dedup-evals] [--run-name NOMBRE] \
        [--tracking-uri URI] [--output reporte.md]

Toma la corrida más reciente de cada `run_name`, imprime la tabla comparativa de métricas
`*/mean` y, por corrida, el detalle de cada caso ordenado por `incident_id`: salida
estructurada, rationale del sistema, expectativas y cada `Feedback` (scorer o juez).

Capas: lectura de MLflow (`load_experiment_report`), normalización pura
(`select_latest_runs`, `latest_metrics`, `case_from_trace`) y render puro
(`render_experiment_markdown`). Solo lee: no escribe nada en MLflow.

Desviaciones abiertas (spec 010 §5): D-G10 ampliada (`mlflow` sin ADR de stack) y D-G12 (la
consola y el reporte muestran títulos, `raw_text` y candidatos). Nunca se imprimen la URI de
tracking, claves ni mensajes de excepción (RNF-002). No importa `src/` ni
`evals.run_dedup_eval`, para no arrastrar psycopg ni LangGraph.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import mlflow

# Mismos valores que `evals.run_dedup_eval` (E12 exige que coincidan).
EXPERIMENT_NAME = "incidentops-dedup-evals"
DEFAULT_TRACKING_URI = "http://localhost:5000"
TRACKING_URI_ENV = "MLFLOW_TRACKING_URI"

PREDICT_SPAN_NAME = "predict_fn"
METRIC_SUFFIX = "/mean"
RUN_NAME_TAG = "mlflow.runName"
MISSING = "—"
NO_RUNS_TEXT = "_No hay corridas que mostrar._"
MISSING_PREDICTION_TEXT = (
    "_La traza no conserva el span `predict_fn`: no hay salida ni rationale que mostrar._"
)


class InspectEvalError(RuntimeError):
    """Fallo esperado del inspector. Nunca cita la URI de tracking ni claves.

    `str(error)` sigue el formato `[<código>] <campo>: <mensaje>`, como `EvalSeedError`.
    """

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(f"[{code}] {field}: {message}")
        self.code = code
        self.message = message
        self.field = field


# -- Modelo del reporte -------------------------------------------------------------------


@dataclass(frozen=True)
class FeedbackReport:
    """Un `Feedback` de scorer o juez: nombre, valor, rationale y código de error."""

    name: str
    value: Any
    rationale: Optional[str] = None
    error: Optional[str] = None


@dataclass(frozen=True)
class CaseReport:
    """Un caso evaluado: lo que entró, lo que salió, lo esperado y cómo se calificó."""

    incident_id: str
    case_id: Optional[str]
    inputs: Mapping[str, Any]
    outputs: Mapping[str, Any]
    expectations: Mapping[str, Any]
    feedbacks: Tuple[FeedbackReport, ...] = ()
    # False si la traza tiene spans pero ninguno es `predict_fn` (p. ej. la evaluación quedó
    # colgada de la traza autologueada de una llamada a Gemini): no hay entradas ni salidas.
    prediction_found: bool = True


@dataclass(frozen=True)
class RunReport:
    """La corrida más reciente de un `run_name` con sus métricas `*/mean` y sus casos."""

    run_name: str
    run_id: str
    start_time_ms: Optional[int]
    metrics: Mapping[str, float]
    cases: Tuple[CaseReport, ...] = ()
    ignored_traces: int = 0  # trazas sin expectativas ni feedback (autolog de embeddings, etc.)


@dataclass(frozen=True)
class ExperimentReport:
    experiment_name: str
    experiment_id: str
    runs: Tuple[RunReport, ...]


# -- Normalización (pura) -----------------------------------------------------------------


def _run_name_of(run: Any) -> str:
    info = getattr(run, "info", None)
    name = getattr(info, "run_name", None)
    if not name:
        tags = getattr(getattr(run, "data", None), "tags", None) or {}
        name = tags.get(RUN_NAME_TAG)
    return name or getattr(info, "run_id", None) or "sin-nombre"


def _start_time_of(run: Any) -> int:
    value = getattr(getattr(run, "info", None), "start_time", None)
    return value if isinstance(value, int) else 0


def select_latest_runs(runs: Iterable[Any]) -> List[Any]:
    """Una corrida por `run_name` (la de mayor `start_time`), en orden alfabético de nombre."""
    latest: Dict[str, Any] = {}
    for run in runs:
        name = _run_name_of(run)
        current = latest.get(name)
        if current is None or _start_time_of(run) > _start_time_of(current):
            latest[name] = run
    return [latest[name] for name in sorted(latest)]


def latest_metrics(metrics: Optional[Mapping[str, Any]]) -> Dict[str, float]:
    """Solo las métricas numéricas que terminan en `/mean` (agregaciones de evaluate)."""
    return {
        name: float(value)
        for name, value in (metrics or {}).items()
        if name.endswith(METRIC_SUFFIX) and isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def _parse_json_object(text: Any) -> Dict[str, Any]:
    if text is None:
        return {}
    if isinstance(text, Mapping):
        return dict(text)
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {"raw": str(text)}
    return dict(value) if isinstance(value, dict) else {"raw": value}


def _assessments(trace: Any, kind: str) -> List[Any]:
    search = getattr(trace, "search_assessments", None)
    if search is None:
        return []
    return list(search(type=kind) or [])


def _error_code(assessment: Any) -> Optional[str]:
    error = getattr(assessment, "error", None)
    if error is None:
        error = getattr(getattr(assessment, "feedback", None), "error", None)
    if error is None:
        return None
    # Solo el código: el mensaje puede traer detalles del proveedor (RNF-002).
    return getattr(error, "error_code", None) or type(error).__name__


def _feedback_value(assessment: Any) -> Any:
    if hasattr(assessment, "value"):
        return assessment.value
    return getattr(getattr(assessment, "feedback", None), "value", None)


def _expectation_value(assessment: Any) -> Any:
    if hasattr(assessment, "value"):
        return assessment.value
    return getattr(getattr(assessment, "expectation", None), "value", None)


def is_evaluation_trace(trace: Any) -> bool:
    """`True` si la traza tiene expectativas o feedback: es un caso de `evaluate`."""
    return bool(_assessments(trace, "expectation") or _assessments(trace, "feedback"))


def _prediction_of(trace: Any) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
    """Entradas y salidas de `predict_fn`, buscando su span en toda la traza.

    Sin spans (trazas resumidas), usa `request`/`response` del span raíz. Con spans pero sin
    ninguno llamado `predict_fn`, no inventa nada: devuelve vacíos y `False`.
    """
    data = getattr(trace, "data", None)
    spans = list(getattr(data, "spans", None) or [])
    if not spans:
        return (
            _parse_json_object(getattr(data, "request", None)),
            _parse_json_object(getattr(data, "response", None)),
            True,
        )
    for span in spans:
        if getattr(span, "name", None) == PREDICT_SPAN_NAME:
            return _parse_json_object(span.inputs), _parse_json_object(span.outputs), True
    return {}, {}, False


def case_from_trace(trace: Any) -> CaseReport:
    """Convierte una traza de `mlflow.genai.evaluate` en un `CaseReport` (FR-003)."""
    inputs, outputs, prediction_found = _prediction_of(trace)
    expectations = {
        assessment.name: _expectation_value(assessment) for assessment in _assessments(trace, "expectation")
    }
    feedbacks = tuple(
        sorted(
            (
                FeedbackReport(
                    name=assessment.name,
                    value=_feedback_value(assessment),
                    rationale=getattr(assessment, "rationale", None),
                    error=_error_code(assessment),
                )
                for assessment in _assessments(trace, "feedback")
            ),
            key=lambda item: item.name,
        )
    )
    case_id = expectations.get("case_id")
    case_id = str(case_id) if case_id is not None else None
    trace_id = getattr(getattr(trace, "info", None), "trace_id", None)
    incident_id = inputs.get("incident_id") or case_id or trace_id or "sin-id"
    return CaseReport(
        incident_id=str(incident_id),
        case_id=case_id,
        inputs=inputs,
        outputs=outputs,
        expectations=expectations,
        feedbacks=feedbacks,
        prediction_found=prediction_found,
    )


# -- Render (puro) ------------------------------------------------------------------------


def _format_metric(value: Optional[float]) -> str:
    return f"{value:.3f}" if isinstance(value, (int, float)) else MISSING


def _format_start(start_time_ms: Optional[int]) -> str:
    if not isinstance(start_time_ms, int) or start_time_ms <= 0:
        return MISSING
    instant = datetime.fromtimestamp(start_time_ms / 1000, tz=timezone.utc)
    return instant.strftime("%Y-%m-%d %H:%M:%S")


def _cell(value: Any) -> str:
    """Texto seguro dentro de una celda de tabla Markdown (FR-005)."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("|", "\\|").replace("\n", "<br>")


def _json_block(value: Mapping[str, Any]) -> List[str]:
    return ["```json", json.dumps(dict(value), ensure_ascii=False, indent=2, default=str), "```"]


def _table(rows: Sequence[Sequence[str]]) -> List[str]:
    header, *body = rows
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return lines


def _render_comparison(runs: Sequence[RunReport]) -> List[str]:
    metric_names = sorted({name for run in runs for name in run.metrics})
    rows: List[List[str]] = [["métrica", *(_cell(run.run_name) for run in runs)]]
    for name in metric_names:
        rows.append([_cell(name), *(_format_metric(run.metrics.get(name)) for run in runs)])
    rows.append(["run_id", *(_cell(run.run_id) for run in runs)])
    rows.append(["inicio (UTC)", *(_format_start(run.start_time_ms) for run in runs)])
    return _table(rows)


def _render_feedbacks(feedbacks: Sequence[FeedbackReport]) -> List[str]:
    if not feedbacks:
        return ["_Sin feedback registrado._"]
    rows: List[List[str]] = [["name", "value", "rationale"]]
    for feedback in feedbacks:
        value = _cell(f"error: {feedback.error}" if feedback.error else feedback.value)
        rationale = _cell(feedback.rationale) if feedback.rationale else MISSING
        rows.append([_cell(feedback.name), value, rationale])
    return _table(rows)


def _render_case(case: CaseReport) -> List[str]:
    title = f"### {case.incident_id} ({case.case_id})" if case.case_id else f"### {case.incident_id}"
    structured = {key: value for key, value in case.outputs.items() if key != "rationale"}
    rationale = case.outputs.get("rationale")
    lines = [title, "", "**Salida estructurada**", ""]
    if case.prediction_found:
        lines += [*_json_block(structured), ""]
        lines += ["**Rationale del sistema**", ""]
        lines += [str(rationale) if rationale else "_Sin rationale._", ""]
    else:
        lines += [MISSING_PREDICTION_TEXT, ""]
    lines += ["**Expectativas**", "", *_json_block(case.expectations), ""]
    lines += ["**Feedback**", "", *_render_feedbacks(case.feedbacks), ""]
    return lines


def render_experiment_markdown(experiment_name: str, runs: Sequence[RunReport]) -> str:
    """Reporte Markdown del experimento (FR-004). Pura: no lee reloj, entorno, red ni disco."""
    lines = [f"# Experimento `{experiment_name}`", ""]
    if not runs:
        return "\n".join([*lines, NO_RUNS_TEXT, ""])
    lines += ["## Comparación de métricas", "", *_render_comparison(runs), ""]
    for run in runs:
        cases = sorted(run.cases, key=lambda case: (case.incident_id, case.case_id or ""))
        summary = f"run_id: `{run.run_id}` · casos: {len(cases)}"
        if run.ignored_traces:
            summary += f" · trazas sin evaluación ignoradas: {run.ignored_traces}"
        missing = sum(1 for case in cases if not case.prediction_found)
        if missing:
            summary += f" · casos sin `predict_fn`: {missing}"
        lines += [f"## {run.run_name}", "", summary, ""]
        if not cases:
            lines += ["_La corrida no tiene trazas._", ""]
        for case in cases:
            lines += _render_case(case)
    return "\n".join(lines).rstrip("\n") + "\n"


# -- Lectura de MLflow (FR-002) -----------------------------------------------------------


def _run_filter(run_name: Optional[str]) -> str:
    if run_name is None:
        return ""
    if not run_name.strip() or "'" in run_name:
        raise InspectEvalError(
            "eval_run_name_invalid", "debe ser texto no vacío y sin comillas simples.", "run_name"
        )
    return f"tags.{RUN_NAME_TAG} = '{run_name}'"


def load_experiment_report(experiment_name: str, run_name: Optional[str] = None) -> ExperimentReport:
    """Lee el experimento y arma un `RunReport` por la corrida más reciente de cada nombre.

    Raises:
        InspectEvalError: `eval_run_name_invalid`, `eval_experiment_not_found` o
            `eval_runs_not_found`.
    """
    filter_string = _run_filter(run_name)
    experiment = mlflow.get_experiment_by_name(experiment_name)
    if experiment is None:
        raise InspectEvalError("eval_experiment_not_found", f"no existe '{experiment_name}'.", "experiment")
    experiment_id = experiment.experiment_id
    runs = mlflow.search_runs(
        experiment_ids=[experiment_id],
        filter_string=filter_string,
        order_by=["attributes.start_time DESC"],
        output_format="list",
    )
    selected = select_latest_runs(runs or [])
    if not selected:
        field = "run_name" if run_name is not None else "experiment"
        target = f"'{run_name}'" if run_name is not None else f"el experimento '{experiment_name}'"
        raise InspectEvalError("eval_runs_not_found", f"no hay corridas para {target}.", field)

    reports: List[RunReport] = []
    for run in selected:
        run_id = run.info.run_id
        traces = list(mlflow.search_traces(locations=[experiment_id], run_id=run_id, return_type="list") or [])
        evaluated = [trace for trace in traces if is_evaluation_trace(trace)]
        reports.append(
            RunReport(
                run_name=_run_name_of(run),
                run_id=run_id,
                start_time_ms=_start_time_of(run) or None,
                metrics=latest_metrics(getattr(getattr(run, "data", None), "metrics", None)),
                cases=tuple(case_from_trace(trace) for trace in evaluated),
                ignored_traces=len(traces) - len(evaluated),
            )
        )
    return ExperimentReport(experiment_name, experiment_id, tuple(reports))


# -- Comando (FR-001, FR-006, FR-007) -----------------------------------------------------


def resolve_tracking_uri(explicit: Optional[str] = None) -> str:
    """`--tracking-uri` → `MLFLOW_TRACKING_URI` → `http://localhost:5000` (valores recortados)."""
    for candidate in (explicit, os.environ.get(TRACKING_URI_ENV)):
        value = (candidate or "").strip()
        if value:
            return value
    return DEFAULT_TRACKING_URI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.inspect_eval",
        description="Inspecciona las corridas de evaluación de duplicados guardadas en MLflow.",
    )
    parser.add_argument("--experiment", default=EXPERIMENT_NAME, help=f"experimento (por defecto {EXPERIMENT_NAME}).")
    parser.add_argument("--run-name", default=None, help="muestra solo la corrida más reciente con este nombre.")
    parser.add_argument(
        "--tracking-uri", default=None, help=f"servidor MLflow (por defecto {TRACKING_URI_ENV} o {DEFAULT_TRACKING_URI})."
    )
    parser.add_argument("--output", default=None, type=Path, help="ruta opcional del reporte Markdown.")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Imprime el reporte y opcionalmente lo exporta; `0` éxito, `1` cualquier fallo."""
    args = _build_parser().parse_args(argv)
    try:
        mlflow.set_tracking_uri(resolve_tracking_uri(args.tracking_uri))
        report = load_experiment_report(args.experiment, args.run_name)
        markdown = render_experiment_markdown(report.experiment_name, report.runs)
        if args.output is not None:
            output: Path = args.output
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(markdown, encoding="utf-8")
    except InspectEvalError as error:
        print(f"error {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 — solo el tipo: el mensaje podría tener secretos.
        print(f"error [eval_inspect_failed]: fallo inesperado ({type(error).__name__})", file=sys.stderr)
        return 1
    sys.stdout.write(markdown)
    if args.output is not None:
        print(f"reporte escrito en {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
