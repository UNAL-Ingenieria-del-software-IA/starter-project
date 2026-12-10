"""Evaluación MLflow 3 del triaje: reglas (línea base) vs. agente LangGraph (spec 012, H006).

Uso, desde la raíz del repositorio y con `db-eval` y `mlflow` levantados
(`docker compose --profile eval up -d --wait db-eval mlflow`):

    uv run --env-file .env python -X utf8 -m evals.run_triage_eval [--skip-judge]

Prepara `db-eval` con el corpus canónico (spec 008), ejecuta las corridas
`triage_rules_baseline` y `triage_langgraph_agent` en el experimento
`incidentops-triage-evals` e imprime una tabla comparativa.

- `predict_fn` llama al clasificador directamente y proyecta con `to_contract`, la misma
  proyección pública de REST, CLI y MCP (R2). Nunca guarda ni indexa nada (FR-009).
- El reporte de cada caso lleva el id de su incidente de origen, así el propio agente lo
  excluye de su contexto (R1, FR-008).
- La línea base delega en `RuleBasedTriageClassifier()` y se publica como
  `heuristic_baseline` después de la proyección; el dominio no cambia (R3).
- No importa `evals.run_dedup_eval` (R10): los dos ejecutores evolucionan por separado.

Desviaciones abiertas (spec 012 §4): D-G10 (`mlflow` sin ADR de stack) y D-G11 ampliada (las
trazas guardan reportes y justificaciones; el agente y el juez envían texto a Gemini). La
consola nunca muestra URLs, claves, textos de reportes ni justificaciones (RNF-005).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import mlflow
import mlflow.genai

from evals.scorers.triage_scorers import (
    DOMAIN_SEVERITIES,
    DOMAIN_TEAMS,
    JUDGE_NAME,
    STRATEGY_AGENT,
    STRATEGY_BASELINE,
    STRATEGY_FALLBACK,
    build_triage_rationale_judge,
    domain_contract_and_strategy,
    resolve_judge_model,
    severity_exact_match,
    team_exact_match,
)
from evals.seed_corpus import EvalSeedError, prepare_eval_environment, resolve_eval_database_url
from src.adapters.outbound.langgraph_triage_agent import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_CONTEXT_LIMIT,
    DEFAULT_MIN_SIMILARITY,
    LangGraphTriageAgent,
)
from src.adapters.outbound.pgvector_semantic_store import (
    DEFAULT_EMBEDDING_MODEL,
    PgVectorIncidentSemanticStore,
)
from src.application.ports import IncidentSemanticSearchPort, TriageClassifierPort
from src.application.services import to_contract
from src.domain.models import IncidentReport, TriageResult
from src.domain.triage_rules import RuleBasedTriageClassifier

EXPERIMENT_NAME = "incidentops-triage-evals"
DEFAULT_TRACKING_URI = "http://localhost:5000"
TRACKING_URI_ENV = "MLFLOW_TRACKING_URI"
MAX_WORKERS_ENV = "MLFLOW_GENAI_EVAL_MAX_WORKERS"
RUN_BASELINE = "triage_rules_baseline"
RUN_AGENT = "triage_langgraph_agent"

_DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
DATASET_PATH: Path = _DATASETS_DIR / "triage_golden.json"
AUDIT_PATH: Path = _DATASETS_DIR / "triage_judge_audit.json"

NUM_CASES = 10
CASE_KEYS = frozenset({"case_id", "category", "inputs", "expectations"})
INPUT_KEYS = frozenset({"incident_id", "raw_text", "source_incident_id"})
EXPECTATION_KEYS = frozenset({"severity", "recommended_team", "expected_agent_strategy", "notes"})
AUDIT_KEYS = frozenset({"audited_at", "auditor_role", "judge_model", "dataset_sha256", "ratings", "agreements"})
MIN_AUDIT_RATINGS = 10
AGREEMENT_THRESHOLD_PCT = 80.0

COUNT_METRICS = {
    STRATEGY_AGENT: "answered_by_agent",
    STRATEGY_FALLBACK: "answered_by_fallback",
    STRATEGY_BASELINE: "answered_by_baseline",
}

_CASE_ID = re.compile(r"^TRIAGE-(0[1-9]|10)$")
_SOURCE_ID = re.compile(r"^INC-10(0[1-9]|10)$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
_GEMINI_MODEL_ENV = "GEMINI_MODEL"
_GEMINI_EMBEDDING_MODEL_ENV = "GEMINI_EMBEDDING_MODEL"
_INFORMATIVE = "informativa: sin auditoría humana vigente"


# -- Dataset (FR-001, FR-002) ------------------------------------------------------------


def _dataset_error(message: str, field: str = "dataset") -> EvalSeedError:
    return EvalSeedError("eval_dataset_invalid", message, field)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _exact_keys(case_id: str, data: Mapping[str, Any], expected: frozenset, field: str) -> None:
    keys = set(data)
    if keys == expected:
        return
    detail = []
    if expected - keys:
        detail.append("faltan " + ", ".join(sorted(expected - keys)))
    if keys - expected:
        detail.append("sobran " + ", ".join(sorted(keys - expected)))
    raise _dataset_error(f"{case_id}: {'; '.join(detail)}.", field)


def _validate_case(position: int, item: Any) -> Dict[str, Any]:
    if not isinstance(item, dict):
        raise _dataset_error(f"el elemento {position} no es un objeto.")
    case_id = item.get("case_id")
    if not isinstance(case_id, str) or not _CASE_ID.match(case_id):
        raise _dataset_error(f"el elemento {position} no trae un 'case_id' TRIAGE-01…TRIAGE-10.", "case_id")
    _exact_keys(case_id, item, CASE_KEYS, "case")
    if not _is_text(item["category"]):
        raise _dataset_error(f"{case_id}: 'category' debe ser texto no vacío.", "category")

    inputs = item["inputs"]
    if not isinstance(inputs, dict):
        raise _dataset_error(f"{case_id}: 'inputs' debe ser un objeto.", "inputs")
    _exact_keys(case_id, inputs, INPUT_KEYS, "inputs")
    for key in ("incident_id", "raw_text"):
        if not _is_text(inputs[key]):
            raise _dataset_error(f"{case_id}: '{key}' debe ser texto no vacío.", f"inputs.{key}")
    source = inputs["source_incident_id"]
    if source is not None and not (isinstance(source, str) and _SOURCE_ID.match(source)):
        raise _dataset_error(f"{case_id}: el origen debe ser INC-1001…INC-1010 o null.", "inputs.source_incident_id")
    if inputs["incident_id"] != (source or case_id):
        raise _dataset_error(
            f"{case_id}: 'incident_id' debe ser el incidente de origen o, sin origen, el case_id.",
            "inputs.incident_id",
        )

    expectations = item["expectations"]
    if not isinstance(expectations, dict):
        raise _dataset_error(f"{case_id}: 'expectations' debe ser un objeto.", "expectations")
    _exact_keys(case_id, expectations, EXPECTATION_KEYS, "expectations")
    if expectations["severity"] not in DOMAIN_SEVERITIES:
        raise _dataset_error(f"{case_id}: severidad fuera del dominio.", "expectations.severity")
    if expectations["recommended_team"] not in DOMAIN_TEAMS:
        raise _dataset_error(f"{case_id}: equipo fuera del dominio.", "expectations.recommended_team")
    if expectations["expected_agent_strategy"] != STRATEGY_AGENT:
        raise _dataset_error(
            f"{case_id}: la estrategia esperada debe ser '{STRATEGY_AGENT}'.", "expectations.expected_agent_strategy"
        )
    if not _is_text(expectations["notes"]):
        raise _dataset_error(f"{case_id}: 'notes' debe ser texto no vacío.", "expectations.notes")
    return {
        "inputs": dict(inputs),
        "expectations": {**expectations, "case_id": case_id, "category": item["category"]},
    }


def load_triage_dataset(path: Path = DATASET_PATH) -> List[Dict[str, Any]]:
    """Carga el dataset graduado como `[{"inputs": …, "expectations": …}]` (FR-001, FR-002).

    Cada `inputs` trae exactamente las llaves de `predict_fn`, porque MLflow 3 la llama con
    `predict_fn(**inputs)`. Los literales de severidad y equipo se leen del dominio.

    Raises:
        EvalSeedError: `eval_dataset_invalid`, nombrando el caso o la cobertura y el campo.
    """
    try:
        items = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _dataset_error(f"no se pudo leer '{Path(path).name}' como JSON.") from None
    if not isinstance(items, list) or len(items) != NUM_CASES:
        found = len(items) if isinstance(items, list) else "ninguno"
        raise _dataset_error(f"debe tener exactamente {NUM_CASES} casos (tiene {found}).")
    dataset = [_validate_case(position, item) for position, item in enumerate(items, start=1)]

    case_ids = [row["expectations"]["case_id"] for row in dataset]
    repeated = sorted({case_id for case_id in case_ids if case_ids.count(case_id) > 1})
    if repeated:
        raise _dataset_error(f"'case_id' repetido: {', '.join(repeated)}.", "case_id")
    missing_severities = DOMAIN_SEVERITIES - {row["expectations"]["severity"] for row in dataset}
    if missing_severities:
        raise _dataset_error(
            f"cobertura incompleta: falta la severidad {', '.join(sorted(missing_severities))}.",
            "expectations.severity",
        )
    missing_teams = DOMAIN_TEAMS - {row["expectations"]["recommended_team"] for row in dataset}
    if missing_teams:
        raise _dataset_error(
            f"cobertura incompleta: falta el equipo {', '.join(sorted(missing_teams))}.",
            "expectations.recommended_team",
        )
    return dataset


def dataset_sha256(path: Path = DATASET_PATH) -> str:
    """SHA-256 (hex minúsculo) del dataset con fines de línea normalizados a LF (R8).

    Normalizar evita que un checkout con `core.autocrlf` invalide la auditoría.
    """
    content = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


# -- Clasificador activo y predict_fn (FR-007–FR-009) ------------------------------------


class RulesBaselineClassifier:
    """Línea base: delega en `RuleBasedTriageClassifier()` y se publica como `heuristic_baseline`.

    La reetiqueta ocurre en `predict_fn`, después de `to_contract`; el `TriageResult` del
    dominio no se toca (R3).
    """

    published_strategy = STRATEGY_BASELINE

    def classify_incident(self, report: IncidentReport) -> TriageResult:
        return RuleBasedTriageClassifier().classify_incident(report)

    def __repr__(self) -> str:
        return "RulesBaselineClassifier()"


@dataclass(frozen=True)
class ClassifierRuntime:
    """Clasificador de una corrida. Inmutable salvo la estrategia por caso, con candado (R6).

    Guarda la última estrategia publicada **por `incident_id`**: MLflow llama una vez de más a
    `predict_fn` para validarla antes de evaluar, y esa llamada no debe contar como otro caso.
    """

    label: str
    classifier: TriageClassifierPort
    strategies: Dict[str, str] = field(default_factory=dict, compare=False)
    _lock: Any = field(default_factory=threading.Lock, compare=False, repr=False)

    def record(self, incident_id: str, strategy: str) -> None:
        with self._lock:
            self.strategies[incident_id] = strategy

    def count_metrics(self) -> Dict[str, int]:
        with self._lock:
            counts = Counter(self.strategies.values())
        return {metric: counts.get(strategy, 0) for strategy, metric in COUNT_METRICS.items()}


_ACTIVE: Optional[ClassifierRuntime] = None


@contextmanager
def use_classifier(runtime: ClassifierRuntime) -> Iterator[ClassifierRuntime]:
    """Fija el clasificador de `predict_fn` dentro del bloque y lo quita al salir."""
    global _ACTIVE
    _ACTIVE = runtime
    try:
        yield runtime
    finally:
        _ACTIVE = None


def predict_fn(incident_id: str, raw_text: str, source_incident_id: Optional[str]) -> Dict[str, Any]:
    """Clasifica un caso con el clasificador activo; MLflow la llama con `**inputs` (FR-007).

    Devuelve el contrato público de triaje más `rationale` (notas de `analysis`) y
    `source_incident_id`. No guarda ni indexa nada (FR-009).
    """
    runtime = _ACTIVE
    if runtime is None:
        raise RuntimeError("No hay clasificador configurado: usa use_classifier() antes de evaluar.")
    result = runtime.classifier.classify_incident(IncidentReport(incident_id, raw_text))
    outputs = to_contract(result)
    relabel = getattr(runtime.classifier, "published_strategy", None)
    if relabel:
        outputs["strategy"] = relabel
    outputs["rationale"] = "\n".join(outputs["analysis"])
    outputs["source_incident_id"] = source_incident_id
    runtime.record(incident_id, outputs["strategy"])
    return outputs


# -- Auditoría humana del juez (FR-013) --------------------------------------------------


@dataclass(frozen=True)
class AuditStatus:
    """Estado del registro de auditoría: `none`, `stale`, `invalid` o `current`."""

    state: str
    agreement_pct: Optional[float] = None
    audited_at: Optional[str] = None
    invalid_field: Optional[str] = None

    @property
    def is_current(self) -> bool:
        return self.state == "current"

    @property
    def param_value(self) -> str:
        return f"{self.agreement_pct:.1f}" if self.is_current and self.agreement_pct is not None else "none"

    def judge_note(self) -> str:
        if not self.is_current or self.agreement_pct is None:
            return _INFORMATIVE
        note = f"acuerdo humano {self.agreement_pct:.0f} % ({self.audited_at})"
        if self.agreement_pct < AGREEMENT_THRESHOLD_PCT:
            note += "; bajo el umbral: recalibrar"
        return note


NO_AUDIT = AuditStatus("none")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _first_invalid_field(record: Any) -> Optional[str]:
    if not isinstance(record, dict):
        return "registro"
    missing_or_extra = sorted(set(record) ^ AUDIT_KEYS)
    if missing_or_extra:
        return missing_or_extra[0]
    try:
        date.fromisoformat(record["audited_at"])
    except (TypeError, ValueError):
        return "audited_at"
    if not _is_text(record["auditor_role"]):
        return "auditor_role"
    if not _is_text(record["judge_model"]):
        return "judge_model"
    if not isinstance(record["dataset_sha256"], str) or not _SHA256.match(record["dataset_sha256"]):
        return "dataset_sha256"
    if not _is_int(record["ratings"]) or record["ratings"] < MIN_AUDIT_RATINGS:
        return "ratings"
    if not _is_int(record["agreements"]) or not 0 <= record["agreements"] <= record["ratings"]:
        return "agreements"
    return None


def load_judge_audit(path: Path, *, judge_model: str, dataset_sha: str) -> AuditStatus:
    """Lee el registro de auditoría y lo compara con el juez y el dataset vigentes. Nunca lanza."""
    path = Path(path)
    if not path.exists():
        return NO_AUDIT
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AuditStatus("invalid", invalid_field="registro")
    invalid = _first_invalid_field(record)
    if invalid is not None:
        return AuditStatus("invalid", invalid_field=invalid)
    if record["judge_model"].strip() != judge_model or record["dataset_sha256"] != dataset_sha:
        return AuditStatus("stale")
    pct = 100.0 * record["agreements"] / record["ratings"]
    return AuditStatus("current", agreement_pct=pct, audited_at=record["audited_at"])


# -- Componentes y corridas (FR-010, FR-012) ---------------------------------------------


@dataclass
class EvalComponents:
    """Dependencias abiertas sobre `db-eval` para la corrida del agente."""

    semantic_search: IncidentSemanticSearchPort
    agent: TriageClassifierPort
    chat_model: str
    embedding_model: str
    closeables: Tuple[Any, ...] = ()


def open_eval_components() -> EvalComponents:
    """Compone el almacén pgvector sobre `db-eval` y el agente de triaje (R11).

    `prepare_eval_environment()` ya validó la URL y `GEMINI_API_KEY`; aquí no se repite.
    """
    eval_dsn = resolve_eval_database_url()
    key = (os.environ.get(_GEMINI_API_KEY_ENV) or "").strip()
    chat_model = (os.environ.get(_GEMINI_MODEL_ENV) or "").strip() or DEFAULT_CHAT_MODEL
    embedding_model = (os.environ.get(_GEMINI_EMBEDDING_MODEL_ENV) or "").strip() or DEFAULT_EMBEDDING_MODEL
    store = PgVectorIncidentSemanticStore(eval_dsn, api_key=key, model=embedding_model)
    agent = LangGraphTriageAgent(store, RuleBasedTriageClassifier(), api_key=key, model=chat_model)
    return EvalComponents(store, agent, chat_model, embedding_model, (store,))


def _close_quietly(resource: Any) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001 — cerrar no debe ocultar el resultado de la corrida.
            pass


def _metrics_of(result: Any) -> Dict[str, Any]:
    metrics = getattr(result, "metrics", None) or {}
    return {name: value for name, value in metrics.items() if isinstance(value, (int, float))}


def _run_one(
    *,
    runtime: ClassifierRuntime,
    dataset: List[Dict[str, Any]],
    scorers: List[Any],
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    with use_classifier(runtime):
        with mlflow.start_run(run_name=runtime.label) as run:
            mlflow.log_params(dict(params))
            # Traza explícita: si no, MLflow ve la traza del autolog de Gemini al validar
            # `predict_fn`, no la envuelve y cuelga las evaluaciones de `generate_content`, sin
            # entradas, salidas ni `rationale` del caso. Las llamadas a Gemini quedan como hijas.
            traced_predict = mlflow.trace(predict_fn, name="predict_fn")
            result = mlflow.genai.evaluate(data=dataset, predict_fn=traced_predict, scorers=scorers)
            counts = runtime.count_metrics()
            mlflow.log_metrics(dict(counts))
            run_id = getattr(getattr(run, "info", None), "run_id", None) or getattr(result, "run_id", None)
    return {"run_id": run_id, **_metrics_of(result), **counts}


@dataclass(frozen=True)
class EvalOutcome:
    """Resultado de `run_evaluation`: métricas por corrida y estado de la auditoría."""

    results: Dict[str, Dict[str, Any]]
    audit: AuditStatus
    judge_label: str


def run_evaluation(
    *,
    skip_judge: bool = False,
    dataset_path: Path = DATASET_PATH,
    prepare: Optional[Callable[[], Any]] = None,
    open_components: Optional[Callable[[], EvalComponents]] = None,
    judge_factory: Optional[Callable[[], Any]] = None,
    audit_path: Path = AUDIT_PATH,
) -> EvalOutcome:
    """Ejecuta `triage_rules_baseline` y `triage_langgraph_agent` en ese orden (FR-010).

    `prepare`, `open_components` y `judge_factory` se resuelven al llamar (por defecto,
    `prepare_eval_environment`, `open_eval_components` y `build_triage_rationale_judge`).
    """
    prepare = prepare or prepare_eval_environment
    open_components = open_components or open_eval_components
    judge_factory = judge_factory or build_triage_rationale_judge

    dataset = load_triage_dataset(dataset_path)
    dataset_sha = dataset_sha256(dataset_path)
    os.environ.setdefault(MAX_WORKERS_ENV, "1")
    mlflow.set_tracking_uri((os.environ.get(TRACKING_URI_ENV) or "").strip() or DEFAULT_TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT_NAME)

    prepare()
    components = open_components()
    try:
        judge: Optional[Any] = None
        audit = NO_AUDIT
        if skip_judge:
            judge_label = "skipped"
        else:
            try:
                judge = judge_factory()
                judge_label = resolve_judge_model()
            except Exception as exc:  # noqa: BLE001 — FR-012: el juez es opcional.
                print(f"aviso: juez desactivado ({type(exc).__name__})", file=sys.stderr)
                judge, judge_label = None, "disabled"
            if judge is not None:
                audit = load_judge_audit(audit_path, judge_model=judge_label, dataset_sha=dataset_sha)
                if audit.state == "invalid":
                    print(f"aviso: auditoría del juez inválida ({audit.invalid_field})", file=sys.stderr)
        deterministic = [severity_exact_match, team_exact_match, domain_contract_and_strategy]
        scorers = deterministic + ([judge] if judge is not None else [])

        common = {
            "dataset": Path(dataset_path).name,
            "dataset_sha256": dataset_sha,
            "num_cases": len(dataset),
            "judge_model": judge_label,
            "judge_human_agreement": audit.param_value,
        }
        results: Dict[str, Dict[str, Any]] = {}
        results[RUN_BASELINE] = _run_one(
            runtime=ClassifierRuntime(RUN_BASELINE, RulesBaselineClassifier()),
            dataset=dataset,
            scorers=scorers,
            params={
                **common,
                "classifier": "RuleBasedTriageClassifier",
                "chat_model": "none",
                "embedding_model": "none",
                "context_min_similarity": "none",
                "context_limit": "none",
            },
        )
        results[RUN_AGENT] = _run_one(
            runtime=ClassifierRuntime(RUN_AGENT, components.agent),
            dataset=dataset,
            scorers=scorers,
            params={
                **common,
                "classifier": "LangGraphTriageAgent",
                "chat_model": components.chat_model,
                "embedding_model": components.embedding_model,
                "context_min_similarity": DEFAULT_MIN_SIMILARITY,
                "context_limit": DEFAULT_CONTEXT_LIMIT,
            },
        )
        return EvalOutcome(results, audit, judge_label)
    finally:
        for resource in components.closeables:
            _close_quietly(resource)


# -- Resumen y comando (FR-011) ----------------------------------------------------------


def _strategy_counts(run: str, values: Mapping[str, Any]) -> str:
    def count(metric: str) -> int:
        value = values.get(metric)
        return int(value) if isinstance(value, (int, float)) else 0

    if run == RUN_BASELINE:
        return f"{run} baseline={count('answered_by_baseline')}"
    return f"{run} agente={count('answered_by_agent')} respaldo={count('answered_by_fallback')}"


def format_summary(results: Mapping[str, Mapping[str, Any]], audit: AuditStatus = NO_AUDIT) -> str:
    """Tabla de texto: una fila por medida y una columna por corrida (`—` si falta).

    Añade la marca del juez según la auditoría, los conteos por estrategia y los
    identificadores de corrida. Nunca incluye textos de reportes ni justificaciones.
    """
    runs = list(results)
    hidden = {"run_id", *COUNT_METRICS.values()}
    metrics = sorted({name for values in results.values() for name in values if name not in hidden})
    header = ["métrica", *runs]
    rows = [header]
    for name in metrics:
        row = [name]
        for run in runs:
            value = results[run].get(name)
            row.append(f"{value:.3f}" if isinstance(value, (int, float)) else "—")
        rows.append(row)
    widths = [max(len(row[index]) for row in rows) for index in range(len(header))]
    lines = []
    for row in rows:
        line = "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip()
        if row[0] == f"{JUDGE_NAME}/mean":
            line += f"   ({audit.judge_note()})"
        lines.append(line)
    lines.insert(1, "  ".join("-" * width for width in widths))
    lines.append("")
    lines.append("casos por estrategia: " + " · ".join(_strategy_counts(run, results[run]) for run in runs))
    for run in runs:
        lines.append(f"{run}: run_id={results[run].get('run_id') or '—'}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Ejecuta las corridas e imprime el resumen; `0` éxito, `1` cualquier fallo."""
    parser = argparse.ArgumentParser(
        prog="python -m evals.run_triage_eval",
        description="Compara el triaje por reglas y el agente LangGraph con MLflow 3.",
    )
    parser.add_argument("--skip-judge", action="store_true", help="solo scorers deterministas (sin juez LLM).")
    args = parser.parse_args(argv)
    try:
        outcome = run_evaluation(skip_judge=args.skip_judge)
    except EvalSeedError as error:
        print(f"error {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 — solo el tipo: el mensaje podría tener secretos.
        print(f"error [eval_run_failed]: fallo inesperado ({type(error).__name__})", file=sys.stderr)
        return 1
    print(f"Experimento '{EXPERIMENT_NAME}': resumen comparativo")
    print(format_summary(outcome.results, outcome.audit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
