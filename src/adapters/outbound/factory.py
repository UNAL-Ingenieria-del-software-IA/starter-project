"""Selección de adaptadores de salida y composición del servicio (Art. III.5, ADR-004, ADR-006, spec 007).

`create_repository` recibe la URL como argumento. `create_incident_service` (spec 007
FR-014) lee `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_EMBEDDING_MODEL` y
`GEMINI_MODEL` y arma `IncidentService`; `src/main.py` delega en ella.

Desviación abierta D-G5 (spec 007): el Art. 2.8 y el III.5 reservan la lectura del entorno
y el ensamblado a la raíz de composición (`src/main.py`). Esta fábrica los hace por decisión
del usuario del 2026-11-29, hasta que un ADR amplíe la raíz de composición o la función
se mueva a `src/main.py` (ver AGENTS.md).

Los mensajes de error nombran el esquema, nunca la URL completa, porque la de PostgreSQL
lleva credenciales (spec 004 RNF-003). Nunca se registran la URL ni la clave. LangGraph,
LangChain y pgvector se importan solo en la rama que los usa (spec 007 RNF-005 y RNF-012):
un proceso SQLite o sin clave no los carga.

Con agentes compuestos y `MLFLOW_TRACING_ENABLED=true`, activa las trazas de MLflow
(`observability.py`, desviación D-G13).
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Optional

from src.adapters.outbound.clock import FixedClock, SystemClock
from src.adapters.outbound.demo_incidents import seed_demo_incidents
from src.adapters.outbound.heuristic_duplicate_detector import HeuristicDuplicateDetector
from src.adapters.outbound.id_generator import RandomHexIdGenerator
from src.adapters.outbound.observability import configure_mlflow_tracing
from src.adapters.outbound.sqlite_repository import SQLiteIncidentRepository
from src.application.ports import (
    DuplicateDetectorPort,
    IncidentIdGeneratorPort,
    IncidentRepositoryPort,
    IncidentSemanticSearchPort,
    StoreUnavailableError,
    TriageClassifierPort,
)
from src.application.services import IncidentService
from src.domain.triage_rules import RuleBasedTriageClassifier

DEFAULT_DATABASE_URL = "sqlite:///:memory:"
_SQLITE_PREFIX = "sqlite:///"
_MEMORY = ":memory:"
_POSTGRESQL_SCHEME = "postgresql"
# 127.0.0.1 y no localhost: en Windows cada conexión nueva a localhost prueba antes ::1 y tarda 2 s,
# que durante una evaluación (exportación síncrona) se descuentan del plazo del modelo.
DEFAULT_TRACKING_URI = "http://127.0.0.1:5000"
DEFAULT_TRACING_EXPERIMENT = "incidentops-agents"
_SUPPORTED = "use sqlite:///:memory:, sqlite:///<ruta> o postgresql://…"


def is_in_memory_url(database_url: str) -> bool:
    """`True` para el almacén de demostración en memoria (se siembra al arrancar)."""
    return database_url == _SQLITE_PREFIX + _MEMORY


def create_repository(database_url: str) -> IncidentRepositoryPort:
    """Construye el repositorio que corresponde a la URL.

    | URL | Resultado |
    |---|---|
    | `sqlite:///:memory:` | SQLite en memoria |
    | `sqlite:///<ruta>` | SQLite en archivo (esquema `IF NOT EXISTS`, sin siembra) |
    | `postgresql://…` | PostgreSQL perezoso, sembrado con la demo si la base está vacía |
    | otro esquema (también `postgres://`) | `ValueError` |

    Raises:
        ValueError: si el esquema no está admitido o la URL no indica la base o está mal
            formada. El mensaje nombra solo el esquema.
    """
    scheme, separator, _ = database_url.partition("://")
    if separator and scheme == _POSTGRESQL_SCHEME:
        return _create_postgres_repository(database_url)
    if not separator or scheme != "sqlite" or not database_url.startswith(_SQLITE_PREFIX):
        shown = scheme if separator and scheme else "desconocido"
        raise ValueError(f"DATABASE_URL no soportada (esquema '{shown}'): {_SUPPORTED}.")
    database = database_url[len(_SQLITE_PREFIX):]
    if not database:
        raise ValueError(f"DATABASE_URL no indica la base de datos: {_SUPPORTED}.")
    return SQLiteIncidentRepository(database)


def _create_postgres_repository(database_url: str) -> IncidentRepositoryPort:
    """Rama `postgresql://` (research §R7).

    `psycopg` y el adaptador se importan solo aquí: una invocación sobre SQLite no paga la
    importación del driver. La URL se valida sin red; si libpq no la entiende, el error no
    encadena la causa porque su mensaje podría citar la URL.
    """
    from psycopg.conninfo import conninfo_to_dict

    from src.adapters.outbound.demo_incidents import classified_demo_incidents
    from src.adapters.outbound.postgres_repository import PostgresIncidentRepository

    try:
        conninfo_to_dict(database_url)
    except Exception:  # noqa: BLE001 — cualquier rechazo de libpq es una URL mal formada.
        raise ValueError(f"DATABASE_URL de PostgreSQL mal formada (esquema '{_POSTGRESQL_SCHEME}').") from None
    return PostgresIncidentRepository(database_url, seed_if_empty=classified_demo_incidents())


# -- Composición por entorno (spec 007 FR-014, desviación D-G5) -------------------------


def database_url_from_environment() -> str:
    """`DATABASE_URL`, o la demo en memoria si está sin definir o vacía."""
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def _gemini_api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def _is_postgresql(database_url: str) -> bool:
    return database_url.startswith(_POSTGRESQL_SCHEME + "://")


def create_configured_repository(
    database_url: Optional[str] = None,
    *,
    require_health: bool = True,
) -> IncidentRepositoryPort:
    """Repositorio de `DATABASE_URL` con sonda opcional y la demo sembrada en memoria.

    Raises:
        ValueError: si la URL no es soportada o está mal formada (solo nombra el esquema).
        StoreUnavailableError: si `require_health` y el almacén no responde.
    """
    url = database_url or database_url_from_environment()
    repository = create_repository(url)
    if require_health and not repository.check_health():
        raise StoreUnavailableError()
    if is_in_memory_url(url):
        # Demo de H002 (spec 002, D1).
        seed_demo_incidents(repository)
    return repository


def create_semantic_store(database_url: Optional[str] = None) -> Optional[IncidentSemanticSearchPort]:
    """Índice pgvector, o `None` sin `postgresql://…` o sin `GEMINI_API_KEY` (spec 006 FR-011).

    El adaptador es perezoso: no abre red ni crea el proveedor de embeddings.
    """
    url = database_url or database_url_from_environment()
    api_key = _gemini_api_key()
    if not _is_postgresql(url) or not api_key:
        return None
    from src.adapters.outbound.pgvector_semantic_store import (
        DEFAULT_EMBEDDING_MODEL,
        PgVectorIncidentSemanticStore,
    )

    model = (os.environ.get("GEMINI_EMBEDDING_MODEL") or "").strip() or DEFAULT_EMBEDDING_MODEL
    return PgVectorIncidentSemanticStore(url, api_key=api_key, model=model)


def create_duplicate_detector(
    repository: IncidentRepositoryPort,
    semantic_store: Optional[IncidentSemanticSearchPort],
) -> DuplicateDetectorPort:
    """`LangGraphDuplicateDetector` con índice semántico y clave; si no, `HeuristicDuplicateDetector`."""
    api_key = _gemini_api_key()
    if semantic_store is None or not api_key:
        return HeuristicDuplicateDetector(repository)
    from src.adapters.outbound.langgraph_duplicate_detector import (
        DEFAULT_CHAT_MODEL,
        LangGraphDuplicateDetector,
    )

    model = (os.environ.get("GEMINI_MODEL") or "").strip() or DEFAULT_CHAT_MODEL
    return LangGraphDuplicateDetector(repository, semantic_store, api_key=api_key, model=model)


def create_triage_classifier(
    semantic_store: Optional[IncidentSemanticSearchPort],
) -> TriageClassifierPort:
    """Clasificador de triaje según el entorno (spec 007 FR-026).

    `LangGraphTriageAgent` (contexto pgvector, respaldo de reglas) solo con índice semántico
    y `GEMINI_API_KEY` no vacía; en otro caso `RuleBasedTriageClassifier`. El agente se
    importa solo en esa rama y no abre red al construirse. `GEMINI_MODEL` fija el modelo.
    """
    api_key = _gemini_api_key()
    if semantic_store is None or not api_key:
        return RuleBasedTriageClassifier()
    from src.adapters.outbound.langgraph_triage_agent import DEFAULT_CHAT_MODEL, LangGraphTriageAgent

    model = (os.environ.get("GEMINI_MODEL") or "").strip() or DEFAULT_CHAT_MODEL
    return LangGraphTriageAgent(semantic_store, RuleBasedTriageClassifier(), api_key=api_key, model=model)


def create_incident_service(
    now: Optional[datetime] = None,
    id_generator: Optional[IncidentIdGeneratorPort] = None,
    *,
    require_health: bool = True,
) -> IncidentService:
    """Arma `IncidentService` según el entorno (spec 007 FR-014).

    | Entorno | Repositorio | `semantic_store` | Detector | Clasificador |
    |---|---|---|---|---|
    | `postgresql://…` + `GEMINI_API_KEY` | PostgreSQL | pgvector | `LangGraphDuplicateDetector` | `LangGraphTriageAgent` |
    | `postgresql://…` sin clave | PostgreSQL | — | `HeuristicDuplicateDetector` | `RuleBasedTriageClassifier` |
    | SQLite (por defecto o archivo) | SQLite | — | `HeuristicDuplicateDetector` | `RuleBasedTriageClassifier` |

    Raises:
        ValueError: si `DATABASE_URL` no es soportada (solo nombra el esquema).
        StoreUnavailableError: si `require_health` y el almacén no responde.
    """
    url = database_url_from_environment()
    repository = create_configured_repository(url, require_health=require_health)
    semantic_store = create_semantic_store(url)
    if semantic_store is not None:
        # Sin agentes no hay grafos que trazar, y un proceso SQLite no carga LangChain (RNF-005).
        # La URI va explícita: sin ella, MLflow crearía un almacén local en el directorio actual.
        configure_mlflow_tracing(
            tracking_uri=(os.environ.get("MLFLOW_TRACKING_URI") or "").strip() or DEFAULT_TRACKING_URI,
            experiment_name=(os.environ.get("MLFLOW_EXPERIMENT_NAME") or "").strip() or DEFAULT_TRACING_EXPERIMENT,
        )
    return IncidentService(
        FixedClock(now) if now is not None else SystemClock(),
        repository,
        id_generator if id_generator is not None else RandomHexIdGenerator(),
        create_duplicate_detector(repository, semantic_store),
        semantic_store=semantic_store,
        triage_classifier=create_triage_classifier(semantic_store),
    )
