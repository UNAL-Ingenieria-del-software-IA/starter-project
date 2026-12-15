"""Límites de entrada compartidos por los tres canales primarios (spec 013 FR-013, FR-014, FR-021).

El Principio 8.4 exige acotar la entrada en **todo** canal, y el 2.4 coloca esos controles en
cada adaptador primario, no en `application/`. Este módulo es la única fuente de los topes:
web los declara en sus esquemas y su middleware, y CLI y MCP llaman a `check_text_limits`
antes del servicio. Solo depende de la biblioteca estándar y del `ValidationError` de
`application`, así que no ata a ningún framework.

El tope de 4 000 caracteres coincide con el recorte del guardarraíl de los agentes
(`agent_guardrails.DEFAULT_MAX_CHARS`): lo que entra al sistema es lo que ve el modelo.
`IncidentService` conserva su tope interno de 5 000, ahora inalcanzable desde los canales.
"""

from __future__ import annotations

from typing import Mapping, Optional

from src.application.services import ValidationError

MAX_BODY_BYTES = 262_144
MAX_TRIAGE_REPORTS = 20
MAX_RAW_TEXT_CHARS = 4_000
MAX_TITLE_CHARS = 200
MAX_INCIDENT_ID_CHARS = 64

# Tope por nombre de campo. `query` (búsqueda semántica de MCP) usa el del texto.
FIELD_LIMITS: Mapping[str, int] = {
    "raw_text": MAX_RAW_TEXT_CHARS,
    "query": MAX_RAW_TEXT_CHARS,
    "title": MAX_TITLE_CHARS,
    "incident_id": MAX_INCIDENT_ID_CHARS,
}


def too_long_message(limit: int) -> str:
    """Mensaje común de spec 003 para un campo demasiado largo."""
    return f"El campo supera los {limit} caracteres."


def check_text_limits(fields: Mapping[str, Optional[str]]) -> Optional[ValidationError]:
    """Devuelve el primer campo que supera su tope como `ValidationError`, o `None`.

    Los campos `None` se ignoran. Las longitudes se cuentan en caracteres, igual que
    `max_length` de los esquemas web.

    Raises:
        KeyError: si un campo no tiene tope declarado en `FIELD_LIMITS`.
    """
    for field, value in fields.items():
        limit = FIELD_LIMITS[field]
        if value is not None and len(value) > limit:
            return ValidationError("invalid_payload", too_long_message(limit), field)
    return None
