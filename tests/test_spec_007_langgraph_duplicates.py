"""Aceptación de la spec 007 — Verificación de posibles duplicados con LangGraph.

Bloques:
1. Historia 1 — El LLM descarta falsos positivos (E1–E4).
2. Historia 2 — Atajo y respaldo (E5–E9).
3. Historia 3 — Indexación desde el servicio (E10–E12).
4. Historia 4 — Herramienta MCP `search_similar_incidents` (E13–E16).
5. Historia 5 — Composición por entorno (E17–E18).
6. Requisitos sin escenario (FR-008, FR-012 con PostgreSQL).

Todo corre sin red ni clave de Gemini: el puerto semántico es `InMemorySemanticSearch`
(o un doble que falla) y el LLM es `FakeVerifier`, inyectado en el detector.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from typer.testing import CliRunner

from src.adapters.inbound.api.app import create_app
from src.adapters.inbound.cli import create_cli
from src.adapters.inbound.mcp_server import create_mcp_server
from src.adapters.outbound.clock import FixedClock
from src.adapters.outbound.demo_incidents import classified_demo_incidents
from src.adapters.outbound.heuristic_duplicate_detector import HeuristicDuplicateDetector
from src.adapters.outbound.langgraph_duplicate_detector import LangGraphDuplicateDetector
from src.application.ports import DuplicateDetectorPort, SimilarIncidentMatch
from src.application.services import CreateIncidentInput, IncidentService, creation_to_contract
from src.domain.working_time_calculator import BOGOTA_TZ
from tests.doubles import (
    FailingSemanticSearch,
    FakeEmbeddings,
    InMemoryIncidentRepository,
    InMemorySemanticSearch,
    SequenceIdGenerator,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 24, 9, 10, tzinfo=BOGOTA_TZ)
INCIDENTS_PATH = "/api/v1/incidents"

COBRO_TITULO = "Cobros"
COBRO_A = "el checkout no cobra a los clientes"
COBRO_B = "el checkout no cobra a ningún cliente"
COBRO_C = "el checkout no cobra a los clientes desde ayer"
CAIDA_PAGOS = "La pasarela de pagos está caída, ningún cliente puede pagar"
IMPRESORA = "La impresora del tercer piso no imprime"
LOGIN = "Error 500 en login de usuarios"
UNREACHABLE_DSN = "postgresql://incidentops:secreto@127.0.0.1:1/incidentops"
SEMANTIC_LOGGER = "incidentops.semantic"


class FakeVerifier:
    """Doble del verificador LLM (spec 007 «Escenarios»): sin red, programable y con conteo."""

    def __init__(
        self,
        confirm: Iterable[str] = (),
        *,
        confirm_all: bool = False,
        returns: Optional[Sequence[str]] = None,
        raises: Optional[BaseException] = None,
        delay: float = 0.0,
    ) -> None:
        self._confirm = set(confirm)
        self._confirm_all = confirm_all
        self._returns = returns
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
        if self._returns is not None:
            return list(self._returns)
        return [c.incident_id for c in candidates if self._confirm_all or c.incident_id in self._confirm]


def _service(
    verifier: Optional[FakeVerifier] = None,
    semantic=None,
    repository: Optional[InMemoryIncidentRepository] = None,
    *,
    timeout: float = 10.0,
    api_key: Optional[str] = None,
):
    repo = repository if repository is not None else InMemoryIncidentRepository(classified_demo_incidents())
    store = semantic if semantic is not None else InMemorySemanticSearch()
    detector = LangGraphDuplicateDetector(repo, store, verifier, api_key=api_key, llm_timeout_seconds=timeout)
    service = IncidentService(
        FixedClock(NOW),
        repo,
        SequenceIdGenerator([f"INC-0000L{n:03d}" for n in range(1, 20)]),
        detector,
        semantic_store=store,
    )
    return service, repo, store, detector


def _create(service: IncidentService, incident_id: str, raw_text: str, title: str = COBRO_TITULO) -> Dict[str, Any]:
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


# ---------------------------------------------------------------------------
# Historia 1 — El LLM descarta falsos positivos
# ---------------------------------------------------------------------------


def test_bdd_e1_candidato_confirmado_se_propone(caplog: pytest.LogCaptureFixture):
    """
    Given un incidente activo INC-LG-1 y un verificador que lo confirma
    When  se registra INC-LG-2 con una redacción distinta del mismo problema
    Then  possible_duplicates es exactamente [INC-LG-1] con similitud >= 0.50
    And   semantic_search es "enabled", is_duplicate es false y el LLM se llamó una vez
    """
    caplog.set_level(logging.INFO, logger=SEMANTIC_LOGGER)
    verifier = FakeVerifier({"INC-LG-1"})
    service, *_ = _service(verifier)
    _create(service, "INC-LG-1", COBRO_A)

    body = _create(service, "INC-LG-2", COBRO_B)

    assert _ids(body) == ["INC-LG-1"]
    assert body["possible_duplicates"][0]["similarity_score"] >= 0.50
    assert set(body["possible_duplicates"][0]) == {"incident_id", "title", "component", "status", "similarity_score"}
    assert body["semantic_search"] == "enabled"
    assert body["is_duplicate"] is False and body["duplicate_of"] == []
    assert verifier.calls == 1
    assert _strategies(caplog)[-1] == "llm_verified"


def test_bdd_e2_falso_positivo_se_descarta():
    """
    Given dos incidentes activos sobre el umbral y un verificador que solo confirma INC-LG-3
    When  se registra el nuevo reporte
    Then  possible_duplicates contiene INC-LG-3 y no INC-LG-4
    """
    verifier = FakeVerifier({"INC-LG-3"})
    service, *_ = _service(verifier)
    _create(service, "INC-LG-3", COBRO_A)
    _create(service, "INC-LG-4", COBRO_C)

    body = _create(service, "INC-LG-NEW", COBRO_B)

    assert {match.incident_id for match in verifier.received[-1]} == {"INC-LG-3", "INC-LG-4"}
    assert _ids(body) == ["INC-LG-3"]
    assert body["semantic_search"] == "enabled"


def test_bdd_e2_orden_de_los_confirmados():
    """Entre los confirmados se conserva el orden de spec 006 FR-003."""
    verifier = FakeVerifier(confirm_all=True)
    service, *_ = _service(verifier)
    _create(service, "INC-LG-3", COBRO_A)
    _create(service, "INC-LG-4", COBRO_C)

    body = _create(service, "INC-LG-NEW", COBRO_B)

    scores = [match["similarity_score"] for match in body["possible_duplicates"]]
    assert len(scores) == 2 and scores == sorted(scores, reverse=True)


def test_bdd_e3_llm_no_inventa_ids():
    """
    Given un verificador que devuelve ids ajenos, el propio id y ids de duplicate_of
    When  se registra el reporte
    Then  ninguno aparece en possible_duplicates
    And   duplicate_of es el mismo que calcula find_open_duplicates
    """
    repository = InMemoryIncidentRepository(classified_demo_incidents())
    semantic = InMemorySemanticSearch()
    verifier = FakeVerifier(returns=["INC-NOPE", "INC-LG-6", "INC-LG-5", "INC-2001", "INC-LG-9"])
    service, *_ = _service(verifier, semantic, repository)
    _create(service, "INC-LG-5", CAIDA_PAGOS, title="Pagos")
    # Solo en el índice semántico, sin clave de grupo: es el único candidato posible.
    semantic.index_incident("INC-LG-9", "Pagos", CAIDA_PAGOS + " desde esta mañana", "payment-gateway", "OPEN")

    body = _create(service, "INC-LG-6", CAIDA_PAGOS, title="Pagos")

    expected_exact = [
        item.incident_id
        for item in repository.find_open_duplicates(body["duplicate_group_key"], "INC-LG-6")
    ]
    assert body["duplicate_of"] == expected_exact
    assert {"INC-2001", "INC-LG-5"} <= set(body["duplicate_of"])
    # Los duplicados exactos no llegan al LLM.
    assert [match.incident_id for match in verifier.received[-1]] == ["INC-LG-9"]
    assert _ids(body) == ["INC-LG-9"]


def test_bdd_e4_senal_exacta_independiente():
    """
    Given INC-2001 activo con la misma clave y un verificador que rechaza todo
    When  se registra el reporte
    Then  is_duplicate es true y duplicate_of contiene INC-2001
    """
    semantic = InMemorySemanticSearch()
    verifier = FakeVerifier()
    service, *_ = _service(verifier, semantic)
    semantic.index_incident("INC-LG-X", "Pagos", CAIDA_PAGOS, "payment-gateway", "OPEN")

    body = _create(service, "INC-LG-7", CAIDA_PAGOS, title="Pagos")

    assert verifier.calls == 1
    assert body["is_duplicate"] is True and "INC-2001" in body["duplicate_of"]
    assert body["possible_duplicates"] == [] and body["semantic_search"] == "enabled"


# ---------------------------------------------------------------------------
# Historia 2 — Atajo y respaldo
# ---------------------------------------------------------------------------


def test_bdd_e5_sin_candidatos_sin_llm(caplog: pytest.LogCaptureFixture):
    """
    Given un índice sin incidentes parecidos (todos bajo 0.50)
    When  se registra el reporte
    Then  possible_duplicates es [] y semantic_search "enabled", con 0 llamadas al LLM
    And   duplicate_of conserva los duplicados por clave
    """
    caplog.set_level(logging.INFO, logger=SEMANTIC_LOGGER)
    verifier = FakeVerifier(confirm_all=True)
    service, *_ = _service(verifier)
    _create(service, "INC-LG-8", IMPRESORA, title="Impresora")

    body = _create(service, "INC-LG-9", LOGIN, title="Acceso")
    exact = _create(service, "INC-LG-10", CAIDA_PAGOS, title="Pagos")

    assert body["possible_duplicates"] == [] and body["semantic_search"] == "enabled"
    assert exact["is_duplicate"] is True and "INC-2001" in exact["duplicate_of"]
    assert exact["semantic_search"] == "enabled"
    assert verifier.calls == 0
    assert set(_strategies(caplog)) == {"semantic_short_circuit"}


def _assert_fallback(body: Dict[str, Any]) -> None:
    assert body["is_duplicate"] is True and "INC-2001" in body["duplicate_of"]
    assert body["possible_duplicates"] == [] and body["semantic_search"] == "unavailable"


def test_bdd_e6_fallo_vectorial_respaldo(caplog: pytest.LogCaptureFixture):
    """
    Given un puerto semántico que falla al buscar
    When  se registra un duplicado exacto de INC-2001
    Then  el incidente queda guardado, con la respuesta del respaldo y 0 llamadas al LLM
    """
    caplog.set_level(logging.INFO, logger=SEMANTIC_LOGGER)
    verifier = FakeVerifier(confirm_all=True)
    service, repository, *_ = _service(verifier, FailingSemanticSearch("search"))

    body = _create(service, "INC-LG-F1", CAIDA_PAGOS, title="Pagos")

    assert repository.get_incident("INC-LG-F1") is not None
    _assert_fallback(body)
    assert verifier.calls == 0
    assert _strategies(caplog) == ["heuristic_fallback"]


def test_bdd_e7_excepcion_llm_respaldo(caplog: pytest.LogCaptureFixture):
    """
    Given candidatos sobre el umbral y un verificador que lanza con texto del incidente
    When  se registra el reporte
    Then  la respuesta es la del respaldo y el log solo nombra el tipo de la excepción
    """
    caplog.set_level(logging.DEBUG)
    semantic = InMemorySemanticSearch()
    verifier = FakeVerifier(raises=RuntimeError(f"fallo con {CAIDA_PAGOS} y clave secreta"))
    service, *_ = _service(verifier, semantic)
    semantic.index_incident("INC-LG-X", "Pagos", CAIDA_PAGOS, "payment-gateway", "OPEN")

    body = _create(service, "INC-LG-F2", CAIDA_PAGOS, title="Título reservado")

    assert verifier.calls == 1
    _assert_fallback(body)
    for secret in ("Título reservado", CAIDA_PAGOS, "clave secreta"):
        assert secret not in caplog.text
    assert "RuntimeError" in caplog.text
    assert _strategies(caplog) == ["heuristic_fallback"]


def test_bdd_e8_timeout_llm_respaldo():
    """
    Given un verificador que tarda más que el límite (0.2 s)
    When  se registra el reporte
    Then  la creación termina en menos de 1 s con la respuesta del respaldo
    """
    semantic = InMemorySemanticSearch()
    verifier = FakeVerifier(confirm_all=True, delay=2.0)
    service, *_ = _service(verifier, semantic, timeout=0.2)
    semantic.index_incident("INC-LG-X", "Pagos", CAIDA_PAGOS, "payment-gateway", "OPEN")

    started = time.perf_counter()
    body = _create(service, "INC-LG-F3", CAIDA_PAGOS, title="Pagos")
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0
    _assert_fallback(body)


def test_bdd_e9_sin_clave_respaldo():
    """
    Given un detector sin verificador inyectado y con api_key vacía
    When  se registra un reporte con candidatos
    Then  la respuesta es la del respaldo y no se construye ningún cliente del LLM
    """
    semantic = InMemorySemanticSearch()
    service, _, _, detector = _service(None, semantic, api_key="   ")
    semantic.index_incident("INC-LG-X", "Pagos", CAIDA_PAGOS, "payment-gateway", "OPEN")

    body = _create(service, "INC-LG-F4", CAIDA_PAGOS, title="Pagos")

    _assert_fallback(body)
    assert detector._verifier is None


# ---------------------------------------------------------------------------
# Historia 3 — Indexación desde el servicio
# ---------------------------------------------------------------------------


def test_bdd_e10_servicio_indexa_una_vez():
    """
    Given un servicio con semantic_store y el detector LangGraph
    When  se registran dos reportes parecidos seguidos
    Then  el segundo ve al primero como candidato y cada creación indexa una vez
    """
    verifier = FakeVerifier(confirm_all=True)
    service, _, semantic, _ = _service(verifier)

    _create(service, "INC-LG-I1", COBRO_A)
    body = _create(service, "INC-LG-I2", COBRO_B)

    assert _ids(body) == ["INC-LG-I1"]
    assert semantic.index_calls == 2


def test_bdd_e11_fallo_al_indexar_no_aborta(caplog: pytest.LogCaptureFixture):
    """
    Given un semantic_store que falla al indexar
    When  se registra un incidente por HTTP y por CLI
    Then  el incidente queda guardado con 201 / exit 0
    And   hay un WARNING con solo el incident_id y el tipo de la excepción
    """
    caplog.set_level(logging.DEBUG)
    http_service, http_repo, *_ = _service(FakeVerifier(), FailingSemanticSearch("index"))
    cli_service, cli_repo, *_ = _service(FakeVerifier(), FailingSemanticSearch("index"))

    response = TestClient(create_app(http_service)).post(
        INCIDENTS_PATH, json={"title": "Título reservado", "raw_text": COBRO_A, "incident_id": "INC-LG-W1"}
    )
    cli = CliRunner().invoke(
        create_cli(lambda now: cli_service),
        ["create", "--title", "Título reservado", "--raw-text", COBRO_A, "--incident-id", "INC-LG-W2"],
    )

    assert response.status_code == 201
    assert cli.exit_code == 0, cli.output
    assert http_repo.get_incident("INC-LG-W1") is not None
    assert cli_repo.get_incident("INC-LG-W2") is not None
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == SEMANTIC_LOGGER and record.levelno == logging.WARNING and "indexar" in record.getMessage()
    ]
    assert len(warnings) == 2
    assert all("SemanticSearchUnavailableError" in message for message in warnings)
    for secret in ("Título reservado", COBRO_A, "texto secreto"):
        assert secret not in caplog.text


def test_bdd_e12_compatibilidad_semana_2():
    """
    Given IncidentService(clock, repository, id_generator) sin argumentos nuevos
    When  se registra un incidente
    Then  el cuerpo es el de spec 003 + spec 006 y no se indexa nada
    """
    def body_with(detector_factory) -> Dict[str, Any]:
        repository = InMemoryIncidentRepository(classified_demo_incidents())
        arguments = [FixedClock(NOW), repository, SequenceIdGenerator(["INC-0000C001"])]
        if detector_factory is not None:
            arguments.append(detector_factory(repository))
        service = IncidentService(*arguments)
        return _create(service, "INC-LG-C1", CAIDA_PAGOS, title="Pagos")

    plain = body_with(None)
    heuristic = body_with(HeuristicDuplicateDetector)

    assert plain == heuristic
    assert json.dumps(plain, sort_keys=True) == json.dumps(heuristic, sort_keys=True)
    assert plain["possible_duplicates"] == [] and plain["semantic_search"] == "disabled"
    assert plain["is_duplicate"] is True and "INC-2001" in plain["duplicate_of"]


# ---------------------------------------------------------------------------
# Historia 4 — Herramienta MCP search_similar_incidents
# ---------------------------------------------------------------------------


LONG_TEXT = COBRO_A + " " + "x" * 200


def _search_server(semantic=None):
    store = semantic if semantic is not None else InMemorySemanticSearch()
    repository = InMemoryIncidentRepository(classified_demo_incidents())
    service = IncidentService(
        FixedClock(NOW),
        repository,
        SequenceIdGenerator(["INC-0000M001"]),
        HeuristicDuplicateDetector(repository),
        semantic_store=store,
    )
    return create_mcp_server(lambda: service), store


def _call(server, name: str, arguments: Dict[str, Any]):
    return asyncio.run(server.call_tool(name, arguments))


def _error_text(server, name: str, arguments: Dict[str, Any]) -> str:
    try:
        result = _call(server, name, arguments)
    except ToolError as exc:
        return str(exc)
    assert result.is_error, f"{name} debía fallar: {result.structured_content}"
    return " ".join(item.text for item in result.content if getattr(item, "type", "") == "text")


def test_bdd_e13_herramienta_con_snippet():
    """
    Given dos incidentes indexados parecidos a la consulta, uno activo y uno resuelto
    When  se invoca search_similar_incidents con only_open=True
    Then  el resultado trae solo el activo, con los siete campos y snippet de <= 160 caracteres
    """
    server, store = _search_server()
    store.index_incident("INC-S1", COBRO_TITULO, LONG_TEXT, "payment-gateway", "OPEN")
    store.index_incident("INC-S2", COBRO_TITULO, COBRO_A, "payment-gateway", "RESOLVED")

    result = _call(server, "search_similar_incidents", {"query": COBRO_B, "limit": 5, "only_open": True})
    everything = _call(server, "search_similar_incidents", {"query": COBRO_B, "only_open": False})

    assert not result.is_error, result.content
    body = result.structured_content
    assert body["query_limit"] == 5 and body["only_open"] is True and body["total"] == 1
    match = body["matches"][0]
    assert set(match) == {"incident_id", "title", "component", "status", "similarity_score", "snippet",
                          "untrusted_content_warning"}
    assert match["incident_id"] == "INC-S1" and match["status"] == "OPEN"
    assert match["similarity_score"] >= 0.50
    assert match["snippet"] == LONG_TEXT[:160] and len(match["snippet"]) == 160
    assert {item["incident_id"] for item in everything.structured_content["matches"]} == {"INC-S1", "INC-S2"}


@pytest.mark.parametrize(
    ("arguments", "field"),
    [
        ({"query": "   "}, "query"),
        ({"query": ""}, "query"),
        ({"query": "texto", "limit": 0}, "limit"),
        ({"query": "texto", "limit": -1}, "limit"),
        ({"query": "texto", "limit": 51}, "limit"),
    ],
)
def test_bdd_e14_entradas_invalidas(arguments: Dict[str, Any], field: str):
    """
    When  se invoca con query vacía o en blanco, o con limit fuera de 1..50
    Then  falla con error [invalid_payload] <campo> y el puerto no se llama
    """
    server, store = _search_server()

    message = _error_text(server, "search_similar_incidents", arguments)

    assert f"error [invalid_payload] {field}:" in message, message
    assert store.search_calls == 0


def test_bdd_e15_sin_almacen_vectorial():
    """
    Given un servicio sin semantic_store, o con uno caído
    When  se invoca la herramienta con una consulta válida
    Then  falla con semantic_search_disabled o semantic_search_unavailable
    """
    repository = InMemoryIncidentRepository(classified_demo_incidents())
    plain = IncidentService(FixedClock(NOW), repository, SequenceIdGenerator(["INC-0000M002"]))
    disabled = _error_text(create_mcp_server(lambda: plain), "search_similar_incidents", {"query": COBRO_A})
    down_server, _ = _search_server(FailingSemanticSearch("search"))
    unavailable = _error_text(down_server, "search_similar_incidents", {"query": COBRO_A})

    assert "error [semantic_search_disabled]" in disabled, disabled
    assert "error [semantic_search_unavailable]" in unavailable, unavailable
    assert "texto secreto" not in unavailable


def test_bdd_e16_herramienta_descrita():
    """
    Given la lista de herramientas del servidor
    Then  hay seis, search_similar_incidents la última, descrita por completo y de solo lectura
    """
    server, _ = _search_server()
    tools = asyncio.run(server.list_tools())

    assert len(tools) == 6 and tools[-1].name == "search_similar_incidents"
    tool = tools[-1]
    description = tool.description or ""
    for section in ("Funcionamiento y efectos", "Args", "Returns", "Errors"):
        assert section in description, section
    for term in ("coseno", "0.50", "query", "limit", "only_open", "invalid_payload",
                 "semantic_search_disabled", "semantic_search_unavailable"):
        assert term in description, term
    for field in ("incident_id", "title", "component", "status", "similarity_score", "snippet",
                  "untrusted_content_warning"):
        assert field in description, field
    assert tool.annotations.read_only_hint is True and tool.annotations.idempotent_hint is True
    assert "result" not in (tool.output_schema or {}).get("required", [])


# ---------------------------------------------------------------------------
# Historia 5 — Composición por entorno
# ---------------------------------------------------------------------------


def _run_script(script: str, env_overrides: Dict[str, str]) -> str:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"DATABASE_URL", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_EMBEDDING_MODEL"}
    }
    env.update(env_overrides)
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


_COMPOSITION_SCRIPT = (
    "import sys\n"
    "from src.adapters.outbound.factory import create_incident_service\n"
    "service = create_incident_service(require_health=False)\n"
    "loaded = [m for m in ('langgraph', 'langchain_core', 'langchain_google_genai', 'pgvector') if m in sys.modules]\n"
    "store = type(service._semantic_store).__name__ if service._semantic_store is not None else 'None'\n"
    "print(type(service._repository).__name__, store, type(service._duplicate_detector).__name__,"
    " ','.join(loaded) or 'ninguno')\n"
)


def test_bdd_e17_composicion_langgraph():
    """
    Given DATABASE_URL postgresql:// (inalcanzable) y GEMINI_API_KEY no vacía
    When  se llama a create_incident_service(require_health=False)
    Then  se componen PostgreSQL, pgvector y LangGraph sin abrir red
    """
    output = _run_script(
        _COMPOSITION_SCRIPT, {"DATABASE_URL": UNREACHABLE_DSN, "GEMINI_API_KEY": "clave-de-prueba"}
    )

    repository, store, detector, _ = output.split(" ")
    assert (repository, store, detector) == (
        "PostgresIncidentRepository",
        "PgVectorIncidentSemanticStore",
        "LangGraphDuplicateDetector",
    )
    assert "secreto" not in output and "clave" not in output


@pytest.mark.parametrize(
    ("env", "repository"),
    [
        ({}, "SQLiteIncidentRepository"),
        ({"GEMINI_API_KEY": "clave-de-prueba"}, "SQLiteIncidentRepository"),
        ({"DATABASE_URL": UNREACHABLE_DSN, "GEMINI_API_KEY": "   "}, "PostgresIncidentRepository"),
    ],
    ids=["sqlite", "sqlite-con-clave", "postgres-sin-clave"],
)
def test_bdd_e18_composicion_respaldo(env: Dict[str, str], repository: str):
    """
    Given SQLite, o PostgreSQL con GEMINI_API_KEY vacía
    When  se llama a create_incident_service()
    Then  el detector es HeuristicDuplicateDetector, sin semantic_store
    And   el proceso no importó langgraph, langchain_* ni pgvector
    """
    output = _run_script(_COMPOSITION_SCRIPT, env)

    assert output == f"{repository} None HeuristicDuplicateDetector ninguno"


# ---------------------------------------------------------------------------
# Requisitos sin escenario
# ---------------------------------------------------------------------------


def test_fr008_heuristico_conforme_al_puerto():
    repository = InMemoryIncidentRepository(classified_demo_incidents())
    heuristic = HeuristicDuplicateDetector(repository)
    detector = LangGraphDuplicateDetector(repository, InMemorySemanticSearch(), FakeVerifier())

    assert isinstance(heuristic, DuplicateDetectorPort)
    assert isinstance(detector, DuplicateDetectorPort)
    keyed = heuristic.detect_open_duplicates("INC-NEW", "t", "x", "payment-availability")
    keyless = heuristic.detect_open_duplicates("INC-NEW", "t", "x", None)
    assert "INC-2001" in keyed.duplicate_of and keyed.semantic_search == "disabled"
    assert keyless.duplicate_of == () and keyless.possible_duplicates == ()


PGVECTOR_ENV = "INCIDENTOPS_TEST_PGVECTOR_URL"
PG_ENV = "INCIDENTOPS_TEST_POSTGRES_URL"


@pytest.mark.postgres
def test_fr012_snippet_paridad_postgres():
    """El snippet de PostgreSQL (`left(raw_text, 160)`) coincide con el del doble."""
    url = os.environ.get(PGVECTOR_ENV) or os.environ.get(PG_ENV)
    if not url:
        pytest.skip(f"Define {PGVECTOR_ENV} o {PG_ENV} con una base desechable con pgvector.")
    from src.adapters.outbound.pgvector_semantic_store import PgVectorIncidentSemanticStore

    store = PgVectorIncidentSemanticStore(url, FakeEmbeddings())
    double = InMemorySemanticSearch(FakeEmbeddings())
    accented = COBRO_B + " " + "ñandú " * 40
    corpus = [
        ("INC-SN1", COBRO_TITULO, LONG_TEXT, "payment-gateway", "OPEN"),
        ("INC-SN2", COBRO_TITULO, accented, "payment-gateway", "OPEN"),
        ("INC-SN3", COBRO_TITULO, COBRO_A, "payment-gateway", "OPEN"),
    ]
    try:
        for row in corpus:
            store.index_incident(*row)
            double.index_incident(*row)

        left = store.search_similar(COBRO_A, limit=10, min_similarity=-1.0)
        right = double.search_similar(COBRO_A, limit=10, min_similarity=-1.0)
    finally:
        import psycopg

        with psycopg.connect(url, autocommit=True) as connection:
            connection.execute("DELETE FROM incident_embeddings WHERE incident_id LIKE 'INC-SN%%'")
        store.close()

    left = [match for match in left if match.incident_id.startswith("INC-SN")]
    right = [match for match in right if match.incident_id.startswith("INC-SN")]
    assert [(m.incident_id, m.snippet) for m in left] == [(m.incident_id, m.snippet) for m in right]
    assert all(len(match.snippet) <= 160 for match in left)
