"""Evaluación MLflow 3 del detector de duplicados: línea base heurística vs. LangGraph (spec 009).

Uso, desde la raíz del repositorio y con `db-eval` y `mlflow` levantados
(`docker compose --profile eval up -d --wait`):

    uv run --env-file .env python -X utf8 -m evals.run_dedup_eval [--skip-judge]

Prepara `db-eval` con el corpus canónico (spec 008), ejecuta dos corridas nombradas en el
experimento `incidentops-dedup-evals` y imprime una tabla comparativa de métricas.

- `predict_fn` llama al detector directamente: las consultas nunca se guardan ni indexan,
  así un caso no contamina al siguiente (FR-007).
- La estrategia del grafo no sale del puerto; se deriva de envoltorios que registran lo que
  hicieron la búsqueda semántica y el verificador (inyectados por el constructor público).
- El `rationale` es una plantilla determinista con la evidencia que vio el detector.

Desviaciones abiertas (spec 009 §5): D-G9 ampliada (composición fuera de `src/main.py`),
D-G10 activada (`mlflow` sin ADR de stack) y D-G11 (las trazas de MLflow guardan títulos y
`raw_text`; el juez los envía a Gemini). La consola nunca muestra URLs, claves, títulos ni
`raw_text` (RNF-002).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import mlflow
import mlflow.genai

from evals.scorers.dedup_scorers import (
    STRATEGY_AGENT,
    STRATEGY_FALLBACK,
    STRATEGY_SHORT_CIRCUIT,
    build_dedup_rationale_judge,
    duplicate_decision_exact,
    resolve_judge_model,
    short_circuit_strategy,
)
from evals.seed_corpus import (
    EvalSeedError,
    _close_quietly,
    prepare_eval_environment,
    resolve_eval_database_url,
)
from src.adapters.outbound.factory import create_repository
from src.adapters.outbound.heuristic_duplicate_detector import HeuristicDuplicateDetector
from src.adapters.outbound.langgraph_duplicate_detector import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_LLM_TIMEOUT_SECONDS,
    RETRIEVAL_MIN_SIMILARITY,
    DuplicateVerifier,
    GeminiDuplicateVerifier,
    LangGraphDuplicateDetector,
)
from src.adapters.outbound.observability import configure_mlflow_tracing
from src.adapters.outbound.pgvector_semantic_store import (
    DEFAULT_EMBEDDING_MODEL,
    PgVectorIncidentSemanticStore,
)
from src.application.ports import (
    IncidentRepositoryPort,
    IncidentSemanticSearchPort,
    SimilarIncidentMatch,
)

EXPERIMENT_NAME = "incidentops-dedup-evals"
DEFAULT_TRACKING_URI = "http://localhost:5000"
TRACKING_URI_ENV = "MLFLOW_TRACKING_URI"
MAX_WORKERS_ENV = "MLFLOW_GENAI_EVAL_MAX_WORKERS"
BASELINE_RUN_NAME = "dedup_heuristic_baseline"
AGENT_RUN_NAME = "dedup_langgraph_agent"
STRATEGY_BASELINE = "heuristic_baseline"

DEFAULT_DATASET_PATH: Path = Path(__file__).resolve().parent / "datasets" / "dedup_golden.json"

INPUT_KEYS = frozenset({"incident_id", "title", "raw_text", "duplicate_group_key"})
EXPECTED_STRATEGIES = frozenset({STRATEGY_AGENT, STRATEGY_SHORT_CIRCUIT})

_GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
_GEMINI_MODEL_ENV = "GEMINI_MODEL"
_GEMINI_EMBEDDING_MODEL_ENV = "GEMINI_EMBEDDING_MODEL"
_SNIPPET_IN_RATIONALE = 120


# -- Dataset (FR-005) --------------------------------------------------------------------


def _dataset_error(message: str, field: str = "dataset") -> EvalSeedError:
    return EvalSeedError("eval_dataset_invalid", message, field)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_case(position: int, item: Any) -> Dict[str, Any]:
    if not isinstance(item, dict):
        raise _dataset_error(f"el elemento {position} no es un objeto.")
    case_id = item.get("case_id")
    if not _is_text(case_id):
        raise _dataset_error(f"el elemento {position} no trae 'case_id'.", "case_id")
    if not _is_text(item.get("category")):
        raise _dataset_error(f"{case_id} no trae 'category'.", "category")

    inputs = item.get("inputs")
    if not isinstance(inputs, dict):
        raise _dataset_error(f"{case_id} no trae 'inputs'.", "inputs")
    keys = set(inputs)
    if keys != INPUT_KEYS:
        detail = []
        if INPUT_KEYS - keys:
            detail.append("faltan " + ", ".join(sorted(INPUT_KEYS - keys)))
        if keys - INPUT_KEYS:
            detail.append("sobran " + ", ".join(sorted(keys - INPUT_KEYS)))
        raise _dataset_error(f"{case_id}: {'; '.join(detail)}.", "inputs")
    for key in ("incident_id", "title", "raw_text"):
        if not _is_text(inputs[key]):
            raise _dataset_error(f"{case_id}: '{key}' debe ser texto no vacío.", f"inputs.{key}")
    group_key = inputs["duplicate_group_key"]
    if group_key is not None and not _is_text(group_key):
        raise _dataset_error(f"{case_id}: la clave debe ser texto o null.", "inputs.duplicate_group_key")

    expectations = item.get("expectations")
    if not isinstance(expectations, dict):
        raise _dataset_error(f"{case_id} no trae 'expectations'.", "expectations")
    if not isinstance(expectations.get("is_duplicate"), bool):
        raise _dataset_error(f"{case_id}: 'is_duplicate' debe ser booleano.", "expectations.is_duplicate")
    duplicate_of = expectations.get("duplicate_of")
    if not isinstance(duplicate_of, list) or not all(_is_text(value) for value in duplicate_of):
        raise _dataset_error(f"{case_id}: 'duplicate_of' debe ser una lista de ids.", "expectations.duplicate_of")
    if expectations.get("expected_agent_strategy") not in EXPECTED_STRATEGIES:
        raise _dataset_error(
            f"{case_id}: 'expected_agent_strategy' no es válida.", "expectations.expected_agent_strategy"
        )
    return {
        "inputs": dict(inputs),
        "expectations": {**expectations, "case_id": case_id, "category": item["category"]},
    }


def load_dedup_dataset(path: Path = DEFAULT_DATASET_PATH) -> List[Dict[str, Any]]:
    """Carga el dataset golden como `[{"inputs": …, "expectations": …}]` (FR-005).

    Cada `inputs` trae exactamente las llaves de `predict_fn`, porque MLflow 3 la llama con
    `predict_fn(**inputs)`.

    Raises:
        EvalSeedError: `eval_dataset_invalid`, nombrando el caso y el campo.
    """
    try:
        items = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _dataset_error(f"no se pudo leer '{Path(path).name}' como JSON.") from None
    if not isinstance(items, list) or not items:
        raise _dataset_error("debe ser una lista no vacía de casos.")
    dataset = [_validate_case(position, item) for position, item in enumerate(items, start=1)]
    case_ids = [row["expectations"]["case_id"] for row in dataset]
    if len(set(case_ids)) != len(case_ids):
        raise _dataset_error("hay 'case_id' repetidos.", "case_id")
    return dataset


# -- Envoltorios de registro -------------------------------------------------------------


class _RecordingSemanticSearch:
    """Delega en la búsqueda real y guarda qué devolvió o qué excepción lanzó."""

    def __init__(self, inner: IncidentSemanticSearchPort) -> None:
        self._inner = inner
        self.matches: List[SimilarIncidentMatch] = []
        self.error: Optional[str] = None

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        # El detector nunca indexa (spec 007 FR-009); si lo hiciera, sería un fallo del eval.
        raise RuntimeError("predict_fn no debe indexar consultas.")

    def search_similar(
        self,
        query_text: str,
        limit: int = 5,
        only_open: bool = True,
        exclude_incident_id: Optional[str] = None,
        min_similarity: float = 0.45,
    ) -> List[SimilarIncidentMatch]:
        try:
            matches = list(
                self._inner.search_similar(
                    query_text,
                    limit=limit,
                    only_open=only_open,
                    exclude_incident_id=exclude_incident_id,
                    min_similarity=min_similarity,
                )
            )
        except Exception as exc:
            self.error = type(exc).__name__
            raise
        self.matches = matches
        return matches


class _RecordingVerifier:
    """Delega en el verificador real y registra si se llamó y qué ids confirmó."""

    def __init__(self, inner: DuplicateVerifier) -> None:
        self._inner = inner
        self.called = False
        self.confirmed: Optional[Tuple[str, ...]] = None

    def verify(self, title: str, raw_text: str, candidates: Sequence[SimilarIncidentMatch]) -> Sequence[str]:
        self.called = True
        returned = self._inner.verify(title, raw_text, candidates)
        self.confirmed = tuple(item for item in returned if isinstance(item, str))
        return returned


# -- Detector activo y predict_fn (FR-006, FR-007) ---------------------------------------


@dataclass(frozen=True)
class DetectorRuntime:
    """Qué detector usa `predict_fn` y con qué dependencias. Sin estado mutable."""

    mode: str  # "heuristic" | "langgraph"
    repository: IncidentRepositoryPort
    semantic_search: Optional[IncidentSemanticSearchPort] = None
    verifier: Optional[DuplicateVerifier] = None
    llm_timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS


_ACTIVE: Optional[DetectorRuntime] = None


def use_detector(runtime: Optional[DetectorRuntime]) -> None:
    """Fija el detector de las siguientes llamadas a `predict_fn` (`None` lo quita)."""
    global _ACTIVE
    if runtime is not None and runtime.mode not in ("heuristic", "langgraph"):
        raise ValueError(f"Modo de detector desconocido: {runtime.mode!r}.")
    if runtime is not None and runtime.mode == "langgraph" and runtime.semantic_search is None:
        raise ValueError("El detector LangGraph necesita una búsqueda semántica.")
    _ACTIVE = runtime


def _candidates_from(matches: Sequence[SimilarIncidentMatch], incident_id: str, key_ids: Sequence[str]) -> List[
    SimilarIncidentMatch
]:
    # Mismo filtro que `_retrieve_candidates`: sin la propia consulta ni la señal exacta.
    exact = set(key_ids) | {incident_id}
    return [match for match in matches if match.incident_id not in exact]


def _join(ids: Sequence[str]) -> str:
    return ", ".join(ids) if ids else "ninguno"


def _build_rationale(
    *,
    strategy: str,
    duplicate_group_key: Optional[str],
    key_ids: Sequence[str],
    union: Sequence[str],
    candidates: Sequence[SimilarIncidentMatch],
    confirmed: Sequence[str],
    search_error: Optional[str],
) -> str:
    parts: List[str] = []
    parts.append(f"Decisión: duplicado de {_join(union)}." if union else "Decisión: no es duplicado.")
    if duplicate_group_key is None:
        parts.append("Sin clave de grupo: no hay señal exacta.")
    elif key_ids:
        parts.append(f"Señal exacta por la clave '{duplicate_group_key}': {_join(key_ids)}.")
    else:
        parts.append(f"Ningún incidente abierto comparte la clave '{duplicate_group_key}'.")

    if strategy == STRATEGY_BASELINE:
        parts.append("Línea base heurística: no se consultó la búsqueda semántica ni el LLM.")
    elif strategy == STRATEGY_FALLBACK:
        cause = f"búsqueda semántica ({search_error})" if search_error else "verificador LLM"
        parts.append(f"La vía semántica no estuvo disponible ({cause}); se usó solo la señal por clave.")
    elif strategy == STRATEGY_SHORT_CIRCUIT:
        parts.append(
            f"Ningún incidente abierto superó la similitud {RETRIEVAL_MIN_SIMILARITY:.2f}; "
            "el grafo terminó sin consultar al verificador LLM."
        )
    else:
        described = []
        for match in candidates:
            snippet = match.snippet[:_SNIPPET_IN_RATIONALE].strip()
            text = f"{match.incident_id} «{match.title}» (similitud {match.similarity_score:.2f})"
            described.append(f"{text}: «{snippet}»" if snippet else text)
        parts.append(
            f"Candidatos semánticos (similitud ≥ {RETRIEVAL_MIN_SIMILARITY:.2f}): " + "; ".join(described) + "."
        )
        rejected = [match.incident_id for match in candidates if match.incident_id not in set(confirmed)]
        parts.append(
            f"El verificador LLM confirmó como misma falla: {_join(list(confirmed))}; "
            f"descartó por describir otra falla: {_join(rejected)}."
        )
    return " ".join(parts)


def _match_to_dict(match: SimilarIncidentMatch) -> Dict[str, Any]:
    return {
        "incident_id": match.incident_id,
        "title": match.title,
        "similarity_score": match.similarity_score,
        "snippet": match.snippet,
    }


def predict_fn(
    incident_id: str,
    title: str,
    raw_text: str,
    duplicate_group_key: Optional[str],
) -> Dict[str, Any]:
    """Ejecuta el detector activo sobre un caso; MLflow la llama con `**inputs` (FR-006).

    Cada llamada construye su detector y sus envoltorios: es segura con hilos. No guarda ni
    indexa la consulta (FR-007).
    """
    runtime = _ACTIVE
    if runtime is None:
        raise RuntimeError("No hay detector configurado: llama a use_detector() antes de evaluar.")

    search: Optional[_RecordingSemanticSearch] = None
    verifier: Optional[_RecordingVerifier] = None
    if runtime.mode == "heuristic":
        detector: Any = HeuristicDuplicateDetector(runtime.repository)
    else:
        search = _RecordingSemanticSearch(runtime.semantic_search)  # type: ignore[arg-type]
        verifier = _RecordingVerifier(runtime.verifier) if runtime.verifier is not None else None
        detector = LangGraphDuplicateDetector(
            runtime.repository, search, verifier, llm_timeout_seconds=runtime.llm_timeout_seconds
        )

    result = detector.detect_open_duplicates(incident_id, title, raw_text, duplicate_group_key)
    key_ids = list(result.duplicate_of)
    semantic_ids = [match.incident_id for match in result.possible_duplicates]
    union = sorted(set(key_ids) | set(semantic_ids))

    if runtime.mode == "heuristic":
        strategy = STRATEGY_BASELINE
    elif result.semantic_search == "unavailable":
        strategy = STRATEGY_FALLBACK
    elif verifier is not None and verifier.called:
        strategy = STRATEGY_AGENT
    else:
        strategy = STRATEGY_SHORT_CIRCUIT

    candidates = _candidates_from(search.matches, incident_id, key_ids) if search is not None else []
    if strategy == STRATEGY_FALLBACK:
        candidates = []
    rationale = _build_rationale(
        strategy=strategy,
        duplicate_group_key=duplicate_group_key,
        key_ids=key_ids,
        union=union,
        candidates=candidates,
        confirmed=semantic_ids,
        search_error=search.error if search is not None else None,
    )
    return {
        "is_duplicate": bool(union),
        "duplicate_of": union,
        "key_duplicate_of": key_ids,
        "possible_duplicates": semantic_ids,
        "semantic_search": result.semantic_search,
        "strategy": strategy,
        "candidates": [_match_to_dict(match) for match in candidates],
        "rationale": rationale,
    }


# -- Corridas (FR-008, FR-010) -----------------------------------------------------------


@dataclass
class EvalComponents:
    """Dependencias abiertas sobre `db-eval` para las dos corridas."""

    repository: IncidentRepositoryPort
    semantic_search: IncidentSemanticSearchPort
    verifier: Optional[DuplicateVerifier]
    chat_model: str
    embedding_model: str
    closeables: Tuple[Any, ...] = ()


def open_eval_components() -> EvalComponents:
    """Abre repositorio, tienda pgvector y verificador Gemini sobre `EVAL_DATABASE_URL`."""
    eval_dsn = resolve_eval_database_url()
    key = (os.environ.get(_GEMINI_API_KEY_ENV) or "").strip()
    if not key:
        raise EvalSeedError("eval_gemini_key_missing", "falta la variable.", _GEMINI_API_KEY_ENV)
    chat_model = (os.environ.get(_GEMINI_MODEL_ENV) or "").strip() or DEFAULT_CHAT_MODEL
    embedding_model = (os.environ.get(_GEMINI_EMBEDDING_MODEL_ENV) or "").strip() or DEFAULT_EMBEDDING_MODEL
    try:
        repository = create_repository(eval_dsn)
    except ValueError:
        raise EvalSeedError(
            "eval_database_url_malformed", "la URL de PostgreSQL está mal formada.", "EVAL_DATABASE_URL"
        ) from None
    store = PgVectorIncidentSemanticStore(eval_dsn, api_key=key, model=embedding_model)
    verifier = GeminiDuplicateVerifier(key, chat_model, DEFAULT_LLM_TIMEOUT_SECONDS)
    return EvalComponents(repository, store, verifier, chat_model, embedding_model, (store, repository))


def _metrics_of(result: Any) -> Dict[str, Any]:
    metrics = getattr(result, "metrics", None) or {}
    return {name: value for name, value in metrics.items() if isinstance(value, (int, float))}


def _run_one(
    *,
    run_name: str,
    runtime: DetectorRuntime,
    dataset: List[Dict[str, Any]],
    scorers: List[Any],
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    use_detector(runtime)
    try:
        with mlflow.start_run(run_name=run_name) as run:
            mlflow.log_params(dict(params))
            # Traza explícita: con el autolog de LangGraph, MLflow ve la traza del grafo, no envuelve
            # `predict_fn` y cuelga las evaluaciones de ella (mismo caso que spec 012).
            traced_predict = mlflow.trace(predict_fn, name="predict_fn")
            result = mlflow.genai.evaluate(data=dataset, predict_fn=traced_predict, scorers=scorers)
            run_id = getattr(getattr(run, "info", None), "run_id", None) or getattr(result, "run_id", None)
    finally:
        use_detector(None)
    return {"run_id": run_id, **_metrics_of(result)}


def run_evaluation(
    *,
    skip_judge: bool = False,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    prepare: Optional[Callable[[], Any]] = None,
    open_components: Optional[Callable[[], EvalComponents]] = None,
    judge_factory: Optional[Callable[[], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Ejecuta las dos corridas nombradas y devuelve `{run_name: {"run_id", **métricas}}`.

    `prepare`, `open_components` y `judge_factory` se resuelven al llamar (por defecto,
    `prepare_eval_environment`, `open_eval_components` y `build_dedup_rationale_judge`).
    """
    prepare = prepare or prepare_eval_environment
    open_components = open_components or open_eval_components
    judge_factory = judge_factory or build_dedup_rationale_judge
    dataset = load_dedup_dataset(dataset_path)
    os.environ.setdefault(MAX_WORKERS_ENV, "1")
    mlflow.set_tracking_uri((os.environ.get(TRACKING_URI_ENV) or "").strip() or DEFAULT_TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT_NAME)
    # `predict_fn` crea el detector dentro de `evaluate`, que revierte al salir un autolog activado
    # allí. Por eso se activa antes (no-op sin MLFLOW_TRACING_ENABLED).
    configure_mlflow_tracing()

    prepare()
    components = open_components()
    try:
        judge: Optional[Any] = None
        if skip_judge:
            judge_label = "skipped"
        else:
            try:
                judge = judge_factory()
                judge_label = resolve_judge_model()
            except Exception as exc:  # noqa: BLE001 — FR-010: el juez es opcional.
                print(f"aviso: juez desactivado ({type(exc).__name__})", file=sys.stderr)
                judge_label = "disabled"
        extra = [judge] if judge is not None else []

        common = {
            "dataset": Path(dataset_path).name,
            "num_cases": len(dataset),
            "embedding_model": components.embedding_model,
            "retrieval_min_similarity": RETRIEVAL_MIN_SIMILARITY,
            "judge_model": judge_label,
        }
        results: Dict[str, Dict[str, Any]] = {}
        results[BASELINE_RUN_NAME] = _run_one(
            run_name=BASELINE_RUN_NAME,
            runtime=DetectorRuntime("heuristic", components.repository),
            dataset=dataset,
            scorers=[duplicate_decision_exact, *extra],
            params={**common, "detector": "HeuristicDuplicateDetector", "chat_model": "none"},
        )
        results[AGENT_RUN_NAME] = _run_one(
            run_name=AGENT_RUN_NAME,
            runtime=DetectorRuntime(
                "langgraph", components.repository, components.semantic_search, components.verifier
            ),
            dataset=dataset,
            scorers=[duplicate_decision_exact, short_circuit_strategy, *extra],
            params={**common, "detector": "LangGraphDuplicateDetector", "chat_model": components.chat_model},
        )
        return results
    finally:
        for resource in components.closeables:
            _close_quietly(resource)


# -- Resumen y comando (FR-009) ----------------------------------------------------------


def format_summary(results: Mapping[str, Mapping[str, Any]]) -> str:
    """Tabla de texto: una fila por métrica, una columna por corrida (`—` si falta)."""
    runs = list(results)
    metrics = sorted({name for values in results.values() for name in values if name != "run_id"})
    header = ["métrica", *runs]
    rows = [header]
    for name in metrics:
        row = [name]
        for run in runs:
            value = results[run].get(name)
            row.append(f"{value:.3f}" if isinstance(value, (int, float)) else "—")
        rows.append(row)
    widths = [max(len(row[index]) for row in rows) for index in range(len(header))]
    lines = ["  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * width for width in widths))
    lines.append("")
    for run in runs:
        lines.append(f"{run}: run_id={results[run].get('run_id') or '—'}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Ejecuta las corridas e imprime el resumen; `0` éxito, `1` cualquier fallo."""
    parser = argparse.ArgumentParser(
        prog="python -m evals.run_dedup_eval",
        description="Compara el detector heurístico y el detector LangGraph con MLflow 3.",
    )
    parser.add_argument(
        "--skip-judge", action="store_true", help="solo scorers deterministas (sin juez LLM)."
    )
    args = parser.parse_args(argv)
    try:
        results = run_evaluation(skip_judge=args.skip_judge)
    except EvalSeedError as error:
        print(f"error {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 — solo el tipo: el mensaje podría tener secretos.
        print(f"error [eval_run_failed]: fallo inesperado ({type(error).__name__})", file=sys.stderr)
        return 1
    print(f"Experimento '{EXPERIMENT_NAME}': resumen comparativo")
    print(format_summary(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
