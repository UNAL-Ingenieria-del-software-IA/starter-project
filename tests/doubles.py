"""Dobles de los puertos secundarios para las pruebas (Constitución Art. III.6).

`InMemoryIncidentRepository` permite verificar las reglas de los casos de uso sin abrir
SQLite. Su semántica es la de los contratos de spec 002 y spec 003
(`specs/003-incident-lifecycle-sla/contracts/incident-repository-port.md`), y las
baterías de conformidad la comparan con `SQLiteIncidentRepository`.
"""

from __future__ import annotations

import math
import re
import threading
import time
import zlib
from dataclasses import replace
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from src.application.ports import (
    SNIPPET_MAX_LENGTH,
    IncidentIdConflictError,
    SemanticSearchUnavailableError,
    SimilarIncidentMatch,
    semantic_text,
    sort_matches,
    validate_search_arguments,
)
from src.domain.models import ACTIVE_STATUSES, Incident
from src.domain.sla_calculator import get_sla_rule_for_severity
from src.domain.working_time_calculator import to_bogota


def _normalized(incident: Incident) -> Incident:
    return replace(
        incident,
        created_at=to_bogota(incident.created_at),
        resolved_at=to_bogota(incident.resolved_at) if incident.resolved_at is not None else None,
    )


class InMemoryIncidentRepository:
    """Almacén en memoria con la misma semántica observable que el adaptador SQLite."""

    def __init__(self, incidents: Iterable[Incident] = ()) -> None:
        self._items: Dict[str, Incident] = {}
        self._lock = threading.Lock()
        for incident in incidents:
            self.save_incident(incident)

    def save_incident(self, incident: Incident) -> None:
        get_sla_rule_for_severity(incident.severity)  # ValueError si no hay política.
        with self._lock:
            self._items[incident.incident_id] = _normalized(incident)

    def add_incident(self, incident: Incident) -> None:
        get_sla_rule_for_severity(incident.severity)  # ValueError si no hay política.
        with self._lock:
            if incident.incident_id in self._items:
                raise IncidentIdConflictError(incident.incident_id)
            self._items[incident.incident_id] = _normalized(incident)

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        stored = self._items.get(incident_id)
        return replace(stored) if stored is not None else None

    def find_open_duplicates(self, duplicate_group_key: str, exclude_incident_id: str) -> Sequence[Incident]:
        matches = [
            replace(item)
            for item in self._items.values()
            if item.status in ACTIVE_STATUSES
            and item.duplicate_group_key == duplicate_group_key
            and item.incident_id != exclude_incident_id
        ]
        return sorted(matches, key=lambda item: (item.created_at, item.incident_id))

    def list_active_incidents(self, component: Optional[str] = None) -> Sequence[Incident]:
        # Igual que la consulta cubriente de SQLite: el resumen no usa los campos de H003.
        return [
            replace(item, recommended_team=None, duplicate_group_key=None)
            for item in self._items.values()
            if item.status in ACTIVE_STATUSES and (component is None or item.component == component)
        ]

    def check_health(self) -> bool:
        return True


class ToggleHealthRepository(InMemoryIncidentRepository):
    """Doble cuya sonda devuelve `available`, alternable por la prueba (spec 004 E3, E5).

    `health_calls` cuenta las invocaciones de `check_health()` para comprobar que la sonda
    consulta el almacén en cada petición, sin caché (FR-001).
    """

    def __init__(self, incidents: Iterable[Incident] = (), *, available: bool = True) -> None:
        super().__init__(incidents)
        self.available = available
        self.health_calls = 0

    def check_health(self) -> bool:
        self.health_calls += 1
        return self.available


class FailingIncidentRepository(InMemoryIncidentRepository):
    """Doble que simula un fallo inesperado del almacén al leer activos (spec 002 FR-012/FR-013)."""

    def list_active_incidents(self, component: Optional[str] = None) -> Sequence[Incident]:
        raise RuntimeError("fallo simulado del almacén")


class FailingOnAddRepository(InMemoryIncidentRepository):
    """Doble que simula un fallo inesperado del almacén al crear (spec 003 E17)."""

    def add_incident(self, incident: Incident) -> None:
        raise RuntimeError("fallo simulado del almacén")


class SequenceIdGenerator:
    """Generador de identificadores con una secuencia fija, para pruebas deterministas."""

    def __init__(self, ids: Iterable[str]) -> None:
        self._ids: List[str] = list(ids)
        self._lock = threading.Lock()

    def new_id(self) -> str:
        with self._lock:
            if not self._ids:
                raise RuntimeError("SequenceIdGenerator agotado")
            return self._ids.pop(0)


# -- Búsqueda semántica (spec 006) ------------------------------------------------------


class FakeEmbeddings:
    """Proveedor de embeddings determinista y sin red (spec 006, «Escenarios»).

    Bolsa de palabras: cada palabra en minúsculas suma 1 en una dimensión elegida por un
    hash estable (`crc32`). Textos con las mismas palabras dan el mismo vector y textos que
    comparten la mayoría quedan cerca en coseno. `dimensions` permite simular un proveedor
    mal configurado (FR-016).
    """

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions
        self.calls = 0

    def _vector(self, text: str) -> List[float]:
        vector = [0.0] * self.dimensions
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode("utf-8")) % self.dimensions] += 1.0
        if not any(vector):
            vector[0] = 1.0
        return vector

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        self.calls += 1
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> List[float]:
        self.calls += 1
        return self._vector(text)


class InMemorySemanticSearch:
    """Doble de `IncidentSemanticSearchPort` con la semántica de spec 006 FR-002–FR-005."""

    def __init__(self, embeddings: Optional[FakeEmbeddings] = None) -> None:
        self._embeddings = embeddings or FakeEmbeddings()
        self._rows: Dict[str, Tuple[str, str, str, str, List[float]]] = {}
        self._lock = threading.Lock()
        # Cuenta llamadas por método (spec 007 E10 y E14).
        self.index_calls = 0
        self.search_calls = 0

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        self.index_calls += 1
        if not title.strip() and not raw_text.strip():
            raise ValueError("No se puede indexar un incidente sin título ni texto.")
        vector = self._embeddings.embed_documents([semantic_text(title, raw_text)])[0]
        with self._lock:
            self._rows[incident_id] = (title, raw_text, component, status, vector)

    def search_similar(
        self,
        query_text: str,
        limit: int = 5,
        only_open: bool = True,
        exclude_incident_id: Optional[str] = None,
        min_similarity: float = 0.45,
    ) -> List[SimilarIncidentMatch]:
        self.search_calls += 1
        validate_search_arguments(query_text, limit, min_similarity)
        query = self._embeddings.embed_query(query_text)
        with self._lock:
            rows = list(self._rows.items())
        matches = []
        for incident_id, (title, raw_text, component, status, vector) in rows:
            if incident_id == exclude_incident_id or (only_open and status not in ACTIVE_STATUSES):
                continue
            score = _cosine(query, vector)
            # Como en SQL: el umbral se compara con la similitud sin redondear.
            if score >= min_similarity:
                matches.append(
                    SimilarIncidentMatch(
                        incident_id, title, component, status, round(score, 4), raw_text[:SNIPPET_MAX_LENGTH]
                    )
                )
        return sort_matches(matches)[:limit]


class FailingSemanticSearch:
    """Doble que no responde al indexar (`fail_on="index"`) o al buscar (`"search"`)."""

    def __init__(self, fail_on: str = "index", message: str = "fallo con texto secreto del incidente") -> None:
        self._fail_on = fail_on
        self._message = message

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        if self._fail_on == "index":
            raise SemanticSearchUnavailableError(self._message)

    def search_similar(self, query_text: str, limit: int = 5, only_open: bool = True,
                       exclude_incident_id: Optional[str] = None,
                       min_similarity: float = 0.45) -> List[SimilarIncidentMatch]:
        raise SemanticSearchUnavailableError(self._message)


def _cosine(left: List[float], right: List[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


# -- Agente de triaje (spec 007 Parte II) -----------------------------------------------


class CountingIncidentRepository(InMemoryIncidentRepository):
    """Repositorio en memoria que cuenta las llamadas a cada operación (spec 007 E39)."""

    def __init__(self, incidents: Iterable[Incident] = ()) -> None:
        super().__init__(incidents)
        self.calls: Dict[str, int] = {}

    def _count(self, name: str) -> None:
        with self._lock:
            self.calls[name] = self.calls.get(name, 0) + 1

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def add_incident(self, incident: Incident) -> None:
        self._count("add_incident")
        super().add_incident(incident)

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        self._count("get_incident")
        return super().get_incident(incident_id)

    def find_open_duplicates(self, duplicate_group_key: str, exclude_incident_id: str) -> Sequence[Incident]:
        self._count("find_open_duplicates")
        return super().find_open_duplicates(duplicate_group_key, exclude_incident_id)

    def list_active_incidents(self, component: Optional[str] = None) -> Sequence[Incident]:
        self._count("list_active_incidents")
        return super().list_active_incidents(component)


class RecordingSemanticSearch:
    """Doble de `IncidentSemanticSearchPort` programado por la prueba (spec 007 E24–E27, E33).

    `search_similar` registra sus argumentos y devuelve `matches` tal cual, **sin** aplicar
    `limit` (así se comprueba el tope del agente); o lanza `raises`, o tarda `delay` s.
    """

    def __init__(
        self,
        matches: Sequence[SimilarIncidentMatch] = (),
        *,
        raises: Optional[BaseException] = None,
        delay: float = 0.0,
    ) -> None:
        self._matches = list(matches)
        self._raises = raises
        self._delay = delay
        self._lock = threading.Lock()
        self.index_calls = 0
        self.search_calls = 0
        self.search_args: List[Dict[str, Any]] = []

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        with self._lock:
            self.index_calls += 1

    def search_similar(
        self,
        query_text: str,
        limit: int = 5,
        only_open: bool = True,
        exclude_incident_id: Optional[str] = None,
        min_similarity: float = 0.45,
    ) -> List[SimilarIncidentMatch]:
        with self._lock:
            self.search_calls += 1
            self.search_args.append(
                {
                    "query_text": query_text,
                    "limit": limit,
                    "only_open": only_open,
                    "exclude_incident_id": exclude_incident_id,
                    "min_similarity": min_similarity,
                }
            )
        if self._delay:
            time.sleep(self._delay)
        if self._raises is not None:
            raise self._raises
        return list(self._matches)


class FixedSemanticSearch:
    """Doble de `IncidentSemanticSearchPort` con una lista fija de candidatos (spec 013 E7–E9).

    Devuelve los `SimilarIncidentMatch` dados en su orden, sin umbral ni tope (así se
    comprueban los del agente), y solo quita el `exclude_incident_id`. No indexa.
    """

    def __init__(self, matches: Sequence[SimilarIncidentMatch] = ()) -> None:
        self._matches = list(matches)
        self.search_calls = 0

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        raise AssertionError("FixedSemanticSearch no indexa: el agente de triaje solo consulta.")

    def search_similar(
        self,
        query_text: str,
        limit: int = 5,
        only_open: bool = True,
        exclude_incident_id: Optional[str] = None,
        min_similarity: float = 0.45,
    ) -> List[SimilarIncidentMatch]:
        self.search_calls += 1
        return [match for match in self._matches if match.incident_id != exclude_incident_id]


class CountingServiceSpy:
    """Espía de `IncidentService` para los canales web, CLI y MCP (spec 013 E11, E13, E13b, E14).

    Envuelve un servicio real y cuenta las llamadas por método público. Con `raises`, todo
    método salvo `check_health` cuenta la llamada y lanza esa excepción en lugar de delegar.
    """

    def __init__(self, service: Any = None, *, raises: Optional[BaseException] = None) -> None:
        self._service = service
        self._raises = raises
        self._lock = threading.Lock()
        self.calls: Dict[str, int] = {}

    @property
    def total_calls(self) -> int:
        """Llamadas a métodos de negocio (todo salvo la sonda `check_health`)."""
        return sum(count for name, count in self.calls.items() if name != "check_health")

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        target = getattr(self._service, name) if self._service is not None else None

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                self.calls[name] = self.calls.get(name, 0) + 1
            if self._raises is not None and name != "check_health":
                raise self._raises
            if target is None:
                if name == "check_health":
                    return True
                raise AttributeError(name)
            return target(*args, **kwargs)

        return wrapper


VerdictFactory = Callable[[str, Optional[datetime], Sequence[SimilarIncidentMatch]], Any]


class FakeVerdictProvider:
    """Doble del proveedor de veredicto del agente de triaje (spec 007 «Escenarios», Parte II).

    Recibe la misma entrada que el modelo real, `(raw_text, created_at, context)`, cuenta
    sus llamadas y devuelve el veredicto programado (`verdict` o `respond(...)`), lanza
    `raises` o tarda `delay` s antes de responder. Sin red ni credenciales.
    """

    def __init__(
        self,
        verdict: Any = None,
        *,
        respond: Optional[VerdictFactory] = None,
        raises: Optional[BaseException] = None,
        delay: float = 0.0,
    ) -> None:
        self._verdict = verdict
        self._respond = respond
        self._raises = raises
        self._delay = delay
        self._lock = threading.Lock()
        self.calls = 0
        self.received: List[Tuple[str, Optional[datetime], Tuple[SimilarIncidentMatch, ...]]] = []

    def __call__(
        self, raw_text: str, created_at: Optional[datetime], context: Sequence[SimilarIncidentMatch]
    ) -> Any:
        with self._lock:
            self.calls += 1
            self.received.append((raw_text, created_at, tuple(context)))
        if self._delay:
            time.sleep(self._delay)
        if self._raises is not None:
            raise self._raises
        if self._respond is not None:
            return self._respond(raw_text, created_at, context)
        return self._verdict
