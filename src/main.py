"""Raíz de composición de IncidentOps (Constitución Art. 2.1, 2.8 y III.5).

Único módulo que conoce implementaciones concretas (relojes, repositorios y búsqueda
semántica), el único que lee `DATABASE_URL`, `GEMINI_API_KEY` y `GEMINI_EMBEDDING_MODEL`
y el único que las inyecta en el caso de uso compartido. Los
adaptadores primarios reciben `IncidentService` ya construido.

    uv run uvicorn src.main:app --host 127.0.0.1 --port 8080
    uv run python -X utf8 -m src.adapters.inbound.cli triage --raw-text "..."
    uv run python -X utf8 -m src.adapters.inbound.cli summary --format json
    uv run python -X utf8 -m src.adapters.inbound.cli health --format json
    uv run python -X utf8 -m src.adapters.inbound.mcp_server        # MCP sobre stdio

`app` se construye bajo demanda (`__getattr__` de módulo, PEP 562): importar este módulo
desde el CLI no crea el servicio HTTP ni importa FastAPI. `uvicorn src.main:app` resuelve
`app` con `getattr` y sigue funcionando.

Arranque por canal (ADR-004, spec 004 FR-019): la API arranca degradada aunque el almacén
no responda (`require_health=False`) y lo informa `GET /health`; el servidor MCP arranca
igual y lo informa la herramienta `check_health`; la CLI conserva el fallo
temprano (`StoreUnavailableError`) salvo en `health`, que lo convierte en `unavailable`.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Optional

from src.adapters.inbound.cli import create_cli
from src.adapters.outbound.clock import FixedClock, SystemClock
from src.adapters.outbound.demo_incidents import seed_demo_incidents
from src.adapters.outbound.factory import (
    DEFAULT_DATABASE_URL,
    create_repository,
    is_in_memory_url,
)
from src.adapters.outbound.id_generator import RandomHexIdGenerator
from src.adapters.outbound.semantic_duplicate_detector import SemanticDuplicateDetector
from src.application.ports import (
    DuplicateDetectorPort,
    IncidentIdGeneratorPort,
    IncidentRepositoryPort,
    IncidentSemanticSearchPort,
    StoreUnavailableError,
)
from src.application.services import IncidentService


def build_repository(
    database_url: Optional[str] = None,
    *,
    require_health: bool = True,
) -> IncidentRepositoryPort:
    """Selecciona el repositorio por `DATABASE_URL` (por defecto, demo en memoria).

    Con `require_health=False` (canal HTTP, FR-019) no exige que el almacén responda: el
    adaptador PostgreSQL es perezoso y la sonda `GET /health` informa la disponibilidad.

    Raises:
        ValueError: si la URL no es soportada o está mal formada (solo nombra el esquema).
        StoreUnavailableError: si `require_health` y el almacén no responde.
    """
    url = database_url or _database_url()
    repository = create_repository(url)
    if require_health and not repository.check_health():
        raise StoreUnavailableError()
    if is_in_memory_url(url):
        # Demo de H002 (spec 002, D1): sin persistencia de incidentes hasta H003.
        seed_demo_incidents(repository)
    return repository


def _database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def build_semantic_search(database_url: Optional[str] = None) -> Optional[IncidentSemanticSearchPort]:
    """Índice semántico pgvector, o `None` si no se puede activar (spec 006 FR-011).

    Solo se activa con `DATABASE_URL` `postgresql://…` y `GEMINI_API_KEY` no vacía. El
    adaptador es perezoso y se importa aquí para que SQLite no cargue `pgvector` ni
    LangChain (RNF-005). Nunca se registran la URL ni la clave.
    """
    url = database_url or _database_url()
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not url.startswith("postgresql://") or not api_key:
        return None
    from src.adapters.outbound.pgvector_semantic_store import (
        DEFAULT_EMBEDDING_MODEL,
        PgVectorIncidentSemanticStore,
    )

    model = (os.environ.get("GEMINI_EMBEDDING_MODEL") or "").strip() or DEFAULT_EMBEDDING_MODEL
    return PgVectorIncidentSemanticStore(url, api_key=api_key, model=model)


def build_service(
    now: Optional[datetime] = None,
    repository: Optional[IncidentRepositoryPort] = None,
    id_generator: Optional[IncidentIdGeneratorPort] = None,
    *,
    require_health: bool = True,
    duplicate_detector: Optional[DuplicateDetectorPort] = None,
) -> IncidentService:
    """Construye el caso de uso.

    `now` fija el reloj, `repository` sustituye a `DATABASE_URL` e `id_generator` al
    generador aleatorio de identificadores (spec 003 research §R7). `require_health` se
    propaga a `build_repository` (spec 004 research §R3).

    Detector de duplicados (spec 006): si no se inyecta y el repositorio sale de
    `DATABASE_URL`, se compone `SemanticDuplicateDetector` con el índice semántico cuando
    está configurado (`semantic_search` = `disabled` si no). Con un `repository` inyectado
    y sin detector, solo se usa la señal exacta de spec 003.
    """
    clock = FixedClock(now) if now is not None else SystemClock()
    if repository is None:
        repository = build_repository(require_health=require_health)
        if duplicate_detector is None:
            duplicate_detector = SemanticDuplicateDetector(repository, build_semantic_search())
    return IncidentService(
        clock,
        repository,
        id_generator if id_generator is not None else RandomHexIdGenerator(),
        duplicate_detector,
    )


cli = create_cli(build_service)


def mcp_server() -> Any:
    """Construye el servidor MCP (tercer canal) sobre el caso de uso compartido.

    Arranque degradado, como HTTP (FR-019): el proceso vive toda la sesión del cliente y
    `check_health` informa si el almacén no responde. La importación es diferida para que
    las invocaciones del CLI no carguen el SDK `mcp`.
    """
    from src.adapters.inbound.mcp_server import create_mcp_server

    return create_mcp_server(lambda: build_service(require_health=False))


def __getattr__(name: str) -> Any:
    if name == "app":
        from src.adapters.inbound.api.app import create_app

        # Arranque degradado (FR-019): la API arranca aunque la base no responda.
        application = create_app(build_service(require_health=False))
        globals()["app"] = application  # Se construye una sola vez.
        return application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    import uvicorn

    # Solo loopback por defecto: el servicio no tiene autenticación (spec 001 §6.4).
    uvicorn.run(__getattr__("app"), host="127.0.0.1", port=8080)
