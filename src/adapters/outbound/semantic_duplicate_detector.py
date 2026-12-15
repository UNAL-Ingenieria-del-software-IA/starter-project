"""Detector de duplicados por clave más similitud semántica (`DuplicateDetectorPort`, spec 006).

Combina dos puertos: la señal exacta y determinista de spec 003
(`IncidentRepositoryPort.find_open_duplicates`) y la señal semántica consultiva
(`IncidentSemanticSearchPort`). No importa drivers ni proveedores: cualquier implementación
de los puertos sirve, incluidos los dobles de las pruebas.

Orden (FR-008): duplicados por clave → indexar el incidente → buscar similares sin él. Se
indexa antes de buscar para que dos registros simultáneos parecidos puedan verse entre sí,
como el «guardar y después buscar» de spec 003 research §R5.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

from src.application.ports import (
    SEARCH_LIMIT_MAX,
    DuplicateDetectionResult,
    IncidentRepositoryPort,
    IncidentSemanticSearchPort,
    SimilarIncidentMatch,
    semantic_text,
)

logger = logging.getLogger("incidentops.semantic")

POSSIBLE_DUPLICATES_LIMIT = 5
MIN_SIMILARITY = 0.45


class SemanticDuplicateDetector:
    """Implementación de `DuplicateDetectorPort`; sin índice semántico la búsqueda queda `disabled`."""

    def __init__(
        self,
        repository: IncidentRepositoryPort,
        semantic_search: Optional[IncidentSemanticSearchPort] = None,
        *,
        limit: int = POSSIBLE_DUPLICATES_LIMIT,
        min_similarity: float = MIN_SIMILARITY,
    ) -> None:
        self._repository = repository
        self._semantic = semantic_search
        self._limit = limit
        self._min_similarity = min_similarity

    def detect_open_duplicates(
        self,
        incident_id: str,
        title: str,
        raw_text: str,
        duplicate_group_key: Optional[str],
    ) -> DuplicateDetectionResult:
        # Señal exacta (spec 003): un fallo del almacén de incidentes se propaga.
        duplicate_of: Tuple[str, ...] = ()
        if duplicate_group_key is not None:
            duplicate_of = tuple(
                item.incident_id for item in self._repository.find_open_duplicates(duplicate_group_key, incident_id)
            )
        if self._semantic is None:
            return DuplicateDetectionResult(incident_id, duplicate_of, (), "disabled")

        try:
            possible = self._semantic_matches(incident_id, title, raw_text, duplicate_of)
        except Exception as exc:  # noqa: BLE001 — la señal semántica nunca rompe el registro (FR-007).
            # Solo el tipo: el mensaje podría arrastrar texto del incidente (RNF-002).
            logger.warning(
                "Búsqueda semántica no disponible: incident_id=%s error=%s", incident_id, type(exc).__name__
            )
            return DuplicateDetectionResult(incident_id, duplicate_of, (), "unavailable")
        return DuplicateDetectionResult(incident_id, duplicate_of, possible, "enabled")

    def _semantic_matches(
        self, incident_id: str, title: str, raw_text: str, duplicate_of: Tuple[str, ...]
    ) -> Tuple[SimilarIncidentMatch, ...]:
        if self._semantic is None:
            raise RuntimeError("La búsqueda semántica no está configurada.")
        incident = self._repository.get_incident(incident_id)
        if incident is None:
            raise LookupError("El incidente recién guardado no está en el almacén.")
        self._semantic.index_incident(incident_id, title, raw_text, incident.component, incident.status)
        # Se piden de más para poder quitar los que ya son duplicados exactos (FR-009).
        matches = self._semantic.search_similar(
            semantic_text(title, raw_text),
            limit=min(SEARCH_LIMIT_MAX, self._limit + len(duplicate_of)),
            only_open=True,
            exclude_incident_id=incident_id,
            min_similarity=self._min_similarity,
        )
        exact = set(duplicate_of)
        return tuple(match for match in matches if match.incident_id not in exact)[: self._limit]
