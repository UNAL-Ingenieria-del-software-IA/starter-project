"""Detector determinista de duplicados por clave de grupo (`DuplicateDetectorPort`, spec 007 FR-008).

Encapsula la búsqueda clásica de spec 003: `IncidentRepositoryPort.find_open_duplicates`
con la `duplicate_group_key` que calculó el dominio (Art. 1.11). No usa búsqueda
semántica ni LLM: es la composición por defecto sin PostgreSQL o sin `GEMINI_API_KEY`, y
el respaldo del detector LangGraph.

Vive en su propio módulo, sin importar LangGraph ni LangChain, para que las invocaciones
sobre SQLite no carguen esas librerías (spec 007 RNF-005).
"""

from __future__ import annotations

from typing import Optional, Tuple

from src.application.ports import (
    DuplicateDetectionResult,
    IncidentRepositoryPort,
    SemanticSearchState,
)


class HeuristicDuplicateDetector:
    """Implementación de `DuplicateDetectorPort` que solo usa la señal exacta por clave."""

    def __init__(self, repository: IncidentRepositoryPort) -> None:
        self._repository = repository

    def key_duplicates(self, incident_id: str, duplicate_group_key: Optional[str]) -> Tuple[str, ...]:
        """Activos con la misma clave y otro id. Sin clave nunca hay duplicado (spec 003).

        Raises:
            StoreUnavailableError: si el almacén de incidentes no responde (se propaga).
        """
        if duplicate_group_key is None:
            return ()
        return tuple(
            item.incident_id for item in self._repository.find_open_duplicates(duplicate_group_key, incident_id)
        )

    def detect_open_duplicates(
        self,
        incident_id: str,
        title: str,
        raw_text: str,
        duplicate_group_key: Optional[str],
        *,
        semantic_search: SemanticSearchState = "disabled",
    ) -> DuplicateDetectionResult:
        """Señal exacta de spec 003; `semantic_search` deja que el respaldo diga `unavailable`."""
        return DuplicateDetectionResult(
            incident_id, self.key_duplicates(incident_id, duplicate_group_key), (), semantic_search
        )
