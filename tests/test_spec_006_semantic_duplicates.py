"""Aceptación de la spec 006 — Detección semántica de posibles duplicados.

Bloques:
1. Historia 1 — Posibles duplicados al registrar (E1–E6), con el doble en memoria del
   puerto semántico y el proveedor de embeddings falso (sin red ni clave de Gemini).
2. Historia 2 — Registro sin búsqueda semántica (E7–E9).
3. Historia 3 — Almacén vectorial PostgreSQL + pgvector (E10–E12, marcador `postgres`).
   Usan `INCIDENTOPS_TEST_PGVECTOR_URL` o, si no está, `INCIDENTOPS_TEST_POSTGRES_URL`;
   la base debe tener disponible la extensión `vector`.
4. Requisitos sin escenario (FR-005, FR-010, FR-016, RNF-003, RNF-005).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.adapters.inbound.api.app import create_app
from src.adapters.inbound.cli import create_cli
from src.adapters.inbound.mcp_server import create_mcp_server
from src.adapters.outbound.demo_incidents import classified_demo_incidents
from src.adapters.outbound.pgvector_semantic_store import PgVectorIncidentSemanticStore
from src.adapters.outbound.semantic_duplicate_detector import SemanticDuplicateDetector
from src.application.ports import DuplicateDetectorPort, IncidentSemanticSearchPort
from src.application.services import CreateIncidentInput, IncidentService, creation_to_contract
from src.domain.working_time_calculator import BOGOTA_TZ
from src.main import build_semantic_search, build_service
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
CAIDA_PAGOS = "La pasarela de pagos está caída, ningún cliente puede pagar"
IMPRESORA = "La impresora del tercer piso no imprime"
LOGIN = "Error 500 en login de usuarios"
# DSN inalcanzable: las pruebas que lo usan verifican que no se toca la red.
UNREACHABLE_DSN = "postgresql://incidentops:secreto@127.0.0.1:1/incidentops"


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def _service(
    semantic=None,
    repository: Optional[InMemoryIncidentRepository] = None,
    ids=("INC-0000S001", "INC-0000S002"),
) -> IncidentService:
    repo = repository if repository is not None else InMemoryIncidentRepository(classified_demo_incidents())
    return build_service(
        NOW,
        repository=repo,
        id_generator=SequenceIdGenerator(ids),
        duplicate_detector=SemanticDuplicateDetector(repo, semantic),
    )


def _create(
    service: IncidentService,
    incident_id: str,
    raw_text: str,
    title: str = COBRO_TITULO,
    status: Optional[str] = None,
    resolved_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    creation = service.create_incident(
        CreateIncidentInput(
            title=title, raw_text=raw_text, incident_id=incident_id, status=status, resolved_at=resolved_at
        )
    )
    return creation_to_contract(creation)


def _ids(body: Dict[str, Any]) -> List[str]:
    return [match["incident_id"] for match in body["possible_duplicates"]]


# ---------------------------------------------------------------------------
# Historia 1 — Posibles duplicados al registrar
# ---------------------------------------------------------------------------


def test_bdd_e1_redaccion_distinta_es_posible_duplicado():
    """
    Given un incidente activo INC-SEM-1 con el texto «el checkout no cobra a los clientes»
    When  se registra INC-SEM-2 con «el checkout no cobra a ningún cliente», sin la misma clave
    Then  is_duplicate es false y duplicate_of está vacío
    And   possible_duplicates contiene INC-SEM-1 con similitud >= 0.45
    And   semantic_search es "enabled"
    """
    service = _service(InMemorySemanticSearch())
    _create(service, "INC-SEM-1", COBRO_A)

    body = _create(service, "INC-SEM-2", COBRO_B)

    assert body["duplicate_group_key"] is None
    assert body["is_duplicate"] is False and body["duplicate_of"] == []
    assert _ids(body) == ["INC-SEM-1"]
    match = body["possible_duplicates"][0]
    assert match["similarity_score"] >= 0.45
    assert set(match) == {"incident_id", "title", "component", "status", "similarity_score"}
    assert match["status"] == "OPEN" and match["title"] == COBRO_TITULO
    assert body["semantic_search"] == "enabled"


def test_bdd_e2_resuelto_no_se_propone():
    """
    Given un incidente INC-SEM-3 registrado RESOLVED con el mismo texto que el nuevo reporte
    When  se registra INC-SEM-4 con ese texto
    Then  possible_duplicates no contiene INC-SEM-3
    """
    service = _service(InMemorySemanticSearch())
    _create(service, "INC-SEM-3", COBRO_A, status="RESOLVED", resolved_at=NOW)

    body = _create(service, "INC-SEM-4", COBRO_A)

    assert "INC-SEM-3" not in _ids(body)
    assert body["semantic_search"] == "enabled"


def test_bdd_e3_sin_autopropuesta_ni_repeticion():
    """
    Given un incidente activo con la misma clave de grupo y el mismo texto que el nuevo
    When  se registra el nuevo reporte
    Then  duplicate_of contiene el existente
    And   possible_duplicates no contiene el nuevo id ni ningún id de duplicate_of
    """
    service = _service(InMemorySemanticSearch())
    _create(service, "INC-SEM-5", CAIDA_PAGOS, title="Pagos")

    body = _create(service, "INC-SEM-6", CAIDA_PAGOS, title="Pagos")

    assert "INC-SEM-5" in body["duplicate_of"]
    assert "INC-SEM-6" not in _ids(body)
    assert not set(_ids(body)) & set(body["duplicate_of"])


def test_bdd_e4_bajo_umbral_sin_propuesta():
    """
    Given un incidente activo con un texto sin palabras en común con el nuevo
    When  se registra el nuevo reporte
    Then  possible_duplicates está vacío
    """
    service = _service(InMemorySemanticSearch())
    _create(service, "INC-SEM-7", IMPRESORA, title="Impresora")

    body = _create(service, "INC-SEM-8", LOGIN, title="Acceso")

    assert body["possible_duplicates"] == []
    assert body["semantic_search"] == "enabled"


def test_bdd_e5_orden_y_tope():
    """
    Given siete incidentes activos con similitudes distintas, todas sobre el umbral
    When  se registra el nuevo reporte
    Then  possible_duplicates tiene exactamente 5 elementos
    And   van por similitud descendente y, a igual similitud, por incident_id
    """
    base = "alfa beta gamma delta epsilon zeta eta theta iota kappa"
    service = _service(InMemorySemanticSearch())
    # Más palabras ajenas = menos similitud; E1 y E2 empatan.
    extras = {"INC-SEM-E2": 1, "INC-SEM-E1": 1, "INC-SEM-E3": 2, "INC-SEM-E4": 3,
              "INC-SEM-E5": 4, "INC-SEM-E6": 5, "INC-SEM-E7": 6}
    counter = 0
    for incident_id, count in extras.items():
        words = []
        for _ in range(count):
            counter += 1
            words.append(f"ajena{counter}")
        _create(service, incident_id, f"{base} {' '.join(words)}", title="Serie")

    body = _create(service, "INC-SEM-NEW", base, title="Serie")

    assert _ids(body) == ["INC-SEM-E1", "INC-SEM-E2", "INC-SEM-E3", "INC-SEM-E4", "INC-SEM-E5"]
    scores = [match["similarity_score"] for match in body["possible_duplicates"]]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] == scores[1]


def test_bdd_e6_paridad_de_canales():
    """
    Given dos servicios idénticos con el doble semántico
    When  se registra el mismo reporte por REST, por `create --format json` y por MCP
    Then  los tres cuerpos son idénticos, incluidos possible_duplicates y semantic_search
    """
    services = [_service(InMemorySemanticSearch()) for _ in range(3)]
    for service in services:
        _create(service, "INC-SEM-P1", COBRO_A)
    request = {"title": COBRO_TITULO, "raw_text": COBRO_B, "incident_id": "INC-SEM-P2"}

    http = TestClient(create_app(services[0])).post(INCIDENTS_PATH, json=request)
    cli = CliRunner().invoke(
        create_cli(lambda now: services[1]),
        ["create", "--title", COBRO_TITULO, "--raw-text", COBRO_B, "--incident-id", "INC-SEM-P2", "--format", "json"],
    )
    mcp = asyncio.run(create_mcp_server(lambda: services[2]).call_tool("create_incident", request))

    assert http.status_code == 201
    assert cli.exit_code == 0, cli.output
    assert not mcp.is_error, mcp.content
    assert http.json() == json.loads(cli.stdout) == mcp.structured_content
    assert http.json()["possible_duplicates"] and http.json()["semantic_search"] == "enabled"


# ---------------------------------------------------------------------------
# Historia 2 — Registrar sin búsqueda semántica
# ---------------------------------------------------------------------------


@pytest.fixture
def _sin_entorno_semantico(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("DATABASE_URL", "GEMINI_API_KEY", "GEMINI_EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_bdd_e7_sin_configuracion_desactivada(_sin_entorno_semantico: pytest.MonkeyPatch):
    """
    Given DATABASE_URL sin definir (SQLite en memoria) o GEMINI_API_KEY vacía
    When  se registra un incidente
    Then  la respuesta trae possible_duplicates vacío y semantic_search "disabled"
    And   el estado HTTP y el código de salida son los de spec 003 (201 y 0)
    """
    monkeypatch = _sin_entorno_semantico
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")
    assert build_semantic_search() is None  # SQLite: no se activa aunque haya clave.
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DSN)
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    assert build_semantic_search() is None  # PostgreSQL sin clave: tampoco.
    monkeypatch.delenv("DATABASE_URL")

    http = TestClient(create_app(build_service(NOW, id_generator=SequenceIdGenerator(["INC-0000D001"])))).post(
        INCIDENTS_PATH, json={"title": COBRO_TITULO, "raw_text": COBRO_A}
    )
    cli = CliRunner().invoke(
        create_cli(lambda now: build_service(NOW, id_generator=SequenceIdGenerator(["INC-0000D002"]))),
        ["create", "--title", COBRO_TITULO, "--raw-text", COBRO_A, "--format", "json"],
    )

    assert http.status_code == 201
    assert cli.exit_code == 0, cli.output
    for body in (http.json(), json.loads(cli.stdout)):
        assert body["possible_duplicates"] == []
        assert body["semantic_search"] == "disabled"


@pytest.mark.parametrize("fail_on", ["index", "search"])
def test_bdd_e8_fallo_semantico_no_rompe_registro(fail_on: str, caplog: pytest.LogCaptureFixture):
    """
    Given un puerto semántico que falla al indexar o al buscar
    When  se registra un incidente que además es duplicado exacto de INC-2001
    Then  el incidente queda guardado y la respuesta trae INC-2001 en duplicate_of
    And   possible_duplicates está vacío y semantic_search es "unavailable"
    And   ningún registro contiene el título, el texto ni el mensaje interno del fallo
    """
    caplog.set_level(logging.DEBUG)
    repository = InMemoryIncidentRepository(classified_demo_incidents())
    service = _service(FailingSemanticSearch(fail_on), repository=repository)

    response = TestClient(create_app(service)).post(
        INCIDENTS_PATH, json={"title": "Título reservado", "raw_text": CAIDA_PAGOS, "incident_id": "INC-SEM-F1"}
    )

    assert response.status_code == 201
    body = response.json()
    assert repository.get_incident("INC-SEM-F1") is not None
    assert body["is_duplicate"] is True and "INC-2001" in body["duplicate_of"]
    assert body["possible_duplicates"] == [] and body["semantic_search"] == "unavailable"
    for secret in ("Título reservado", CAIDA_PAGOS, "texto secreto", UNREACHABLE_DSN):
        assert secret not in caplog.text
    assert "SemanticSearchUnavailableError" in caplog.text


def test_bdd_e9_sonda_independiente():
    """
    Given el almacén de incidentes disponible y el puerto semántico caído
    When  se consulta GET /health, el subcomando health y la herramienta check_health
    Then  la respuesta es {"status": "ok", "database": "connected"}
    """
    service = _service(FailingSemanticSearch("search"))
    expected = {"status": "ok", "database": "connected"}

    http = TestClient(create_app(service)).get("/health")
    cli = CliRunner().invoke(create_cli(lambda now: service), ["health", "--format", "json"])
    mcp = asyncio.run(create_mcp_server(lambda: service).call_tool("check_health", {}))

    assert http.status_code == 200 and http.json() == expected
    assert cli.exit_code == 0 and json.loads(cli.stdout) == expected
    assert mcp.structured_content == expected


# ---------------------------------------------------------------------------
# Historia 3 — Almacén vectorial PostgreSQL + pgvector
# ---------------------------------------------------------------------------

PGVECTOR_ENV = "INCIDENTOPS_TEST_PGVECTOR_URL"
PG_ENV = "INCIDENTOPS_TEST_POSTGRES_URL"


def _pg(url: str, sql: str, params: tuple = ()):
    import psycopg

    with psycopg.connect(url, autocommit=True) as connection:
        cursor = connection.execute(sql, params)
        return cursor.fetchall() if cursor.description else None


@pytest.fixture
def pgvector_url() -> str:
    """Base desechable con la extensión `vector` disponible y sin instalar."""
    url = os.environ.get(PGVECTOR_ENV) or os.environ.get(PG_ENV)
    if not url:
        pytest.skip(f"{PGVECTOR_ENV} ni {PG_ENV} están definidas: casos pgvector omitidos (Constitución 3.6)")
    _pg(url, "DROP TABLE IF EXISTS incident_embeddings")
    _pg(url, "DROP EXTENSION IF EXISTS vector CASCADE")
    return url


@pytest.mark.postgres
def test_bdd_e10_esquema_idempotente(pgvector_url: str):
    """
    Given una base con la extensión vector disponible pero sin instalar
    When  dos instancias del adaptador indexan a la vez su primer incidente
    Then  existen la extensión, la tabla incident_embeddings y el índice HNSW coseno
    And   ninguna de las dos falla
    """
    stores = [PgVectorIncidentSemanticStore(pgvector_url, FakeEmbeddings()) for _ in range(2)]
    errors: List[BaseException] = []
    barrier = threading.Barrier(2)

    def index(position: int) -> None:
        try:
            barrier.wait()
            stores[position].index_incident(f"INC-PG-{position}", "Cobros", COBRO_A, "payment-gateway", "OPEN")
        except BaseException as exc:  # noqa: BLE001 — se reporta abajo.
            errors.append(exc)

    threads = [threading.Thread(target=index, args=(position,)) for position in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for store in stores:
        store.close()

    assert not errors, errors
    assert _pg(pgvector_url, "SELECT extname FROM pg_extension WHERE extname = 'vector'") == [("vector",)]
    assert _pg(pgvector_url, "SELECT count(*) FROM incident_embeddings") == [(2,)]
    (indexdef,) = _pg(
        pgvector_url,
        "SELECT indexdef FROM pg_indexes WHERE tablename = 'incident_embeddings' AND indexdef LIKE '%%hnsw%%'",
    )[0]
    assert "vector_cosine_ops" in indexdef


@pytest.mark.postgres
def test_bdd_e11_reindexar_reemplaza(pgvector_url: str):
    """
    Given un incidente indexado con estado OPEN
    When  se indexa de nuevo con estado RESOLVED
    Then  hay una sola fila para ese id y search_similar(only_open=True) ya no lo devuelve
    """
    store = PgVectorIncidentSemanticStore(pgvector_url, FakeEmbeddings())
    try:
        store.index_incident("INC-PG-R", "Cobros", COBRO_A, "payment-gateway", "OPEN")
        store.index_incident("INC-PG-R", "Cobros", COBRO_A, "payment-gateway", "RESOLVED")

        rows = _pg(pgvector_url, "SELECT status FROM incident_embeddings WHERE incident_id = %s", ("INC-PG-R",))
        assert rows == [("RESOLVED",)]
        query = f"{COBRO_TITULO}\n\n{COBRO_A}"
        assert store.search_similar(query, only_open=True) == []
        assert [match.incident_id for match in store.search_similar(query, only_open=False)] == ["INC-PG-R"]
    finally:
        store.close()


@pytest.mark.postgres
def test_bdd_e12_conformidad_con_doble(pgvector_url: str):
    """
    Given los mismos incidentes indexados en el adaptador PostgreSQL y en el doble
    When  se ejecuta la misma batería de search_similar
    Then  ambos devuelven los mismos ids en el mismo orden, con puntuaciones iguales a 4 decimales
    """
    store = PgVectorIncidentSemanticStore(pgvector_url, FakeEmbeddings())
    double = InMemorySemanticSearch(FakeEmbeddings())
    corpus = [
        ("INC-C1", "Cobros", COBRO_A, "payment-gateway", "OPEN"),
        ("INC-C2", "Cobros", COBRO_B, "payment-gateway", "IN_PROGRESS"),
        ("INC-C3", "Cobros", COBRO_A + " desde ayer", "payment-gateway", "RESOLVED"),
        ("INC-C4", "Pagos", CAIDA_PAGOS, "payment-gateway", "ESCALATION_REQUIRED"),
        ("INC-C5", "Impresora", IMPRESORA, "unclassified", "OPEN"),
        ("INC-C6", "Acceso", LOGIN, "auth-identity", "OPEN"),
    ]
    battery = [
        dict(query_text=f"Cobros\n\n{COBRO_A}"),
        dict(query_text=f"Cobros\n\n{COBRO_A}", only_open=False),
        dict(query_text=f"Cobros\n\n{COBRO_A}", exclude_incident_id="INC-C1"),
        dict(query_text=f"Cobros\n\n{COBRO_A}", only_open=False, exclude_incident_id="INC-C2", limit=2),
        dict(query_text=CAIDA_PAGOS, min_similarity=0.1),
        dict(query_text=LOGIN, min_similarity=-1.0, limit=50, only_open=False),
    ]
    try:
        for row in corpus:
            store.index_incident(*row)
            double.index_incident(*row)
        for arguments in battery:
            expected = double.search_similar(**arguments)
            actual = store.search_similar(**arguments)
            assert [m.incident_id for m in actual] == [m.incident_id for m in expected], arguments
            for left, right in zip(actual, expected):
                assert abs(left.similarity_score - right.similarity_score) <= 1e-4, arguments
                assert (left.title, left.component, left.status) == (right.title, right.component, right.status)
    finally:
        store.close()


# ---------------------------------------------------------------------------
# Requisitos sin escenario
# ---------------------------------------------------------------------------


def _implementations():
    return [
        InMemorySemanticSearch(),
        # DSN inalcanzable: la validación ocurre antes de tocar la red o el proveedor.
        PgVectorIncidentSemanticStore(UNREACHABLE_DSN, FakeEmbeddings()),
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        dict(query_text="   "),
        dict(query_text="texto", limit=0),
        dict(query_text="texto", limit=51),
        dict(query_text="texto", limit=True),
        dict(query_text="texto", min_similarity=1.5),
        dict(query_text="texto", min_similarity=-1.01),
    ],
)
def test_fr005_precondiciones_de_search_similar(arguments: Dict[str, Any]):
    for implementation in _implementations():
        with pytest.raises(ValueError):
            implementation.search_similar(**arguments)


def test_fr010_tabla_cli_muestra_similares():
    service = _service(InMemorySemanticSearch())
    _create(service, "INC-SEM-T1", COBRO_A)

    result = CliRunner().invoke(
        create_cli(lambda now: service),
        ["create", "--title", COBRO_TITULO, "--raw-text", COBRO_B, "--incident-id", "INC-SEM-T2"],
    )

    assert result.exit_code == 0, result.output
    similar = [line for line in result.stdout.splitlines() if line.startswith("SIMILAR: ")]
    assert len(similar) == 1 and similar[0].startswith("SIMILAR: INC-SEM-T1 (0.")


def test_fr016_dimension_distinta_de_768():
    embeddings = FakeEmbeddings(dimensions=3)
    store = PgVectorIncidentSemanticStore(UNREACHABLE_DSN, embeddings)

    with pytest.raises(ValueError, match="768"):
        store.index_incident("INC-X", "Cobros", COBRO_A, "payment-gateway", "OPEN")
    assert embeddings.calls == 1  # Se rechazó tras el proveedor y antes de la base.


def test_rnf003_puertos_runtime_checkable(monkeypatch: pytest.MonkeyPatch):
    repository = InMemoryIncidentRepository()
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DSN)
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")

    configured = build_semantic_search()  # Perezoso: no abre red ni crea el proveedor.

    assert isinstance(configured, PgVectorIncidentSemanticStore)
    assert "secreto" not in repr(configured) and "clave" not in repr(configured)
    for implementation in (*_implementations(), configured, FailingSemanticSearch()):
        assert isinstance(implementation, IncidentSemanticSearchPort)
    assert isinstance(SemanticDuplicateDetector(repository), DuplicateDetectorPort)
    assert not isinstance(object(), IncidentSemanticSearchPort)
    assert not isinstance(repository, DuplicateDetectorPort)


def test_rnf005_sqlite_no_carga_pgvector_ni_langchain():
    script = (
        "import sys\n"
        "from src.main import build_service\n"
        "from src.application.services import CreateIncidentInput\n"
        "service = build_service()\n"
        "service.create_incident(CreateIncidentInput(title='t', raw_text='el checkout no cobra'))\n"
        "loaded = [m for m in ('pgvector', 'langchain_core', 'langchain_google_genai') if m in sys.modules]\n"
        "print(','.join(loaded) or 'ninguno')\n"
    )
    env = {key: value for key, value in os.environ.items() if key not in {"DATABASE_URL", "GEMINI_API_KEY"}}
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ninguno"
