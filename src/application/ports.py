"""Puertos secundarios declarados con `typing.Protocol` (Constitución Art. 2.4 y III).

Los adaptadores no heredan de estas clases: solo satisfacen su forma. `Protocol` no
valida en ejecución; la conformidad se verifica en `tests/test_spec_002_summary.py` y
`tests/test_spec_003_lifecycle_sla.py`, y las fronteras con Ruff y
`tests/test_arquitectura.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, List, Literal, Optional, Protocol, Sequence, Tuple, runtime_checkable

from src.domain.models import Incident, IncidentReport, IncidentStatus, TriageResult

# Estado de la búsqueda semántica en una creación (spec 006 FR-001).
SemanticSearchState = Literal["enabled", "disabled", "unavailable"]


class IncidentIdConflictError(Exception):
    """El identificador ya existe en el almacén; lo lanza `add_incident` (spec 003 FR-004)."""

    def __init__(self, incident_id: str) -> None:
        super().__init__(f"Ya existe un incidente con el identificador {incident_id}.")
        self.incident_id = incident_id


class StoreUnavailableError(RuntimeError):
    """El almacén no responde, al componer el servicio o durante una operación.

    La lanza la raíz de composición cuando el almacén no supera `check_health()`, y un
    adaptador de salida cuando pierde la conexión durante una operación del puerto
    (spec 004 research §R3 y §R6). El mensaje nunca incluye la URL ni la causa del driver
    (Constitución 3.3 y 3.5).
    """

    def __init__(self, message: str = "El almacén de incidentes no responde.") -> None:
        super().__init__(message)


class ClockPort(Protocol):
    """Suministra el instante de referencia; el núcleo nunca lee el reloj (Art. 1.3)."""

    def now(self) -> datetime:
        """Devuelve el instante actual según la implementación inyectada."""
        ...


class IncidentIdGeneratorPort(Protocol):
    """Suministra identificadores nuevos; el núcleo no genera aleatoriedad (Art. 1.3).

    Justificación: spec 003, research §R7 (Constitución 3.0.0, Principio 3.2).
    """

    def new_id(self) -> str:
        """Devuelve un identificador `INC-` seguido de 8 dígitos hexadecimales en mayúsculas."""
        ...


class IncidentRepositoryPort(Protocol):
    """Almacén de incidentes expresado en entidades de dominio (Art. III.2–III.3).

    No expone SQL, filas, tablas ni DSN. Los instantes se devuelven normalizados a hora
    de Bogotá. Justificación de cada método: ADR-006 y spec 003 (research §R4).
    """

    def save_incident(self, incident: Incident) -> None:
        """Inserta o reemplaza el incidente por `incident_id`.

        Raises:
            ValueError: si la severidad no tiene política SLA.
        """
        ...

    def add_incident(self, incident: Incident) -> None:
        """Inserta el incidente sin reemplazar uno existente (spec 003 FR-004).

        Raises:
            IncidentIdConflictError: si ya existe ese `incident_id`; el existente no cambia.
            ValueError: si la severidad no tiene política SLA.
        """
        ...

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        """Devuelve el incidente con ese identificador, o `None` si no existe."""
        ...

    def find_open_duplicates(self, duplicate_group_key: str, exclude_incident_id: str) -> Sequence[Incident]:
        """Activos con esa clave de grupo y otro identificador, por `(created_at, incident_id)`.

        La clave la calcula el dominio (Art. 1.11); el puerto solo compara igualdad. Quien
        llama nunca pasa una clave vacía ni nula.
        """
        ...

    def list_active_incidents(self, component: Optional[str] = None) -> Sequence[Incident]:
        """Incidentes activos (estado distinto de `RESOLVED`), del componente si se indica.

        El componente se compara tal cual (quien llama ya lo normalizó). Sin orden
        garantizado: ordenar es responsabilidad del caso de uso.
        """
        ...

    def check_health(self) -> bool:
        """`True` si el almacén responde. Nunca lanza."""
        ...


@runtime_checkable
class TriageClassifierPort(Protocol):
    """Clasificador de un reporte (Constitución Art. 3.2, ADR-007 §3, spec 007 FR-015).

    Un solo método: no expone proveedor, modelo, prompt, credenciales, red ni SQL. El
    reporte lleva su instante. `strategy` y `similar_incident_ids` los fija la
    implementación. `RuleBasedTriageClassifier` (dominio) lo satisface por tipado
    estructural; `LangGraphTriageAgent` (salida) con respaldo de reglas.
    """

    def classify_incident(self, report: IncidentReport) -> TriageResult:
        """Clasificación de un reporte. Nunca lanza por la parte de IA (Art. VI.2)."""
        ...


# -- Búsqueda semántica de posibles duplicados (spec 006) ----------------------------
# Los tipos de valor viven en la aplicación, no en el dominio (spec 006 RNF-001): la
# similitud semántica es una señal consultiva que el núcleo determinista no conoce.


class SemanticSearchUnavailableError(RuntimeError):
    """La base vectorial o el proveedor de embeddings no responde (spec 006 FR-004).

    El mensaje nunca incluye el DSN, la clave de API ni la causa del driver.
    """

    def __init__(self, message: str = "La búsqueda semántica no está disponible.") -> None:
        super().__init__(message)


class SemanticSearchDisabledError(SemanticSearchUnavailableError):
    """La búsqueda semántica no está configurada en este proceso (spec 007 FR-011)."""

    def __init__(self, message: str = "La búsqueda semántica no está configurada.") -> None:
        super().__init__(message)


# Longitud máxima del extracto de `raw_text` en cada coincidencia (spec 007 FR-012).
SNIPPET_MAX_LENGTH = 160


@dataclass(frozen=True)
class SimilarIncidentMatch:
    """Un incidente indexado parecido al texto consultado (spec 006, spec 007 FR-012).

    `similarity_score` es `1 - distancia coseno` redondeado a 4 decimales, en `[-1, 1]`.
    No lleva el `raw_text` completo: `snippet` es su prefijo de como máximo
    `SNIPPET_MAX_LENGTH` caracteres, y solo lo publica `search_similar_incidents`.
    """

    incident_id: str
    title: str
    component: str
    status: IncidentStatus
    similarity_score: float
    snippet: str = ""


@dataclass(frozen=True)
class DuplicateDetectionResult:
    """Duplicados de un incidente recién guardado (spec 006 FR-001, FR-007, FR-009).

    `duplicate_of` es la señal exacta y determinista de spec 003 (misma clave de grupo).
    `possible_duplicates` es la señal semántica, consultiva, sin el propio incidente ni los
    ids que ya estén en `duplicate_of`.
    """

    incident_id: str
    duplicate_of: Tuple[str, ...]
    possible_duplicates: Tuple[SimilarIncidentMatch, ...]
    semantic_search: SemanticSearchState


SEARCH_LIMIT_MAX = 50


def semantic_text(title: str, raw_text: str) -> str:
    """Texto que se indexa y se busca: título y relato separados por una línea en blanco.

    Indexación y búsqueda lo construyen igual (spec 006 FR-006).
    """
    return f"{title.strip()}\n\n{raw_text.strip()}"


def validate_search_arguments(query_text: str, limit: int, min_similarity: float) -> None:
    """Precondiciones de `search_similar` comunes a toda implementación (spec 006 FR-005).

    Raises:
        ValueError: si el texto está en blanco, `limit` no está en `1..50` o el umbral no
            está en `[-1, 1]`.
    """
    if not query_text.strip():
        raise ValueError("El texto de búsqueda no puede estar vacío.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= SEARCH_LIMIT_MAX:
        raise ValueError(f"limit debe estar entre 1 y {SEARCH_LIMIT_MAX}.")
    if not -1.0 <= min_similarity <= 1.0:
        raise ValueError("min_similarity debe estar entre -1 y 1.")


def sort_matches(matches: Iterable[SimilarIncidentMatch]) -> List[SimilarIncidentMatch]:
    """Orden del contrato: similitud descendente y luego `incident_id` (spec 006 FR-003)."""
    return sorted(matches, key=lambda match: (-match.similarity_score, match.incident_id))


@runtime_checkable
class IncidentSemanticSearchPort(Protocol):
    """Índice semántico de incidentes (spec 006). No expone SQL, vectores ni DSN."""

    def index_incident(
        self,
        incident_id: str,
        title: str,
        raw_text: str,
        component: str,
        status: IncidentStatus,
    ) -> None:
        """Indexa o reemplaza el incidente por `incident_id` (upsert idempotente, FR-002).

        Raises:
            ValueError: si título y texto están vacíos o el vector no tiene 768 dimensiones.
            SemanticSearchUnavailableError: si la base o el proveedor no responden.
        """
        ...

    def search_similar(
        self,
        query_text: str,
        limit: int = 5,
        only_open: bool = True,
        exclude_incident_id: Optional[str] = None,
        min_similarity: float = 0.45,
    ) -> List[SimilarIncidentMatch]:
        """Como máximo `limit` incidentes con similitud `>= min_similarity` (FR-003).

        Excluye `exclude_incident_id`; con `only_open` solo devuelve estados activos
        (`ACTIVE_STATUSES`). Orden: similitud descendente y luego `incident_id`.

        Raises:
            ValueError: si `query_text` está en blanco, `limit` no está en `1..50` o
                `min_similarity` no está en `[-1, 1]` (FR-005).
            SemanticSearchUnavailableError: si la base o el proveedor no responden.
        """
        ...


@runtime_checkable
class DuplicateDetectorPort(Protocol):
    """Detecta duplicados abiertos de un incidente ya guardado (spec 006 FR-007, FR-008)."""

    def detect_open_duplicates(
        self,
        incident_id: str,
        title: str,
        raw_text: str,
        duplicate_group_key: Optional[str],
    ) -> DuplicateDetectionResult:
        """Señal exacta por clave más señal semántica consultiva.

        Nunca lanza por la parte semántica: un fallo se informa como
        `semantic_search == "unavailable"`. Los fallos del almacén de incidentes
        (`StoreUnavailableError`) sí se propagan, igual que en spec 003.
        """
        ...
