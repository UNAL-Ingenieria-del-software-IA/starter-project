"""Raíz de composición de IncidentOps (Constitución Art. 2.1, 2.8 y III.5).

Conoce las implementaciones concretas y las inyecta en el caso de uso compartido; los
adaptadores primarios reciben `IncidentService` ya construido. Desde spec 007 (FR-014) la
lectura de `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_EMBEDDING_MODEL` y `GEMINI_MODEL`
y el ensamblado por entorno viven en `factory.create_incident_service()`, en la que este
módulo delega (desviación D-G5 del Art. 2.8 y III.5, ver AGENTS.md).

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

Autenticación opcional del canal web (spec 013 FR-009): solo `build_app` lee
`INCIDENTOPS_API_KEY`, la recorta y la pasa a `create_app`. El CLI y el servidor MCP no la
leen (FR-012). El valor nunca se registra ni se imprime.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Optional

from src.adapters.inbound.cli import create_cli
from src.adapters.outbound.clock import FixedClock, SystemClock
from src.adapters.outbound.factory import (
    create_configured_repository,
    create_incident_service,
    create_semantic_store,
)
from src.adapters.outbound.id_generator import RandomHexIdGenerator
from src.application.ports import (
    DuplicateDetectorPort,
    IncidentIdGeneratorPort,
    IncidentRepositoryPort,
    IncidentSemanticSearchPort,
)
from src.application.services import IncidentService

API_KEY_ENV = "INCIDENTOPS_API_KEY"


def build_repository(
    database_url: Optional[str] = None,
    *,
    require_health: bool = True,
) -> IncidentRepositoryPort:
    """Selecciona el repositorio por `DATABASE_URL` (por defecto, demo en memoria).

    Con `require_health=False` (canales HTTP y MCP, FR-019) no exige que el almacén
    responda: el adaptador PostgreSQL es perezoso y la sonda informa la disponibilidad.

    Raises:
        ValueError: si la URL no es soportada o está mal formada (solo nombra el esquema).
        StoreUnavailableError: si `require_health` y el almacén no responde.
    """
    return create_configured_repository(database_url, require_health=require_health)


def build_semantic_search(database_url: Optional[str] = None) -> Optional[IncidentSemanticSearchPort]:
    """Índice semántico pgvector, o `None` si no se puede activar (spec 006 FR-011).

    Solo se activa con `DATABASE_URL` `postgresql://…` y `GEMINI_API_KEY` no vacía. El
    adaptador es perezoso y se importa solo en esa rama (RNF-005).
    """
    return create_semantic_store(database_url)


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
    propaga al repositorio (spec 004 research §R3).

    Sin `repository` ni `duplicate_detector`, delega en `create_incident_service()`
    (spec 007 FR-014): LangGraph + pgvector con PostgreSQL y `GEMINI_API_KEY`, y
    `HeuristicDuplicateDetector` en otro caso. Con `repository` o `duplicate_detector`
    inyectados (pruebas), se usan tal cual, sin índice semántico en el servicio.
    """
    if repository is None and duplicate_detector is None:
        return create_incident_service(now, id_generator, require_health=require_health)
    clock = FixedClock(now) if now is not None else SystemClock()
    if repository is None:
        repository = build_repository(require_health=require_health)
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


def build_app() -> Any:
    """Construye la aplicación HTTP con la clave opcional de `INCIDENTOPS_API_KEY`.

    Arranque degradado (FR-019): la API arranca aunque la base no responda. La importación
    de FastAPI es diferida para que el CLI no la cargue.

    Raises:
        ValueError: si la clave tiene de 1 a 15 caracteres tras recortar; el mensaje nombra
            la variable y el mínimo, nunca el valor, y uvicorn no arranca (FR-009).
    """
    from src.adapters.inbound.api.app import create_app

    api_key = (os.environ.get(API_KEY_ENV) or "").strip() or None
    return create_app(build_service(require_health=False), api_key=api_key)


def __getattr__(name: str) -> Any:
    if name == "app":
        application = build_app()
        globals()["app"] = application  # Se construye una sola vez.
        return application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    import uvicorn

    # Solo loopback por defecto: la autenticación es opcional (spec 001 §6.4, spec 013 FR-009).
    uvicorn.run(__getattr__("app"), host="127.0.0.1", port=8080)
