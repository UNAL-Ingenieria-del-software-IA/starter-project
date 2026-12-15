"""Semana 3: agente de duplicados (LangGraph) y canal MCP, 100 % sin red.

Todo corre sin Google AI, sin Docker y sin PostgreSQL:

- `CosineSemanticSearch` es un doble en memoria de `IncidentSemanticSearchPort`: embeddings
  por conceptos (un léxico pequeño de sinónimos) y similitud coseno en Python puro, para
  que dos redacciones distintas del mismo problema queden cerca.
- `FakeRootCauseLLM` es un verificador determinista: confirma un candidato solo si su causa
  raíz, según una tabla fija, coincide con la del incidente nuevo. Puede lanzar o tardar
  para simular un proveedor caído.
- Una fixture autouse borra las claves de entorno y bloquea toda conexión de red que no
  sea loopback (en Windows `asyncio` usa un `socketpair` sobre 127.0.0.1).

Cubre: fronteras hexagonales con Ruff, duplicado parafraseado (INC-3101 vs. INC-3102),
falso positivo de Redis rechazado por el LLM, atajo sin LLM, respaldo cuando el LLM falla
e invocación directa de las herramientas MCP `create_incident` y `search_similar_incidents`.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from src.adapters.inbound.mcp_server import create_mcp_server
from src.adapters.outbound.clock import FixedClock
from src.adapters.outbound.demo_incidents import classified_demo_incidents
from src.adapters.outbound.langgraph_duplicate_detector import LangGraphDuplicateDetector
from src.application.ports import (
    SNIPPET_MAX_LENGTH,
    IncidentSemanticSearchPort,
    SimilarIncidentMatch,
    semantic_text,
    sort_matches,
    validate_search_arguments,
)
from src.application.services import CreateIncidentInput, IncidentService, creation_to_contract
from src.domain.models import ACTIVE_STATUSES
from src.domain.working_time_calculator import BOGOTA_TZ
from tests.doubles import FakeEmbeddings, InMemoryIncidentRepository, SequenceIdGenerator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 24, 9, 10, tzinfo=BOGOTA_TZ)
SEMANTIC_LOGGER = "incidentops.semantic"

# Paráfrasis: mismas ideas, casi ninguna palabra en común.
CORREO_TITULO = "Correos de pedido"
CORREO_A = "Los correos de confirmación de pedido no llegan a los clientes"
CORREO_B = "Los clientes no reciben el email que confirma su compra"
# Mismo sistema y vocabulario, causa raíz distinta.
REDIS_TITULO = "Redis de sesiones"
REDIS_MEMORIA = "Redis de sesiones con latencia alta: memoria llena y evictions masivas de claves"
REDIS_CONEXIONES = "Redis de sesiones con latencia alta: conexiones rechazadas por límite maxclients"
IMPRESORA = "La impresora del tercer piso no imprime"

ROOT_CAUSES: Mapping[str, str] = {
    CORREO_A: "smtp-cola-detenida",
    CORREO_B: "smtp-cola-detenida",
    REDIS_MEMORIA: "redis-memoria-agotada",
    REDIS_CONEXIONES: "redis-limite-conexiones",
    IMPRESORA: "hardware-impresora",
}


# ---------------------------------------------------------------------------
# Dobles sin red
# ---------------------------------------------------------------------------

_STOPWORDS = frozenset(
    "a al con de del el en es la las lo los no para por que se su sus un una y".split()
)
# Léxico de conceptos: sinónimos y flexiones → una sola dimensión.
_CONCEPTS: Mapping[str, str] = {
    "correo": "email", "correos": "email", "email": "email", "emails": "email", "mail": "email",
    "confirmación": "confirmar", "confirma": "confirmar", "confirmar": "confirmar",
    "pedido": "pedido", "pedidos": "pedido", "compra": "pedido", "compras": "pedido",
    "llegan": "recibir", "llega": "recibir", "reciben": "recibir", "recibe": "recibir",
    "cliente": "cliente", "clientes": "cliente",
}


def concept_vector(text: str) -> Counter:
    """Vector disperso: cada palabra útil suma 1 en su concepto (o en sí misma)."""
    words = re.findall(r"\w+", text.lower())
    return Counter(_CONCEPTS.get(word, word) for word in words if word not in _STOPWORDS)


def cosine(left: Mapping[str, float], right: Mapping[str, float]) -> float:
    dot = sum(value * right.get(key, 0.0) for key, value in left.items())
    norm = math.sqrt(sum(v * v for v in left.values())) * math.sqrt(sum(v * v for v in right.values()))
    return dot / norm if norm else 0.0


class CosineSemanticSearch:
    """Doble en memoria de `IncidentSemanticSearchPort` con similitud coseno en Python."""

    def __init__(self) -> None:
        self._rows: Dict[str, Tuple[str, str, str, str, Counter]] = {}
        self._lock = threading.Lock()
        self.index_calls = 0
        self.search_calls = 0

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        self.index_calls += 1
        vector = concept_vector(semantic_text(title, raw_text))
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
        query = concept_vector(query_text)
        with self._lock:
            rows = list(self._rows.items())
        matches = []
        for incident_id, (title, raw_text, component, status, vector) in rows:
            if incident_id == exclude_incident_id or (only_open and status not in ACTIVE_STATUSES):
                continue
            score = cosine(query, vector)
            if score >= min_similarity:
                matches.append(
                    SimilarIncidentMatch(
                        incident_id, title, component, status, round(score, 4), raw_text[:SNIPPET_MAX_LENGTH]
                    )
                )
        return sort_matches(matches)[:limit]


class FakeRootCauseLLM:
    """Verificador LLM determinista: confirma candidatos con la misma causa raíz (tabla fija)."""

    def __init__(self, *, raises: Optional[BaseException] = None, delay: float = 0.0) -> None:
        self._raises = raises
        self._delay = delay
        self.calls = 0
        self.received: List[List[SimilarIncidentMatch]] = []

    def verify(self, title: str, raw_text: str, candidates: Sequence[SimilarIncidentMatch]) -> Sequence[str]:
        self.calls += 1
        self.received.append(list(candidates))
        if self._delay:
            time.sleep(self._delay)
        if self._raises is not None:
            raise self._raises
        cause = ROOT_CAUSES.get(raw_text)
        return [c.incident_id for c in candidates if cause is not None and ROOT_CAUSES.get(c.snippet) == cause]


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch):
    """Sin claves ni red externa: cualquier conexión fuera de loopback falla la prueba."""
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def _check(address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"conexión de red no permitida en pruebas offline: {host!r}")

    def guarded_connect(self, address):
        _check(address)
        return original_connect(self, address)

    def guarded_connect_ex(self, address):
        _check(address)
        return original_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)


def _service(llm: Optional[FakeRootCauseLLM] = None, *, timeout: float = 10.0):
    repository = InMemoryIncidentRepository(classified_demo_incidents())
    store = CosineSemanticSearch()
    detector = LangGraphDuplicateDetector(repository, store, llm, llm_timeout_seconds=timeout)
    service = IncidentService(
        FixedClock(NOW),
        repository,
        SequenceIdGenerator([f"INC-0000W{n:03d}" for n in range(1, 20)]),
        detector,
        semantic_store=store,
    )
    return service, repository, store


def _create(service: IncidentService, incident_id: str, raw_text: str, title: str) -> Dict[str, Any]:
    return creation_to_contract(
        service.create_incident(CreateIncidentInput(title=title, raw_text=raw_text, incident_id=incident_id))
    )


def _ids(body: Dict[str, Any]) -> List[str]:
    return [match["incident_id"] for match in body["possible_duplicates"]]


def _strategies(caplog: pytest.LogCaptureFixture) -> List[str]:
    return [
        record.getMessage().split("strategy=")[1].split()[0]
        for record in caplog.records
        if record.name == SEMANTIC_LOGGER and "strategy=" in record.getMessage()
    ]


def test_dobles_cumplen_los_puertos():
    """El doble en memoria satisface el protocolo de puerto en tiempo de ejecución."""
    assert isinstance(CosineSemanticSearch(), IncidentSemanticSearchPort)


# ---------------------------------------------------------------------------
# 1. Fronteras hexagonales (Ruff)
# ---------------------------------------------------------------------------


def _ruff(*args: str, stdin: Optional[str] = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", *args],
        cwd=PROJECT_ROOT,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def test_ruff_src_sin_errores_de_fronteras():
    """
    When  se ejecuta `ruff check src/` con la configuración jerárquica del repositorio
    Then  termina con código 0 y sin violaciones TID251/TID252
    """
    result = _ruff("src/")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "TID251" not in result.stdout and "TID252" not in result.stdout


@pytest.mark.parametrize(
    ("filename", "source"),
    [
        ("src/domain/_sonda_week3.py", "import langgraph\n"),
        ("src/domain/_sonda_week3.py", "import sqlite3\n"),
        ("src/application/_sonda_week3.py", "from src.adapters.outbound import clock\n"),
        ("src/adapters/inbound/_sonda_week3.py", "import langgraph\n"),
    ],
)
def test_ruff_detecta_una_importacion_prohibida(filename: str, source: str):
    """
    Given un módulo ficticio (por stdin, sin tocar el disco) que cruza una frontera
    When  Ruff lo revisa como si viviera en esa capa
    Then  reporta TID251: las reglas de frontera están activas, no solo en verde
    """
    result = _ruff("--stdin-filename", filename, "-", stdin=source)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "TID251" in result.stdout, result.stdout


# ---------------------------------------------------------------------------
# 2. Duplicado parafraseado
# ---------------------------------------------------------------------------


def test_duplicado_parafraseado_inc_3101_vs_3102(caplog: pytest.LogCaptureFixture):
    """
    Given INC-3101 abierto: «los correos de confirmación de pedido no llegan»
    When  se registra INC-3102: «los clientes no reciben el email que confirma su compra»
    Then  possible_duplicates es exactamente [INC-3101] con similitud >= 0.50
    And   no es duplicado exacto (sin clave de grupo), semantic_search es "enabled"
    And   el LLM se consultó una vez y la estrategia fue llm_verified
    """
    caplog.set_level(logging.INFO, logger=SEMANTIC_LOGGER)
    llm = FakeRootCauseLLM()
    service, *_ = _service(llm)
    first = _create(service, "INC-3101", CORREO_A, CORREO_TITULO)

    body = _create(service, "INC-3102", CORREO_B, "Clientes sin email")

    assert first["duplicate_group_key"] is None and body["duplicate_group_key"] is None
    assert _ids(body) == ["INC-3101"]
    assert body["possible_duplicates"][0]["similarity_score"] >= 0.50
    assert body["is_duplicate"] is False and body["duplicate_of"] == []
    assert body["semantic_search"] == "enabled"
    assert llm.calls == 1
    assert _strategies(caplog)[-1] == "llm_verified"


def test_la_parafrasis_no_es_un_simple_solapamiento_de_palabras():
    """
    Given las dos redacciones de INC-3101 e INC-3102
    Then  una bolsa de palabras literal las deja bajo 0.50 y el léxico de conceptos sobre 0.50
    """
    lexical = FakeEmbeddings()
    left, right = (lexical.embed_query(semantic_text(t, x)) for t, x in
                   ((CORREO_TITULO, CORREO_A), ("Clientes sin email", CORREO_B)))
    literal = cosine(dict(enumerate(left)), dict(enumerate(right)))
    conceptual = cosine(concept_vector(CORREO_A), concept_vector(CORREO_B))

    assert literal < 0.50 <= conceptual, (literal, conceptual)


# ---------------------------------------------------------------------------
# 3. Falso positivo semántico (Redis)
# ---------------------------------------------------------------------------


def test_falso_positivo_redis_rechazado_por_el_llm(caplog: pytest.LogCaptureFixture):
    """
    Given INC-3201 abierto: Redis con latencia alta por memoria llena
    When  se registra INC-3202: Redis con latencia alta por conexiones rechazadas (maxclients)
    Then  la búsqueda lo propone al LLM con similitud alta (>= 0.50)
    And   el LLM responde que no comparten causa raíz: possible_duplicates es []
    And   semantic_search sigue "enabled" y la estrategia es llm_verified
    """
    caplog.set_level(logging.INFO, logger=SEMANTIC_LOGGER)
    llm = FakeRootCauseLLM()
    service, *_ = _service(llm)
    _create(service, "INC-3201", REDIS_MEMORIA, REDIS_TITULO)

    body = _create(service, "INC-3202", REDIS_CONEXIONES, REDIS_TITULO)

    assert llm.calls == 1
    candidates = llm.received[0]
    assert [c.incident_id for c in candidates] == ["INC-3201"]
    assert candidates[0].similarity_score >= 0.50
    assert body["possible_duplicates"] == []
    assert body["is_duplicate"] is False and body["duplicate_of"] == []
    assert body["semantic_search"] == "enabled"
    assert _strategies(caplog)[-1] == "llm_verified"


# ---------------------------------------------------------------------------
# 4. Atajo sin LLM y respaldo automático
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("previous", [None, (CORREO_A, CORREO_TITULO)], ids=["indice-vacio", "sin-parecidos"])
def test_cortocircuito_sin_candidatos_no_llama_al_llm(caplog: pytest.LogCaptureFixture, previous):
    """
    Given un índice vacío, o uno sin incidentes parecidos (todos bajo 0.50)
    When  se registra un reporte de impresora
    Then  possible_duplicates es [], semantic_search es "enabled" y el LLM no se llama
    And   la estrategia es semantic_short_circuit
    """
    caplog.set_level(logging.INFO, logger=SEMANTIC_LOGGER)
    llm = FakeRootCauseLLM()
    service, *_ = _service(llm)
    if previous is not None:
        _create(service, "INC-3101", previous[0], previous[1])

    body = _create(service, "INC-3301", IMPRESORA, "Impresora")

    assert body["possible_duplicates"] == [] and body["semantic_search"] == "enabled"
    assert llm.calls == 0
    assert set(_strategies(caplog)) == {"semantic_short_circuit"}


@pytest.mark.parametrize(
    ("llm", "timeout"),
    [
        (FakeRootCauseLLM(raises=RuntimeError(f"cuota agotada al leer «{CORREO_B}»")), 10.0),
        (FakeRootCauseLLM(delay=2.0), 0.2),
    ],
    ids=["excepcion", "tiempo-agotado"],
)
def test_respaldo_automatico_cuando_el_llm_falla(caplog: pytest.LogCaptureFixture, llm, timeout):
    """
    Given INC-3101 indexado y un LLM que lanza o tarda más que el límite
    When  se registra INC-3102 (candidato sobre el umbral)
    Then  el incidente se guarda con possible_duplicates [] y semantic_search "unavailable"
    And   la estrategia es heuristic_fallback, en menos de 1 s, sin texto del incidente en el log
    """
    caplog.set_level(logging.DEBUG)
    service, repository, _ = _service(llm, timeout=timeout)
    _create(service, "INC-3101", CORREO_A, CORREO_TITULO)

    started = time.perf_counter()
    body = _create(service, "INC-3102", CORREO_B, "Título reservado")
    elapsed = time.perf_counter() - started

    assert repository.get_incident("INC-3102") is not None
    assert body["possible_duplicates"] == [] and body["semantic_search"] == "unavailable"
    assert body["is_duplicate"] is False and body["duplicate_of"] == []
    assert llm.calls == 1
    assert elapsed < 1.0
    assert _strategies(caplog)[-1] == "heuristic_fallback"
    for secret in ("Título reservado", CORREO_B, "cuota agotada"):
        assert secret not in caplog.text


def test_respaldo_conserva_la_senal_exacta():
    """
    Given un LLM caído, un candidato semántico indexado (INC-3499) y el demo INC-2001 abierto
    When  se registra un reporte que es duplicado exacto por clave de INC-2001
    Then  duplicate_of sigue trayendo INC-2001 aunque la parte semántica caiga al respaldo
    """
    caida = "La pasarela de pagos está caída, ningún cliente puede pagar"
    llm = FakeRootCauseLLM(raises=RuntimeError("proveedor caído"))
    service, _, store = _service(llm)
    # Solo en el índice: no está en el repositorio, así que no es un duplicado por clave.
    store.index_incident("INC-3499", "Pagos", caida, "payment-gateway", "OPEN")

    body = _create(service, "INC-3402", caida, "Pagos")

    assert llm.calls == 1
    assert body["is_duplicate"] is True and "INC-2001" in body["duplicate_of"]
    assert body["possible_duplicates"] == [] and body["semantic_search"] == "unavailable"


# ---------------------------------------------------------------------------
# 5. Herramientas MCP invocadas directamente
# ---------------------------------------------------------------------------


def _call(server, name: str, arguments: Dict[str, Any]):
    return asyncio.run(server.call_tool(name, arguments))


def _structured(server, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    result = _call(server, name, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def _error_text(server, name: str, arguments: Dict[str, Any]) -> str:
    try:
        result = _call(server, name, arguments)
    except ToolError as exc:
        return str(exc)
    assert result.is_error, f"{name} debía fallar: {result.structured_content}"
    return " ".join(item.text for item in result.content if getattr(item, "type", "") == "text")


def test_mcp_create_incident_propone_el_duplicado_parafraseado():
    """
    Given el servidor MCP sobre un servicio con el detector LangGraph y el doble coseno
    When  se invoca create_incident para INC-3101 y luego para INC-3102
    Then  el segundo cuerpo trae possible_duplicates [INC-3101] y semantic_search "enabled"
    And   ambos quedan indexados una vez cada uno
    """
    llm = FakeRootCauseLLM()
    service, repository, store = _service(llm)
    server = create_mcp_server(lambda: service)

    first = _structured(server, "create_incident",
                        {"title": CORREO_TITULO, "raw_text": CORREO_A, "incident_id": "INC-3101"})
    second = _structured(server, "create_incident",
                         {"title": "Clientes sin email", "raw_text": CORREO_B, "incident_id": "INC-3102"})

    assert first["incident_id"] == "INC-3101" and first["status"] == "OPEN"
    assert first["possible_duplicates"] == [] and first["semantic_search"] == "enabled"
    assert _ids(second) == ["INC-3101"]
    assert set(second["possible_duplicates"][0]) == {"incident_id", "title", "component", "status", "similarity_score"}
    assert second["semantic_search"] == "enabled" and second["is_duplicate"] is False
    assert repository.get_incident("INC-3102") is not None
    assert store.index_calls == 2 and llm.calls == 1


def test_mcp_search_similar_incidents_encuentra_ambas_redacciones():
    """
    Given INC-3101 e INC-3102 registrados por create_incident y un Redis sin relación
    When  se invoca search_similar_incidents con una tercera paráfrasis
    Then  devuelve solo los dos incidentes de correo, ordenados por similitud y luego por id
    And   cada coincidencia trae los siete campos y un snippet de <= 160 caracteres
    And   la herramienta no indexa ni llama al LLM
    """
    llm = FakeRootCauseLLM()
    service, _, store = _service(llm)
    server = create_mcp_server(lambda: service)
    for incident_id, text, title in (("INC-3101", CORREO_A, CORREO_TITULO),
                                     ("INC-3102", CORREO_B, "Clientes sin email"),
                                     ("INC-3201", REDIS_MEMORIA, REDIS_TITULO)):
        _structured(server, "create_incident", {"title": title, "raw_text": text, "incident_id": incident_id})
    index_calls, llm_calls = store.index_calls, llm.calls

    body = _structured(server, "search_similar_incidents",
                       {"query": "el cliente no recibe el correo del pedido", "limit": 5})

    assert body["query_limit"] == 5 and body["only_open"] is True
    ids = [match["incident_id"] for match in body["matches"]]
    assert sorted(ids) == ["INC-3101", "INC-3102"] and body["total"] == 2
    scores = [match["similarity_score"] for match in body["matches"]]
    assert scores == sorted(scores, reverse=True) and min(scores) >= 0.50
    for match in body["matches"]:
        assert set(match) == {"incident_id", "title", "component", "status", "similarity_score", "snippet",
                              "untrusted_content_warning"}
        assert len(match["snippet"]) <= 160 and match["status"] == "OPEN"
    assert store.index_calls == index_calls and llm.calls == llm_calls


def test_mcp_search_similar_incidents_errores():
    """
    When  se invoca search_similar_incidents con query en blanco, o en un servicio sin almacén
    Then  falla con error [invalid_payload] query o error [semantic_search_disabled]
    """
    service, _, store = _service(FakeRootCauseLLM())
    blank = _error_text(create_mcp_server(lambda: service), "search_similar_incidents", {"query": "   "})
    plain = IncidentService(FixedClock(NOW), InMemoryIncidentRepository(classified_demo_incidents()))
    disabled = _error_text(create_mcp_server(lambda: plain), "search_similar_incidents", {"query": CORREO_A})

    assert "error [invalid_payload] query:" in blank, blank
    assert store.search_calls == 0
    assert "error [semantic_search_disabled]" in disabled, disabled
