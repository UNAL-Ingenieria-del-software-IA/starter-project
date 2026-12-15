"""Adaptador HTTP del triaje (spec 001 §6), del resumen de activos (spec 002), de la
creación y auditoría de SLA de incidentes (spec 003) y de la sonda de disponibilidad
(spec 004) sobre FastAPI.

Solo traduce: petición → llamada a `IncidentService` y resultado → `to_contract`,
`summary_to_contract`, `creation_to_contract`, `sla_audit_to_contract` o
`health_to_contract`. No contiene reglas de triaje, SLA ni duplicados (Constitución
Art. 2.4).

`POST /api/v1/incidents/triage` es un alias exacto de `POST /v1/triage` (spec 007 FR-027,
desviación D-G8): mismo handler, contrato, códigos y sobre de error.

Sondas (spec 004): `GET /v1/health` es liveness y no toca el almacén; `GET /health`
consulta el almacén en cada petición y responde `200`/`503` con su propio cuerpo, fuera
del sobre común. Sus registros solo anotan los cambios de estado (RNF-006).

Reparto de errores (spec 001 D11, spec 002 FR-012, spec 003 FR-016–FR-018):
- `400`: la petición no es interpretable (JSON roto, tipo incorrecto, campo o parámetro
  desconocido o reservado).
- `404`: el incidente auditado no existe (`incident_not_found`).
- `405`: método no permitido, con la envoltura de error común.
- `409`: el identificador enviado ya existe (`incident_id_conflict`).
- `422`: la petición es interpretable pero su contenido es inaceptable (lo decide el caso
  de uso con `ValidationError`, o una fecha no parseable), o supera un tope del canal.

Controles de frontera (spec 013, ADR-009, `contracts/http-security.md`), en este orden:

1. `GET /health` y `GET /v1/health` pasan sin más controles (spec 004).
2. Con `api_key`, toda otra petición exige `X-API-Key` igual byte a byte
   (`hmac.compare_digest`); si no, `401 unauthorized` sin leer el cuerpo.
3. Un cuerpo de más de 262 144 bytes → `422 payload_too_large`; la lectura se corta en el
   byte 262 145.
4. Los esquemas declaran los topes de campo (`input_limits`) → `422 invalid_payload`.

Los dos primeros controles viven en un middleware ASGI propio, porque una dependencia de
FastAPI corre después de leer el cuerpo. Una excepción dentro de él responde el mismo `500`
genérico. La clave nunca aparece en respuestas ni registros.
"""

from __future__ import annotations

import hmac
import logging
import threading
import time
from typing import Annotated, Any, Awaitable, Callable, List, Mapping, MutableMapping, Optional, Sequence, Tuple

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.adapters.inbound.api.schemas import (
    ActiveIncidentsSummaryResponse,
    CreateIncidentRequest,
    ErrorEnvelope,
    HealthResponse,
    IncidentCreatedResponse,
    LivenessResponse,
    SLAEvaluationResponse,
    SLAQueryParams,
    SummaryQueryParams,
    TriageRequest,
    TriageResponse,
)
from src.adapters.inbound.input_limits import MAX_BODY_BYTES, MAX_INCIDENT_ID_CHARS, too_long_message
from src.application.ports import IncidentIdConflictError
from src.application.services import (
    CreateIncidentInput,
    IncidentNotFoundError,
    IncidentService,
    ReportInput,
    creation_to_contract,
    health_to_contract,
    parse_instant,
    parse_reference_time,
    sla_audit_to_contract,
    summary_to_contract,
    to_contract,
)
from src.application.services import ValidationError as TriageValidationError

logger = logging.getLogger(__name__)

INCIDENTS_PATH = "/api/v1/incidents"
API_KEY_HEADER = "X-API-Key"
API_KEY_ENV = "INCIDENTOPS_API_KEY"
MIN_API_KEY_LENGTH = 16
# Sondas exentas de la clave (spec 004; Compose y orquestadores las consultan sin ella).
_PROBES = frozenset({("GET", "/health"), ("GET", "/v1/health")})
_UNAUTHORIZED_MESSAGE = "Falta la clave de API o no es válida."
_INTERNAL_MESSAGE = "Error interno al procesar la petición."

# Campos reservados por ruta: el triaje los asigna y el cliente no puede enviarlos.
_RESERVED_FIELDS = frozenset({"incident_id"})
_CREATE_RESERVED_FIELDS = frozenset({"severity", "component", "recommended_team", "action", "duplicate_group_key"})
_LOCATION_PREFIXES = frozenset({"body", "query", "path"})


def _error_response(
    status: int,
    code: str,
    message: str,
    field: Optional[str] = None,
    headers: Optional[Mapping[str, str]] = None,
) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    if field is not None:
        body["error"]["field"] = field
    return JSONResponse(status_code=status, content=body, headers=dict(headers) if headers else None)


def _format_loc(loc: Sequence[Any]) -> Optional[str]:
    """Convierte `("body", "reports", 0, "raw_text")` en `"reports[0].raw_text"`."""
    parts = [p for p in loc if p not in _LOCATION_PREFIXES]
    if not parts:
        return None
    text = ""
    for part in parts:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text


def _classify_request_error(
    errors: Sequence[dict], reserved: frozenset = _RESERVED_FIELDS
) -> Tuple[int, str, str, Optional[str]]:
    """Elige estado, `code`, mensaje y campo a partir del primer error relevante de pydantic."""
    for err in errors:
        if err.get("type") == "json_invalid":
            return 400, "invalid_json", "El cuerpo no es JSON válido.", None
    for err in errors:
        loc = err.get("loc", ())
        if err.get("type") == "extra_forbidden" and loc and loc[-1] in reserved:
            return 400, "reserved_field", f"El campo '{loc[-1]}' está reservado y no forma parte del contrato.", _format_loc(loc)
    for err in errors:
        loc = err.get("loc", ())
        if loc and loc[-1] == "created_at" and str(err.get("type", "")).startswith("datetime"):
            return 422, "invalid_timestamp", "`created_at` no es una fecha ISO-8601 válida.", _format_loc(loc)
    for err in errors:
        # Topes del canal (spec 013 FR-014): mismo código y mensaje que spec 003.
        limit = (err.get("ctx") or {}).get("max_length")
        if err.get("type") == "string_too_long" and isinstance(limit, int):
            return 422, "invalid_payload", too_long_message(limit), _format_loc(err.get("loc", ()))
        if err.get("type") == "too_long" and isinstance(limit, int):
            return 422, "invalid_payload", f"El campo supera los {limit} elementos.", _format_loc(err.get("loc", ()))
    first = errors[0] if errors else {}
    loc = first.get("loc", ())
    if loc and loc[0] == "query":
        return 400, "invalid_payload", "Los parámetros de consulta no cumplen el contrato de la petición.", _format_loc(loc)
    return 400, "invalid_payload", "El cuerpo no cumple el contrato de la petición.", _format_loc(loc)


class _UnauthorizedError(Exception):
    """Clave ausente o inválida detectada por la dependencia (segunda barrera)."""


def normalize_api_key(api_key: Optional[str]) -> Optional[str]:
    """Recorta la clave; vacía o en blanco ⇒ `None` (autenticación desactivada, FR-010).

    Raises:
        ValueError: con 1 a 15 caracteres tras recortar. El mensaje nombra la variable y el
            mínimo, nunca el valor (FR-009, SC-009).
    """
    key = (api_key or "").strip()
    if not key:
        return None
    if len(key) < MIN_API_KEY_LENGTH:
        raise ValueError(f"{API_KEY_ENV} debe tener al menos {MIN_API_KEY_LENGTH} caracteres.")
    return key


def _key_matches(sent: Optional[bytes], expected: bytes) -> bool:
    # Comparación en tiempo constante sobre bytes; la cabecera no se recorta (spec §2.7).
    return sent is not None and hmac.compare_digest(sent, expected)


def _error_body(code: str, message: str) -> bytes:
    return JSONResponse(content={"error": {"code": code, "message": message}}).body


Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class _BoundaryMiddleware:
    """Middleware ASGI: autenticación opcional y tope de bytes antes de tocar la aplicación.

    Lee el cuerpo completo (hasta el tope más un byte) **antes** de llamar a FastAPI y se lo
    devuelve tal cual: así el `422` ocurre antes de analizar el JSON y sin leer el resto.
    """

    def __init__(self, app: Any, *, api_key: Optional[str], max_body_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self._expected = api_key.encode("utf-8") if api_key is not None else None
        self._max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method, path = scope["method"], scope["path"]
        if (method, path) in _PROBES:
            await self.app(scope, receive, send)
            return
        try:
            if self._expected is not None and not _key_matches(self._sent_key(scope), self._expected):
                logger.warning("Acceso rechazado: %s %s codigo=401", method, path)
                await self._respond(send, 401, _error_body("unauthorized", _UNAUTHORIZED_MESSAGE))
                return
            body = await self._read_body(scope, receive)
        except Exception as exc:  # noqa: BLE001 — los errores de un middleware no pasan por exception_handler.
            logger.error("Fallo interno en %s %s: %s", method, path, type(exc).__name__)
            await self._respond(send, 500, _error_body("internal_error", _INTERNAL_MESSAGE))
            return
        if body is None:
            logger.warning("Carga rechazada: %s %s codigo=422", method, path)
            message = f"El cuerpo supera los {self._max_body_bytes} bytes."
            await self._respond(send, 422, _error_body("payload_too_large", message))
            return
        await self.app(scope, _replay(body, receive), send)

    @staticmethod
    def _sent_key(scope: Scope) -> Optional[bytes]:
        values = [value for name, value in scope.get("headers", ()) if name.lower() == b"x-api-key"]
        # Una cabecera repetida es ambigua: no se elige ninguna.
        return values[0] if len(values) == 1 else None

    async def _read_body(self, scope: Scope, receive: Receive) -> Optional[bytes]:
        """Cuerpo completo, o `None` si supera el tope (sin leer más de tope + 1 bytes)."""
        for name, value in scope.get("headers", ()):
            if name.lower() == b"content-length" and value.isdigit() and int(value) > self._max_body_bytes:
                return None
        chunks: List[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break  # desconexión: FastAPI la verá en su propio receive
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self._max_body_bytes:
                return None
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        return b"".join(chunks)

    @staticmethod
    async def _respond(send: Send, status: int, body: bytes) -> None:
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode("ascii"))]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


def _replay(body: bytes, receive: Receive) -> Receive:
    """`receive` que entrega primero el cuerpo ya leído y después delega en el original."""
    delivered = False

    async def replay() -> Message:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


class _HealthLog:
    """Registro de la sonda por instancia de `create_app` (spec 004 RNF-006, data-model §3).

    Parte de «desconocido». Registra `INFO` en cada transición a `connected` y `WARNING` en
    cada consulta `unavailable`; una consulta `connected` repetida no se registra. Cada
    línea lleva solo el resultado, la duración y el código: nunca la URL ni la causa.
    """

    def __init__(self) -> None:
        self._last: Optional[bool] = None
        self._lock = threading.Lock()

    def record(self, available: bool, duration_ms: float, status_code: int) -> None:
        with self._lock:
            previous, self._last = self._last, available
        if available and previous is True:
            return
        level = logging.INFO if available else logging.WARNING
        database = "connected" if available else "unavailable"
        logger.log(level, "Sonda de salud: database=%s duracion_ms=%.1f codigo=%d", database, duration_ms, status_code)


def create_app(service: IncidentService, *, api_key: Optional[str] = None) -> FastAPI:
    """Construye la aplicación HTTP con el caso de uso inyectado por la raíz de composición.

    `api_key` la lee la raíz de composición (`INCIDENTOPS_API_KEY`); el adaptador no lee el
    entorno. Vacía o `None` ⇒ sin autenticación (FR-010).

    Raises:
        ValueError: si `api_key` tiene de 1 a 15 caracteres tras recortar (FR-009).
    """
    key = normalize_api_key(api_key)
    app = FastAPI(
        title="IncidentOps — Triaje y resumen de activos",
        version="0.2.0",
        description=(
            "Clasificación determinista de reportes de incidentes (spec 001) y resumen de "
            "incidentes activos (spec 002)."
        ),
        debug=False,
    )
    app.add_middleware(_BoundaryMiddleware, api_key=key)
    business: List[Any] = []
    if key is not None:
        expected = key.encode("utf-8")
        header = APIKeyHeader(name=API_KEY_HEADER, scheme_name="ApiKeyHeader", auto_error=False)

        # Valor por defecto y no `Annotated`: con `from __future__ import annotations`, FastAPI
        # no resuelve una anotación que nombra una variable local (`header`).
        def _verify_optional_api_key(sent: Optional[str] = Depends(header)) -> None:
            """Segunda barrera tras el middleware; documenta el esquema en OpenAPI."""
            # Starlette decodifica las cabeceras como latin-1: se recuperan los bytes enviados.
            if not _key_matches(sent.encode("latin-1") if sent is not None else None, expected):
                raise _UnauthorizedError()

        business = [Depends(_verify_optional_api_key)]

    @app.exception_handler(_UnauthorizedError)
    async def _on_unauthorized(request: Request, _: _UnauthorizedError) -> JSONResponse:
        logger.warning("Acceso rechazado: %s %s codigo=401", request.method, request.url.path)
        return _error_response(401, "unauthorized", _UNAUTHORIZED_MESSAGE)

    @app.exception_handler(RequestValidationError)
    async def _on_request_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Los campos reservados de la creación solo se aplican a su ruta: así los códigos de
        # `POST /v1/triage` no cambian.
        reserved = _CREATE_RESERVED_FIELDS if request.url.path == INCIDENTS_PATH else _RESERVED_FIELDS
        status, code, message, field = _classify_request_error(exc.errors(), reserved)
        return _error_response(status, code, message, field)

    @app.exception_handler(IncidentIdConflictError)
    async def _on_id_conflict(_: Request, exc: IncidentIdConflictError) -> JSONResponse:
        return _error_response(409, "incident_id_conflict", str(exc), "incident_id")

    @app.exception_handler(IncidentNotFoundError)
    async def _on_not_found(_: Request, exc: IncidentNotFoundError) -> JSONResponse:
        return _error_response(404, "incident_not_found", str(exc), "incident_id")

    @app.exception_handler(StarletteHTTPException)
    async def _on_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Solo 405 adopta la envoltura común (spec 002 FR-012); el resto conserva su forma.
        if exc.status_code == 405:
            return _error_response(
                405, "method_not_allowed", "Método no permitido para este recurso.", headers=exc.headers
            )
        return await http_exception_handler(request, exc)

    @app.exception_handler(TriageValidationError)
    async def _on_triage_validation_error(_: Request, exc: TriageValidationError) -> JSONResponse:
        return _error_response(422, exc.code, exc.message, exc.field)

    @app.exception_handler(Exception)
    async def _on_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Nunca se registra el cuerpo ni `raw_text` (spec 001 §6.4).
        logger.error("Fallo interno en %s %s: %s", request.method, request.url.path, type(exc).__name__)
        return _error_response(500, "internal_error", _INTERNAL_MESSAGE)

    health_log = _HealthLog()

    @app.get("/v1/health", response_model=LivenessResponse)
    def liveness() -> dict:
        return {"status": "ok"}

    @app.get(
        "/health",
        response_model=HealthResponse,
        responses={503: {"model": HealthResponse}, 405: {"model": ErrorEnvelope}},
    )
    def health() -> JSONResponse:
        """Disponibilidad del servicio: consulta el almacén en cada petición (spec 004 FR-001)."""
        started = time.perf_counter()
        available = service.check_health()
        status_code = 200 if available else 503
        health_log.record(available, (time.perf_counter() - started) * 1000, status_code)
        return JSONResponse(status_code=status_code, content=health_to_contract(available))

    triage_responses: dict = {
        400: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
        500: {"model": ErrorEnvelope},
    }

    # `POST /api/v1/incidents/triage` es un alias exacto del mismo handler: mismo esquema,
    # cuerpo, códigos y sobre de error (spec 007 FR-027, desviación D-G8).
    @app.post(
        "/api/v1/incidents/triage", response_model=TriageResponse, responses=triage_responses, dependencies=business
    )
    @app.post("/v1/triage", response_model=TriageResponse, responses=triage_responses, dependencies=business)
    def triage(request: TriageRequest) -> dict:
        reports = [ReportInput(raw_text=r.raw_text, created_at=r.created_at) for r in request.reports]
        results = service.triage_incident(reports)
        return {"results": [to_contract(r) for r in results]}

    @app.get(
        "/api/v1/incidents/summary",
        response_model=ActiveIncidentsSummaryResponse,
        responses={
            400: {"model": ErrorEnvelope},
            405: {"model": ErrorEnvelope},
            422: {"model": ErrorEnvelope},
            500: {"model": ErrorEnvelope},
        },
        dependencies=business,
    )
    def incidents_summary(params: Annotated[SummaryQueryParams, Query()]) -> dict:
        """Resumen de incidentes activos, con filtro de componente e instante opcionales."""
        started = time.perf_counter()
        summary = service.get_active_incidents_summary(
            params.component, parse_reference_time(params.reference_time)
        )
        body = summary_to_contract(summary)
        # Solo cifras, duración y estado: nunca títulos ni parámetros (spec 002 FR-015).
        logger.info(
            "Resumen de activos: total_active=%d breached_count=%d duracion_ms=%.1f estado=200",
            summary.total_active,
            summary.breached_count,
            (time.perf_counter() - started) * 1000,
        )
        return body

    @app.post(
        INCIDENTS_PATH,
        status_code=201,
        response_model=IncidentCreatedResponse,
        responses={
            400: {"model": ErrorEnvelope},
            405: {"model": ErrorEnvelope},
            409: {"model": ErrorEnvelope},
            422: {"model": ErrorEnvelope},
            500: {"model": ErrorEnvelope},
        },
        dependencies=business,
    )
    def create_incident(request: CreateIncidentRequest) -> dict:
        """Crea un incidente clasificado y avisa si duplica uno abierto (spec 003 US1–US2)."""
        started = time.perf_counter()
        creation = service.create_incident(
            CreateIncidentInput(
                title=request.title,
                raw_text=request.raw_text,
                incident_id=request.incident_id,
                created_at=parse_instant(request.created_at, "created_at"),
                status=request.status,
                resolved_at=parse_instant(request.resolved_at, "resolved_at"),
            )
        )
        # Solo identificador, aviso, duración y código: nunca título ni texto (spec 003 FR-021).
        logger.info(
            "Incidente creado: incident_id=%s is_duplicate=%s duplicados=%d similares=%d semantica=%s "
            "duracion_ms=%.1f codigo=201",
            creation.incident.incident_id,
            creation.is_duplicate,
            len(creation.duplicate_of),
            len(creation.possible_duplicates),
            creation.semantic_search,
            (time.perf_counter() - started) * 1000,
        )
        return creation_to_contract(creation)

    @app.get(
        INCIDENTS_PATH + "/{incident_id}/sla",
        response_model=SLAEvaluationResponse,
        responses={
            400: {"model": ErrorEnvelope},
            404: {"model": ErrorEnvelope},
            405: {"model": ErrorEnvelope},
            422: {"model": ErrorEnvelope},
            500: {"model": ErrorEnvelope},
        },
        dependencies=business,
    )
    def incident_sla(
        incident_id: Annotated[str, Path(max_length=MAX_INCIDENT_ID_CHARS)],
        params: Annotated[SLAQueryParams, Query()],
    ) -> dict:
        """Audita el SLA de un incidente en un instante, sin modificar nada (spec 003 US3)."""
        started = time.perf_counter()
        audit = service.evaluate_incident_sla(incident_id, parse_reference_time(params.reference_time))
        # Solo identificador, duración y código: nunca títulos (spec 003 FR-021).
        logger.info(
            "Auditoría de SLA: incident_id=%s duracion_ms=%.1f codigo=200",
            incident_id,
            (time.perf_counter() - started) * 1000,
        )
        return sla_audit_to_contract(audit)

    return app
