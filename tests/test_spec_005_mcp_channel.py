"""Aceptación de la spec 005 — Canal MCP para asistentes LLM.

Cada escenario E1–E12 de `specs/005-mcp-inbound-channel/spec.md` tiene una función
`test_bdd_eN_*` con su Given/When/Then; las funciones `test_fr…`/`test_rnf…` cubren
requisitos sin escenario. Verifican que el tercer canal:
1. delega en `IncidentService` y devuelve el mismo JSON que el CLI (paridad, Art. 2.7);
2. traduce las excepciones del caso de uso a `ToolError` con el formato del CLI;
3. nunca escribe en stdout (canal JSON-RPC) y no registra títulos ni texto crudo;
4. documenta cada herramienta con docstrings completos para el cliente LLM.

Las llamadas van en proceso con `MCPServer.call_tool()` sobre dobles en memoria
(Art. III.6); solo la última batería arranca un subproceso stdio real.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from typer.testing import CliRunner

from src.adapters.inbound.cli import create_cli
from src.adapters.inbound.mcp_server import UNTRUSTED_CONTENT_WARNING, create_mcp_server
from src.adapters.outbound.demo_incidents import classified_demo_incidents
from src.application.ports import StoreUnavailableError
from src.application.services import IncidentService
from src.domain.models import Incident
from src.main import build_service
from tests.doubles import (
    FailingIncidentRepository,
    InMemoryIncidentRepository,
    SequenceIdGenerator,
    ToggleHealthRepository,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MCP_SOURCE = PROJECT_ROOT / "src" / "adapters" / "inbound" / "mcp_server.py"
# Instante de referencia de la demo (AGENTS.md).
DEMO_NOW = datetime(2026, 11, 24, 9, 0)
TOOLS = (
    "triage_incident",
    "create_incident",
    "get_active_incidents_summary",
    "evaluate_incident_sla",
    "check_health",
    # Sexta herramienta: enmienda de spec 007 FR-013.
    "search_similar_incidents",
)
READ_ONLY_TOOLS = {
    "triage_incident",
    "get_active_incidents_summary",
    "evaluate_incident_sla",
    "check_health",
    "search_similar_incidents",
}


class UnavailableOnReadRepository(InMemoryIncidentRepository):
    """Doble que pierde la conexión al leer, como el adaptador PostgreSQL (spec 004)."""

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        raise StoreUnavailableError()

    def list_active_incidents(self, component: Optional[str] = None) -> Sequence[Incident]:
        raise StoreUnavailableError()


def _demo_repository() -> InMemoryIncidentRepository:
    return InMemoryIncidentRepository(classified_demo_incidents())


def _service(repository=None, ids=("INC-0000A001", "INC-0000A002")) -> IncidentService:
    return build_service(
        DEMO_NOW,
        repository=repository if repository is not None else _demo_repository(),
        id_generator=SequenceIdGenerator(ids),
    )


def _server(repository=None):
    service = _service(repository)
    return create_mcp_server(lambda: service)


def _call(server, name: str, arguments: Dict[str, Any]):
    return asyncio.run(server.call_tool(name, arguments))


def _ok(server, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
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


def _cli_json(args: Sequence[str]) -> Dict[str, Any]:
    """Ejecuta el CLI sobre un almacén de demo propio y devuelve su `--format json`."""
    repository = _demo_repository()
    cli = create_cli(lambda now: build_service(now or DEMO_NOW, repository=repository))
    outcome = CliRunner().invoke(cli, [*args, "--format", "json"])
    assert outcome.exit_code == 0, outcome.output
    return json.loads(outcome.stdout)


# --- 1. Paridad con el CLI -----------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "arguments", "cli_args"),
    [
        pytest.param(
            "triage_incident",
            {"incident_id": "INC-X", "raw_text": "Caída total del checkout de pagos, urgente"},
            ["triage", "--raw-text", "Caída total del checkout de pagos, urgente", "--now", DEMO_NOW.isoformat()],
            id="triage",
        ),
        pytest.param(
            "get_active_incidents_summary",
            {"reference_time": "2026-11-24T09:00:00"},
            ["summary", "--reference-time", "2026-11-24T09:00:00"],
            id="summary",
        ),
        pytest.param(
            "get_active_incidents_summary",
            {"component": " Payment-Gateway ", "reference_time": "2026-11-24T14:00:00Z"},
            ["summary", "--component", " Payment-Gateway ", "--reference-time", "2026-11-24T14:00:00Z"],
            id="summary-filtro-utc",
        ),
        pytest.param(
            "evaluate_incident_sla",
            {"incident_id": "INC-2001", "reference_time": "2026-11-24T09:00:00"},
            ["sla", "INC-2001", "--reference-time", "2026-11-24T09:00:00"],
            id="sla",
        ),
        pytest.param(
            "create_incident",
            {
                "title": "Pagos caídos",
                "raw_text": "Caída total del gateway de pagos",
                "incident_id": "INC-PAR-1",
                "created_at": "2026-11-24T08:30:00",
            },
            [
                "create", "--title", "Pagos caídos", "--raw-text", "Caída total del gateway de pagos",
                "--incident-id", "INC-PAR-1", "--created-at", "2026-11-24T08:30:00",
            ],
            id="create",
        ),
        pytest.param("check_health", {}, ["health"], id="health"),
    ],
)
def test_bdd_e1_mismo_cuerpo_que_la_terminal(tool, arguments, cli_args):
    """
    Given dos almacenes de demostración idénticos y el instante de referencia
          `2026-11-24T09:00:00`
    When  el asistente invoca una herramienta y la terminal ejecuta el subcomando
          equivalente con `--format json`
    Then  el resultado estructurado de la herramienta es idéntico al cuerpo JSON de la
          terminal
    And   el texto de la respuesta es ese mismo JSON
    And   el resumen lleva además `untrusted_content_warning`, exclusivo de este canal
    """
    result = _call(_server(), tool, arguments)

    expected = _cli_json(cli_args)
    if tool == "get_active_incidents_summary":
        expected["untrusted_content_warning"] = UNTRUSTED_CONTENT_WARNING
    assert not result.is_error
    assert result.structured_content == expected
    texts = [item.text for item in result.content if getattr(item, "type", "") == "text"]
    assert [json.loads(text) for text in texts] == [expected]


def test_fr012_salida_estructurada_sin_envoltorio():
    """FR-012: cada esquema de salida es el objeto del contrato, no `{"result": …}`."""
    tools = asyncio.run(_server().list_tools())

    for tool in tools:
        assert tool.output_schema is not None, tool.name
        assert "result" not in tool.output_schema.get("required", []), tool.name


def test_bdd_e2_registro_visible_en_la_misma_sesion():
    """
    Given un servidor MCP en marcha sobre el almacén de demostración en memoria
    When  el asistente registra un incidente sin identificador y después audita su SLA
          con el identificador devuelto
    Then  el identificador tiene la forma `INC-<HEX8>`
    And   la auditoría encuentra el incidente con estado `OPEN`
    """
    server = _server()

    created = _ok(server, "create_incident", {"title": "BD lenta", "raw_text": "Latencia alta en consultas de la base"})
    audit = _ok(server, "evaluate_incident_sla", {"incident_id": created["incident_id"]})

    assert re.fullmatch(r"INC-[0-9A-F]{8}", created["incident_id"])
    assert audit["incident_id"] == created["incident_id"]
    assert audit["status"] == "OPEN"


def test_bdd_e3_registro_avisa_duplicados():
    """
    Given el almacén de demostración, donde `INC-2001` está abierto como caída de pagos
    When  el asistente registra otro reporte de caída total del gateway de pagos
    Then  la respuesta indica `is_duplicate: true`
    And   `duplicate_of` incluye `INC-2001`, que no se modifica
    """
    server = _server()
    before = _ok(server, "evaluate_incident_sla", {"incident_id": "INC-2001", "reference_time": "2026-11-24T09:00:00"})

    created = _ok(server, "create_incident", {"title": "Pagos", "raw_text": "Caída total del gateway de pagos"})

    assert created["is_duplicate"] is True
    assert "INC-2001" in created["duplicate_of"]
    after = _ok(server, "evaluate_incident_sla", {"incident_id": "INC-2001", "reference_time": "2026-11-24T09:00:00"})
    assert after == before


def test_bdd_e4_triaje_no_depende_del_almacen():
    """
    Given un almacén que falla al listar incidentes
    When  el asistente clasifica el reporte «Error 500 en login»
    Then  recibe un resultado con `severity`, `component`, `recommended_team` y `action`
    """
    result = _ok(_server(FailingIncidentRepository()), "triage_incident", {"incident_id": "R", "raw_text": "Error 500 en login"})

    assert len(result["results"]) == 1
    assert set(result["results"][0]) >= {"severity", "component", "recommended_team", "action"}


# --- 2. Traducción de errores --------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "arguments", "code", "field"),
    [
        ("evaluate_incident_sla", {"incident_id": "INC-9999"}, "incident_not_found", "incident_id"),
        ("evaluate_incident_sla", {"incident_id": "INC-2001", "reference_time": "ayer"}, "invalid_timestamp", "reference_time"),
        (
            "evaluate_incident_sla",
            {"incident_id": "INC-2001", "reference_time": "2020-01-01T00:00:00"},
            "reference_before_creation",
            "reference_time",
        ),
        ("get_active_incidents_summary", {"component": "   "}, "invalid_payload", "component"),
        ("get_active_incidents_summary", {"reference_time": "no-es-fecha"}, "invalid_timestamp", "reference_time"),
        ("triage_incident", {"incident_id": "INC-1", "raw_text": "   "}, "invalid_payload", "reports[0].raw_text"),
        ("triage_incident", {"incident_id": "  ", "raw_text": "Error 500"}, "invalid_payload", "incident_id"),
        ("create_incident", {"title": "", "raw_text": "x"}, "invalid_payload", "title"),
        # Spec 013 FR-014: el canal MCP limita `raw_text` a 4 000 caracteres.
        ("create_incident", {"title": "t", "raw_text": "x" * 4_001}, "invalid_payload", "raw_text"),
        ("create_incident", {"title": "t", "raw_text": "x", "incident_id": "mal id"}, "invalid_payload", "incident_id"),
        ("create_incident", {"title": "t", "raw_text": "x", "created_at": "ayer"}, "invalid_timestamp", "created_at"),
        ("create_incident", {"title": "t", "raw_text": "x", "incident_id": "INC-2001"}, "incident_id_conflict", "incident_id"),
    ],
)
def test_bdd_e5_error_previsto_con_codigo_y_campo(tool, arguments, code, field):
    """
    Given el almacén de demostración
    When  el asistente invoca una herramienta con una entrada que el caso de uso rechaza
    Then  la respuesta es un error de herramienta
    And   su texto contiene `error [<código>] <campo>:` con el mismo código que usa la
          terminal
    """
    text = _error_text(_server(), tool, arguments)

    assert f"error [{code}] {field}:" in text


def test_fr011_argumento_obligatorio_ausente():
    """FR-011: omitir `incident_id` es un error de herramienta antes de llegar al caso de uso."""
    with pytest.raises(ToolError):
        _call(_server(), "evaluate_incident_sla", {})


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("evaluate_incident_sla", {"incident_id": "INC-2001"}),
        ("get_active_incidents_summary", {}),
    ],
)
def test_bdd_e6_almacen_caido_es_database_unavailable(tool, arguments):
    """
    Given un almacén que pierde la conexión al leer
    When  el asistente audita un SLA o pide el resumen de activos
    Then  recibe el error `error [database_unavailable]`
    And   el texto no menciona la URL de la base ni el motor
    """
    text = _error_text(_server(UnavailableOnReadRepository()), tool, arguments)

    assert "error [database_unavailable]" in text
    assert not any(engine in text.lower() for engine in ("postgresql", "sqlite", "://"))


def test_bdd_e7_fallo_inesperado_sin_detalles():
    """
    Given un almacén que falla con un mensaje interno «fallo simulado del almacén»
    When  el asistente pide el resumen de activos
    Then  recibe `error [internal_error] -: RuntimeError`
    And   el mensaje interno no aparece
    """
    text = _error_text(_server(FailingIncidentRepository()), "get_active_incidents_summary", {})

    assert "error [internal_error] -: RuntimeError" in text
    assert "fallo simulado" not in text


def test_bdd_e8_sonda_unavailable_como_resultado():
    """
    Given un almacén que no responde a la sonda
    When  el asistente invoca `check_health`
    Then  recibe como resultado, no como error, el cuerpo exacto
          `{"status": "error", "database": "unavailable"}`
    """
    result = _ok(_server(ToggleHealthRepository(available=False)), "check_health", {})

    assert result == {"status": "error", "database": "unavailable"}


# --- 3. stdout limpio y registros sin datos sensibles --------------------------------


def test_rnf001_fuente_sin_print_ni_stdout():
    """RNF-001: el adaptador no llama a `print` ni referencia `sys.stdout`."""
    tree = ast.parse(MCP_SOURCE.read_text(encoding="utf-8"))

    offenders = [
        node.lineno
        for node in ast.walk(tree)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print")
        or (isinstance(node, ast.Attribute) and node.attr == "stdout")
    ]
    assert offenders == []


def test_rnf003_fuente_sin_imports_prohibidos():
    """RNF-003: el adaptador no importa persistencia, dominio, agentes ni adaptadores de salida."""
    tree = ast.parse(MCP_SOURCE.read_text(encoding="utf-8"))
    banned = ("sqlite3", "psycopg", "pgvector", "langgraph", "langchain", "src.domain", "src.adapters.outbound")

    modules = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    modules += [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module]
    assert [module for module in modules if module.startswith(banned)] == []


def test_rnf002_registros_solo_con_metadatos(caplog):
    """RNF-002: el registro de una creación lleva herramienta, resultado y duración, nunca título ni texto."""
    caplog.set_level(logging.INFO, logger="incidentops.mcp")

    _ok(_server(), "create_incident", {"title": "TITULO-SECRETO", "raw_text": "TEXTO-SECRETO caída de pagos"})

    records = [record.getMessage() for record in caplog.records if record.name == "incidentops.mcp"]
    assert records and "tool=create_incident outcome=ok" in records[0]
    assert not any("SECRETO" in message for message in records)


def _stdio_session(env: Dict[str, str], messages: Sequence[Dict[str, Any]]):
    """Habla JSON-RPC por stdio con `-m src.adapters.inbound.mcp_server`, una petición a la vez."""
    process = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "src.adapters.inbound.mcp_server"],
        cwd=PROJECT_ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )
    lines, responses = [], {}
    try:
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            while "id" in message and message["id"] not in responses:
                line = process.stdout.readline()
                assert line, "el servidor cerró stdout"
                lines.append(line)
                parsed = json.loads(line)  # Cualquier línea que no sea JSON falla aquí.
                responses[parsed.get("id")] = parsed
    finally:
        process.stdin.close()
        process.wait(timeout=30)
    return lines, responses


def _env(**overrides: str) -> Dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    env.update(overrides)
    return env


def test_bdd_e9_stdout_solo_protocolo():
    """
    Given el servidor arrancado sobre stdio con el almacén de demostración en memoria
    When  un cliente lo inicializa, lista sus herramientas y llama a
          `get_active_incidents_summary`, `evaluate_incident_sla` con `INC-9999` y `check_health`
    Then  cada línea de stdout es un mensaje JSON-RPC 2.0
    And   las seis herramientas (spec 007) aparecen en orden, el resumen tiene incidentes activos, la
          auditoría de `INC-9999` es un error y la sonda responde `connected`
    """
    lines, responses = _stdio_session(
        _env(),
        [
            {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "get_active_incidents_summary", "arguments": {"reference_time": "2026-11-24T09:00:00"}},
            },
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "evaluate_incident_sla", "arguments": {"incident_id": "INC-9999"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "check_health", "arguments": {}}},
        ],
    )

    assert all(json.loads(line)["jsonrpc"] == "2.0" for line in lines)
    assert [tool["name"] for tool in responses[2]["result"]["tools"]] == list(TOOLS)
    assert responses[3]["result"]["structuredContent"]["total_active"] > 0
    assert responses[4]["result"]["isError"] is True
    assert responses[5]["result"]["structuredContent"] == {"status": "ok", "database": "connected"}


def test_bdd_e10_configuracion_invalida_sale_con_4():
    """
    Given `DATABASE_URL=mysql://usuario:clave@host/db`
    When  se arranca el servidor
    Then  el proceso termina con código `4`
    And   stdout queda vacío
    And   stderr nombra el esquema `'mysql'` y no contiene `clave`
    """
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "src.adapters.inbound.mcp_server"],
        cwd=PROJECT_ROOT,
        env=_env(DATABASE_URL="mysql://usuario:clave@host/db"),
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )

    assert completed.returncode == 4
    assert completed.stdout == ""
    assert "error [internal_error]" in completed.stderr and "'mysql'" in completed.stderr
    assert "clave" not in completed.stderr


# --- 4. Docstrings y anotaciones para el cliente LLM ---------------------------------


def test_bdd_e11_herramientas_descritas_por_completo():
    """
    Given el servidor MCP
    When  un cliente lista sus herramientas
    Then  aparecen `triage_incident`, `create_incident`, `get_active_incidents_summary`,
          `evaluate_incident_sla` y `check_health`, en ese orden
    And   cada descripción ocupa al menos diez líneas con las secciones «Funcionamiento y
          efectos», «Args», «Returns» y «Errors»
    And   nombra cada uno de los parámetros de su esquema de entrada
    """
    tools = {tool.name: tool for tool in asyncio.run(_server().list_tools())}

    assert tuple(tools) == TOOLS
    for name, tool in tools.items():
        description = tool.description or ""
        assert len([line for line in description.splitlines() if line.strip()]) >= 10, name
        for section in ("Funcionamiento y efectos:", "Args:", "Returns:", "Errors:"):
            assert section in description, f"{name} sin {section}"
        for parameter in tool.input_schema.get("properties", {}):
            assert f"{parameter}:" in description, f"{name} no documenta {parameter}"


def test_bdd_e12_solo_el_registro_es_escritura():
    """
    Given el servidor MCP
    When  un cliente lista sus herramientas
    Then  `create_incident` declara que modifica estado
    And   las demás se declaran de solo lectura
    """
    tools = asyncio.run(_server().list_tools())

    for tool in tools:
        assert tool.annotations is not None, tool.name
        assert tool.annotations.read_only_hint is (tool.name in READ_ONLY_TOOLS), tool.name
