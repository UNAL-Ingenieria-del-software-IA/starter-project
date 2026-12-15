"""DTO del canal HTTP (spec 001 §5 y §6.3; spec 002, contrato del resumen; spec 003, creación y SLA;
spec 004, sondas de salud).

Solo describen la forma del contrato: los valores válidos de severidad, estado, equipo,
acción y tipo de duplicado se toman de los `Literal` del dominio, nunca se redefinen aquí
(Art. 1.1).
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from src.adapters.inbound.input_limits import (
    MAX_INCIDENT_ID_CHARS,
    MAX_RAW_TEXT_CHARS,
    MAX_TITLE_CHARS,
    MAX_TRIAGE_REPORTS,
)
from src.domain.models import DuplicateType, IncidentStatus, SeverityLevel, TeamName, TriageAction, TriageStrategy


class ReportIn(BaseModel):
    """Reporte entrante. `incident_id` y cualquier campo desconocido se rechazan con 400.

    `raw_text` de más de 4 000 caracteres → 422 (spec 013 FR-014).
    """

    model_config = ConfigDict(extra="forbid")

    raw_text: StrictStr = Field(max_length=MAX_RAW_TEXT_CHARS)
    created_at: Optional[datetime] = None


class TriageRequest(BaseModel):
    """Cuerpo de `POST /v1/triage`: un lote de 1..20 reportes (spec 013 FR-014)."""

    model_config = ConfigDict(extra="forbid")

    reports: List[ReportIn] = Field(max_length=MAX_TRIAGE_REPORTS)


class TriageResultOut(BaseModel):
    """Campos públicos de un resultado (spec 001 §5.2; spec 007 FR-025 añade los dos últimos).

    `IncidentCreatedResponse` no publica `strategy` ni `similar_incident_ids`.
    """

    severity: SeverityLevel
    component: str
    recommended_team: TeamName
    action: TriageAction
    duplicate_type: DuplicateType
    duplicate_group_key: Optional[str]
    merge: bool
    analysis: List[str]
    strategy: TriageStrategy
    similar_incident_ids: List[str] = Field(max_length=3)


class TriageResponse(BaseModel):
    """Respuesta de `POST /v1/triage`; conserva orden y longitud del lote."""

    results: List[TriageResultOut]


class SummaryQueryParams(BaseModel):
    """Parámetros de `GET /api/v1/incidents/summary`. Uno desconocido se rechaza con 400.

    Ambos llegan como texto: el servicio normaliza el componente y `parse_reference_time`
    analiza el instante, igual que en el CLI (paridad de aceptación y rechazo).
    """

    model_config = ConfigDict(extra="forbid")

    component: Optional[StrictStr] = None
    reference_time: Optional[StrictStr] = None


class ActiveIncidentItem(BaseModel):
    """Una fila del detalle del resumen (spec 002, FR-004)."""

    incident_id: str
    title: str
    component: str
    severity: SeverityLevel
    status: IncidentStatus
    elapsed_minutes: int
    is_breached: bool
    requires_escalation: bool


class ActiveIncidentsSummaryResponse(BaseModel):
    """Respuesta del resumen; idéntica al `--format json` del CLI (FR-014)."""

    reference_time: str = Field(
        json_schema_extra={"format": "date-time"},
        description="Instante evaluado, ISO-8601 con desfase de Bogotá (-05:00).",
    )
    component_filter: Optional[str]
    total_active: int
    breached_count: int
    incidents: List[ActiveIncidentItem]


class CreateIncidentRequest(BaseModel):
    """Cuerpo de `POST /api/v1/incidents` (spec 003 FR-002).

    Todo llega como texto: longitudes, forma del identificador, estado e instantes los
    valida el servicio, igual que en el CLI (paridad de aceptación y rechazo). Un campo
    desconocido o reservado (lo asigna el triaje) se rechaza con 400. Los topes de longitud
    del canal (spec 013 FR-014) se declaran aquí y responden 422 antes del servicio.
    """

    model_config = ConfigDict(extra="forbid")

    title: StrictStr = Field(max_length=MAX_TITLE_CHARS)
    raw_text: StrictStr = Field(max_length=MAX_RAW_TEXT_CHARS)
    incident_id: Optional[StrictStr] = Field(default=None, max_length=MAX_INCIDENT_ID_CHARS)
    created_at: Optional[StrictStr] = None
    status: Optional[StrictStr] = None
    resolved_at: Optional[StrictStr] = None


class PossibleDuplicateOut(BaseModel):
    """Posible duplicado semántico (spec 006): consultivo, sin `raw_text`."""

    incident_id: str
    title: str
    component: str
    status: IncidentStatus
    similarity_score: float


class IncidentCreatedResponse(BaseModel):
    """Respuesta `201` de la creación; idéntica al `create --format json` del CLI (FR-020)."""

    incident_id: str
    title: str
    status: IncidentStatus
    created_at: str = Field(json_schema_extra={"format": "date-time"})
    resolved_at: Optional[str] = Field(json_schema_extra={"format": "date-time"})
    severity: SeverityLevel
    component: str
    recommended_team: TeamName
    action: TriageAction
    duplicate_group_key: Optional[str]
    analysis: List[str]
    is_duplicate: bool
    duplicate_of: List[str]
    possible_duplicates: List[PossibleDuplicateOut]
    semantic_search: Literal["enabled", "disabled", "unavailable"]


class SLAQueryParams(BaseModel):
    """Parámetros de `GET /api/v1/incidents/{incident_id}/sla`. Uno desconocido se rechaza con 400."""

    model_config = ConfigDict(extra="forbid")

    reference_time: Optional[StrictStr] = None


class SLAEvaluationResponse(BaseModel):
    """Respuesta `200` de la auditoría de SLA; idéntica al `sla --format json` del CLI."""

    incident_id: str
    title: str
    component: str
    severity: SeverityLevel
    status: IncidentStatus
    created_at: str = Field(json_schema_extra={"format": "date-time"})
    resolved_at: Optional[str] = Field(json_schema_extra={"format": "date-time"})
    reference_time: str = Field(json_schema_extra={"format": "date-time"})
    resolved_at_reference: bool
    elapsed_minutes: int
    allowed_minutes: int
    remaining_minutes: int
    is_breached: bool
    requires_escalation: bool


class ErrorBody(BaseModel):
    code: str
    message: str
    field: Optional[str] = None


class ErrorEnvelope(BaseModel):
    """Envoltura única de error (spec 001 §6.3)."""

    error: ErrorBody


class LivenessResponse(BaseModel):
    """Cuerpo de `GET /v1/health`: el proceso vive; no consulta el almacén (spec 004 FR-005)."""

    status: str


class HealthResponse(BaseModel):
    """Cuerpo de `GET /health` (spec 004): disponibilidad del servicio y de su almacén.

    Solo dos combinaciones son válidas: `ok`/`connected` (200) y `error`/`unavailable`
    (503). No usa el sobre común de errores (spec 004 D5).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "error"]
    database: Literal["connected", "unavailable"]
