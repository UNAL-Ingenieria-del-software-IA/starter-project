"""Aceptación de spec 008: corpus de evaluación aislado en `db-eval`.

Un escenario E<n> ⇄ una función `test_bdd_e<n>_*` (Art. 3.4). Las pruebas offline usan
dobles en memoria, sin PostgreSQL, sin red y sin clave; las marcadas `eval` necesitan
`db-eval` (`EVAL_DATABASE_URL`) y `GEMINI_API_KEY`, y se saltan si faltan.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import psycopg
import pytest

from evals import seed_corpus
from evals.seed_corpus import (
    CANONICAL_IDS,
    DEFAULT_SAMPLE_PATH,
    EXCLUDED_IDS,
    EvalSeedError,
    assert_safe_eval_dsn,
    load_eval_corpus,
    prepare_eval_environment,
    reset_eval_tables,
    resolve_eval_database_url,
    seed_eval_corpus,
)
from src.application.ports import SemanticSearchUnavailableError
from src.domain.models import SEVERITY_ORDER, IncidentReport
from src.domain.triage_rules import COMPONENT_CATALOG, TEAM_BY_COMPONENT, classify_incident
from tests.doubles import InMemoryIncidentRepository, InMemorySemanticSearch

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PASSWORD = "s3cr3t-pw"
FAKE_KEY = "AIza-clave-falsa-123"
EVAL_URL = f"postgresql://incidentops:{PASSWORD}@localhost:5434/incidentops_eval"
RUNTIME_URL = f"postgresql://incidentops:{PASSWORD}@localhost:5433/incidentops"

EXPECTED_CORPUS = {
    "INC-1001": ("Pasarela de pagos devuelve HTTP 502 en todas las transacciones con tarjeta",
                 "payment-gateway", "P0", "Backend-Core", "payments-gateway:http-502-outage"),
    "INC-1002": ("Cuenta bloqueada tras varios intentos de acceso",
                 "auth-identity", "P2", "Security-IAM", "eval-INC-1002"),
    "INC-1003": ("Dashboard de reportes históricos lento con más de 10.000 órdenes",
                 "application-performance", "P2", "Backend-Core", "eval-INC-1003"),
    "INC-1004": ("Solicitud de cambio de color del botón de exportar CSV",
                 "frontend-ui", "P3", "Backend-Core", "eval-INC-1004"),
    "INC-1005": ("Nodo primario de PostgreSQL al 94 % de conexiones con timeouts",
                 "database-cluster", "P1", "Data-DBA", "eval-INC-1005"),
    "INC-1007": ("Facturas de otra organización visibles al cambiar company_id",
                 "security-tenant-isolation", "P0", "Security-IAM", "eval-INC-1007"),
    "INC-1009": ("Exportación mensual a Excel demora unos 20 segundos",
                 "reporting-export", "P3", "Backend-Core", "eval-INC-1009"),
    "INC-1010": ("Certificado TLS de staging vence en 14 días",
                 "infrastructure-tls", "P3", "Platform-SRE", "eval-INC-1010"),
}


# -- Utilidades ---------------------------------------------------------------------------


class ConnectionSpy:
    """Sustituye `psycopg.connect` y `create_repository`: registra y rechaza todo intento."""

    def __init__(self) -> None:
        self.attempts: List[str] = []

    def connect(self, *args: Any, **kwargs: Any) -> Any:
        self.attempts.append("psycopg.connect")
        raise AssertionError("conexión no permitida en esta prueba")

    def create_repository(self, *args: Any, **kwargs: Any) -> Any:
        self.attempts.append("create_repository")
        raise AssertionError("repositorio no permitido en esta prueba")


@pytest.fixture
def no_connections(monkeypatch: pytest.MonkeyPatch) -> ConnectionSpy:
    spy = ConnectionSpy()
    monkeypatch.setattr(psycopg, "connect", spy.connect)
    monkeypatch.setattr(seed_corpus, "create_repository", spy.create_repository)
    return spy


def _set_env(monkeypatch: pytest.MonkeyPatch, **values: Optional[str]) -> None:
    for name, value in values.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def _error_code(callable_, *args: Any, **kwargs: Any) -> EvalSeedError:
    with pytest.raises(EvalSeedError) as excinfo:
        callable_(*args, **kwargs)
    return excinfo.value


def _assert_no_secrets(text: str, *extra: str) -> None:
    for secret in (EVAL_URL, RUNTIME_URL, PASSWORD, FAKE_KEY, "localhost", *extra):
        assert secret not in text


def _write_fixture(tmp_path: Path, items: Any) -> Path:
    path = tmp_path / "fixture_alterado.json"
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return path


def _fixture_items() -> List[Dict[str, Any]]:
    return json.loads(DEFAULT_SAMPLE_PATH.read_text(encoding="utf-8"))


class FailOnNthIndex(InMemorySemanticSearch):
    """Tienda en memoria que falla al indexar la llamada número `fail_at`."""

    def __init__(self, fail_at: int) -> None:
        super().__init__()
        self._fail_at = fail_at

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        if self.index_calls + 1 == self._fail_at:
            self.index_calls += 1
            raise SemanticSearchUnavailableError("fallo con texto secreto del incidente")
        super().index_incident(incident_id, title, raw_text, component, status)


class RecordingStore(InMemorySemanticSearch):
    """Tienda en memoria que registra cada llamada a `index_incident`."""

    def __init__(self) -> None:
        super().__init__()
        self.indexed: List[Dict[str, str]] = []

    def index_incident(self, incident_id: str, title: str, raw_text: str, component: str, status: str) -> None:
        self.indexed.append({"id": incident_id, "title": title, "raw_text": raw_text,
                             "component": component, "status": status})
        super().index_incident(incident_id, title, raw_text, component, status)


def _offline_command(monkeypatch: pytest.MonkeyPatch, store: InMemorySemanticSearch) -> InMemoryIncidentRepository:
    """Compone `main()` con dobles: repositorio en memoria, reinicio simulado y tienda dada."""
    repository = InMemoryIncidentRepository()

    def fake_reset(dsn: str) -> tuple:
        repository._items.clear()  # Equivale al TRUNCATE de incidents.
        return ("incidents",)

    _set_env(monkeypatch, EVAL_DATABASE_URL=EVAL_URL, DATABASE_URL=RUNTIME_URL, GEMINI_API_KEY=FAKE_KEY,
             GEMINI_EMBEDDING_MODEL=None)
    monkeypatch.setattr(seed_corpus, "create_repository", lambda dsn: repository)
    monkeypatch.setattr(seed_corpus, "reset_eval_tables", fake_reset)
    monkeypatch.setattr(seed_corpus, "PgVectorIncidentSemanticStore", lambda dsn, api_key, model: store)
    return repository


# -- Historia 1: la evaluación nunca toca el runtime ---------------------------------------


def test_bdd_e1_sin_variable_no_conecta(monkeypatch, capsys, no_connections) -> None:
    """E1.
    Given un entorno sin EVAL_DATABASE_URL y con DATABASE_URL apuntando al runtime
    When  se ejecuta el comando de siembra
    Then  termina con código 1
    And   el diagnóstico nombra la variable que falta y no la URL
    And   no se abre ninguna conexión a base de datos
    """
    _set_env(monkeypatch, EVAL_DATABASE_URL=None, DATABASE_URL=RUNTIME_URL, GEMINI_API_KEY=FAKE_KEY)

    assert seed_corpus.main() == 1

    out = capsys.readouterr()
    assert out.out == ""
    assert "eval_database_url_missing" in out.err and "EVAL_DATABASE_URL" in out.err
    _assert_no_secrets(out.err)
    assert no_connections.attempts == []


@pytest.mark.parametrize("url", ["sqlite:///evaluacion.db", f"postgres://u:{PASSWORD}@localhost:5434/x_eval",
                                 "host=localhost dbname=x_eval"])
def test_bdd_e2_esquema_no_postgres(url, no_connections) -> None:
    """E2.
    Given una EVAL_DATABASE_URL sqlite:///evaluacion.db o postgres://…
    When  se resuelve la URL de evaluación
    Then  falla con el código eval_database_url_scheme
    And   no se abre ninguna conexión
    """
    error = _error_code(resolve_eval_database_url, {"EVAL_DATABASE_URL": url})
    assert error.code == "eval_database_url_scheme"
    assert no_connections.attempts == []


@pytest.mark.parametrize("url", [
    RUNTIME_URL,                                                                   # base operativa
    f"postgresql://incidentops:{PASSWORD}@localhost:55432/incidentops",           # db-test
    f"postgresql://incidentops:{PASSWORD}@localhost:5434/incidentops_EVAL",       # mayúsculas
    f"postgresql://incidentops:{PASSWORD}@localhost:5434/incidentops_eval?dbname=incidentops",
])
def test_bdd_e3_base_sin_sufijo(url, no_connections) -> None:
    """E3.
    Given una EVAL_DATABASE_URL que apunta a la base incidentops
    When  se resuelve la URL de evaluación
    Then  falla con el código eval_database_name
    And   el mensaje no contiene la URL ni la contraseña
    """
    error = _error_code(resolve_eval_database_url, {"EVAL_DATABASE_URL": url})
    assert error.code == "eval_database_name"
    _assert_no_secrets(str(error), url, "incidentops_eval")
    assert no_connections.attempts == []


def test_bdd_e4_url_igual_runtime(monkeypatch, no_connections) -> None:
    """E4.
    Given EVAL_DATABASE_URL y DATABASE_URL con la misma URL
    When  se resuelve la URL de evaluación
    Then  falla con el código eval_database_is_runtime
    And   el reinicio de tablas tampoco se ejecuta
    """
    error = _error_code(resolve_eval_database_url, {"EVAL_DATABASE_URL": EVAL_URL, "DATABASE_URL": EVAL_URL})
    assert error.code == "eval_database_is_runtime"

    _set_env(monkeypatch, DATABASE_URL=f"  {EVAL_URL}  ")
    assert _error_code(reset_eval_tables, EVAL_URL).code == "eval_database_is_runtime"
    assert no_connections.attempts == []


@pytest.mark.parametrize("url", [
    f"postgresql://incidentops:{PASSWORD}@localhost:5434/incidentops_eval?parametro_raro=1",
    f"postgresql://incidentops:{PASSWORD}@[::1/incidentops_eval",
    f"postgresql://incidentops:{PASSWORD}@localhost:5434/",
])
def test_bdd_e5_url_mal_formada_sin_secretos(url, capsys, no_connections) -> None:
    """E5.
    Given una EVAL_DATABASE_URL con esquema PostgreSQL y sintaxis inválida que incluye una contraseña
    When  se resuelve la URL de evaluación
    Then  falla con el código eval_database_url_malformed
    And   ni el mensaje ni la salida contienen la URL ni la contraseña
    """
    error = _error_code(resolve_eval_database_url, {"EVAL_DATABASE_URL": url})
    assert error.code == "eval_database_url_malformed"
    # Sin causa encadenada visible: el mensaje de libpq podría citar la URL.
    assert error.__cause__ is None and (error.__context__ is None or error.__suppress_context__)
    out = capsys.readouterr()
    _assert_no_secrets(str(error) + out.out + out.err, url)
    assert no_connections.attempts == []


@pytest.mark.parametrize("url", ["sqlite:///evaluacion.db", RUNTIME_URL, ""])
def test_bdd_e6_reset_revalida_guarda(url, monkeypatch, no_connections) -> None:
    """E6.
    Given una URL de evaluación que no cumple la guarda
    When  se pide reiniciar las tablas de evaluación
    Then  falla con la guarda y no se ejecuta ningún TRUNCATE
    """
    _set_env(monkeypatch, DATABASE_URL=None)
    error = _error_code(reset_eval_tables, url)
    assert error.code in {"eval_database_url_scheme", "eval_database_name", "eval_database_url_missing"}
    assert no_connections.attempts == []


def test_fr003_identidad_host_puerto_base(no_connections) -> None:
    """FR-003 (5): misma terna (host, puerto, base) con otras credenciales es el runtime."""
    other_creds = "postgresql://otro:otra@LOCALHOST:5434/incidentops_eval"
    error = _error_code(assert_safe_eval_dsn, EVAL_URL, database_url=other_creds)
    assert error.code == "eval_database_is_runtime"

    # Puerto por defecto explícito o implícito: misma identidad.
    implicit = f"postgresql://u:{PASSWORD}@db-eval/incidentops_eval"
    explicit = "postgresql://v:w@db-eval:5432/incidentops_eval"
    assert _error_code(assert_safe_eval_dsn, implicit, database_url=explicit).code == "eval_database_is_runtime"

    # Distinto puerto, distinta base o runtime SQLite: válido.
    assert_safe_eval_dsn(EVAL_URL, database_url="postgresql://u:p@localhost:5435/incidentops_eval")
    assert_safe_eval_dsn(EVAL_URL, database_url=RUNTIME_URL)
    assert_safe_eval_dsn(EVAL_URL, database_url="sqlite:///:memory:")
    assert_safe_eval_dsn(EVAL_URL, database_url="")
    assert no_connections.attempts == []


def test_resolver_no_cae_a_database_url(no_connections) -> None:
    """FR-002: sin EVAL_DATABASE_URL nunca se usa DATABASE_URL, aunque termine en _eval."""
    env = {"EVAL_DATABASE_URL": "   ", "DATABASE_URL": EVAL_URL}
    assert _error_code(resolve_eval_database_url, env).code == "eval_database_url_missing"
    assert resolve_eval_database_url({"EVAL_DATABASE_URL": f"  {EVAL_URL}\n"}) == EVAL_URL


# -- Historia 3: el corpus canónico es exacto y verificable --------------------------------


def test_bdd_e12_ocho_canonicos_en_orden() -> None:
    """E12.
    Given el fixture graduado de diez reportes
    When  se carga el corpus de evaluación
    Then  devuelve INC-1001, INC-1002, INC-1003, INC-1004, INC-1005, INC-1007, INC-1009 e INC-1010, en ese orden
    And   todos tienen estado OPEN y sin fecha de resolución
    """
    corpus = load_eval_corpus()
    assert [item.incident.incident_id for item in corpus] == [
        "INC-1001", "INC-1002", "INC-1003", "INC-1004", "INC-1005", "INC-1007", "INC-1009", "INC-1010",
    ]
    assert tuple(item.incident.incident_id for item in corpus) == CANONICAL_IDS
    assert all(item.incident.status == "OPEN" and item.incident.resolved_at is None for item in corpus)
    fixture = {item["id"]: item for item in _fixture_items()}
    for item in corpus:
        assert item.raw_text == fixture[item.incident.incident_id]["raw_text"]
        assert item.incident.created_at.isoformat() == fixture[item.incident.incident_id]["created_at"]


def test_bdd_e13_reservados_no_sembrados() -> None:
    """E13.
    Given el fixture con INC-1006 e INC-1008
    When  se carga y se siembra el corpus
    Then  ninguno de los dos aparece en el corpus
    And   el cargador no falla por su presencia
    """
    assert {item["id"] for item in _fixture_items()} >= set(EXCLUDED_IDS)
    assert EXCLUDED_IDS == ("INC-1006", "INC-1008")

    corpus_ids = {item.incident.incident_id for item in load_eval_corpus()}
    repository, store = InMemoryIncidentRepository(), RecordingStore()
    seeded = seed_eval_corpus(repository, store)

    for reserved in EXCLUDED_IDS:
        assert reserved not in corpus_ids
        assert reserved not in seeded
        assert repository.get_incident(reserved) is None
        assert reserved not in {call["id"] for call in store.indexed}


def test_bdd_e14_metadatos_canonicos() -> None:
    """E14.
    Given el corpus cargado
    When  se compara cada incidente con la tabla canónica
    Then  el título, el componente, la severidad, el equipo y la clave coinciden
    And   las ocho claves son únicas: INC-1001 lleva payments-gateway:http-502-outage y las otras siete eval-<ID>
    And   ningún componente, severidad o equipo sale del vocabulario del dominio
    """
    corpus = load_eval_corpus()
    for item in corpus:
        incident = item.incident
        assert (incident.title, incident.component, incident.severity, incident.recommended_team,
                incident.duplicate_group_key) == EXPECTED_CORPUS[incident.incident_id]
        assert len(incident.title) <= 200 and len(item.raw_text) <= 5_000
        assert incident.component in COMPONENT_CATALOG
        assert incident.severity in SEVERITY_ORDER
        assert incident.recommended_team == TEAM_BY_COMPONENT[incident.component]

    keys = {item.incident.incident_id: item.incident.duplicate_group_key for item in corpus}
    assert keys["INC-1001"] == "payments-gateway:http-502-outage"
    assert all(keys[i] == f"eval-{i}" for i in CANONICAL_IDS if i != "INC-1001")
    assert len(set(keys.values())) == len(CANONICAL_IDS)

    # Ninguna clave del corpus coincide con la que el dominio da a las consultas reservadas:
    # la única señal posible entre corpus y consulta es la semántica.
    fixture = {item["id"]: item for item in _fixture_items()}
    for reserved in EXCLUDED_IDS:
        domain_key = classify_incident(IncidentReport(reserved, fixture[reserved]["raw_text"])).duplicate_group_key
        assert domain_key not in set(keys.values())


def test_bdd_e15_indexacion_unica() -> None:
    """E15.
    Given un almacén semántico que cuenta sus llamadas
    When  se siembra el corpus
    Then  se indexan los ocho identificadores, una vez cada uno
    And   el texto indexado incluye el título canónico y el relato del fixture
    """
    store = RecordingStore()
    seeded = seed_eval_corpus(InMemoryIncidentRepository(), store)

    assert seeded == list(CANONICAL_IDS)
    assert [call["id"] for call in store.indexed] == list(CANONICAL_IDS)
    assert store.index_calls == 8
    fixture = {item["id"]: item for item in _fixture_items()}
    for call in store.indexed:
        assert call["title"] == EXPECTED_CORPUS[call["id"]][0]
        assert call["raw_text"] == fixture[call["id"]]["raw_text"]
        assert call["component"] == EXPECTED_CORPUS[call["id"]][1]
        assert call["status"] == "OPEN"


@pytest.mark.parametrize("mutate, named", [
    (lambda items: [i for i in items if i["id"] != "INC-1004"], "INC-1004"),
    (lambda items: [i for i in items if i["id"] != "INC-1006"], "INC-1006"),
    (lambda items: items + [dict(items[1])], "INC-1002"),
    (lambda items: items + [{**items[0], "id": "INC-1011"}], "INC-1011"),
    (lambda items: [{**i, "raw_text": "  "} if i["id"] == "INC-1003" else i for i in items], "raw_text"),
    (lambda items: [{k: v for k, v in i.items() if k != "created_at"} if i["id"] == "INC-1008" else i
                    for i in items], "created_at"),
    (lambda items: [{**i, "created_at": "ayer"} if i["id"] == "INC-1009" else i for i in items], "INC-1009"),
    (lambda items: [{k: v for k, v in i.items() if k != "id"} if i["id"] == "INC-1001" else i
                    for i in items], "id"),
    (lambda items: {"items": items}, "lista"),
])
def test_bdd_e16_fixture_alterado(mutate, named, tmp_path) -> None:
    """E16.
    Given un fixture al que le falta un identificador, lo repite o no trae raw_text/created_at
    When  se carga el corpus
    Then  falla con el código eval_fixture_invalid
    And   el mensaje nombra el identificador o el campo problemático, nunca la ruta completa ni una credencial
    """
    path = _write_fixture(tmp_path, mutate(_fixture_items()))
    repository, store = InMemoryIncidentRepository(), RecordingStore()

    error = _error_code(seed_eval_corpus, repository, store, path)

    assert error.code == "eval_fixture_invalid"
    assert named in str(error)
    assert str(tmp_path) not in str(error)
    assert repository.list_active_incidents() == [] and store.indexed == []


def test_fixture_created_at_con_z(tmp_path) -> None:
    """Caso borde: un created_at con sufijo Z se acepta con parse_instant."""
    items = [{**i, "created_at": i["created_at"] + "Z"} for i in _fixture_items()]
    corpus = load_eval_corpus(_write_fixture(tmp_path, items))
    assert corpus[0].incident.created_at.utcoffset() is not None


def test_bdd_e17_siembra_idempotente() -> None:
    """E17.
    Given un repositorio con los ocho canónicos ya guardados
    When  se vuelve a sembrar el corpus
    Then  siguen existiendo exactamente ocho incidentes
    And   la segunda siembra no falla por identificador duplicado
    """
    repository = InMemoryIncidentRepository()
    first = seed_eval_corpus(repository)
    second = seed_eval_corpus(repository)

    assert first == second == list(CANONICAL_IDS)
    assert sorted(i.incident_id for i in repository.list_active_incidents()) == sorted(CANONICAL_IDS)


def test_bdd_e18_fallo_indexacion_aborta(monkeypatch, capsys) -> None:
    """E18.
    Given un almacén semántico que falla al indexar el quinto incidente
    When  se siembra el corpus
    Then  la siembra termina con error
    And   el comando no imprime la lista de identificadores como si hubiera terminado
    And   una corrida posterior puede reiniciar y volver a sembrar
    """
    failing = FailOnNthIndex(fail_at=5)
    with pytest.raises(SemanticSearchUnavailableError):
        seed_eval_corpus(InMemoryIncidentRepository(), failing)
    assert failing.index_calls == 5

    _offline_command(monkeypatch, FailOnNthIndex(fail_at=5))
    assert seed_corpus.main() == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "eval_seed_failed" in out.err and "SemanticSearchUnavailableError" in out.err
    assert "texto secreto" not in out.err

    healthy = RecordingStore()
    repository = _offline_command(monkeypatch, healthy)
    assert seed_corpus.main() == 0
    assert [call["id"] for call in healthy.indexed] == list(CANONICAL_IDS)
    assert sorted(i.incident_id for i in repository.list_active_incidents()) == sorted(CANONICAL_IDS)


# -- Historia 4: operación y secretos ------------------------------------------------------


def test_bdd_e19_sin_clave_no_conecta(monkeypatch, capsys, no_connections) -> None:
    """E19.
    Given un entorno con EVAL_DATABASE_URL válida pero sin GEMINI_API_KEY
    When  se ejecuta el comando de siembra
    Then  termina con código 1
    And   el diagnóstico nombra la variable que falta y no la clave
    And   no se abre ninguna conexión a base de datos
    """
    _set_env(monkeypatch, EVAL_DATABASE_URL=EVAL_URL, DATABASE_URL=RUNTIME_URL, GEMINI_API_KEY="   ")

    assert seed_corpus.main() == 1

    out = capsys.readouterr()
    assert out.out == ""
    assert "eval_gemini_key_missing" in out.err and "GEMINI_API_KEY" in out.err
    _assert_no_secrets(out.err)
    assert no_connections.attempts == []


def test_comando_offline_imprime_ocho(monkeypatch, capsys) -> None:
    """FR-009 con dobles: resumen y los ocho ids en orden; ni títulos ni relatos."""
    store = RecordingStore()
    _offline_command(monkeypatch, store)

    assert seed_corpus.main() == 0

    out = capsys.readouterr()
    assert out.err == ""
    assert out.out.splitlines() == ["db-eval listo: 8 incidentes sembrados e indexados."] + [
        f"- {i}" for i in CANONICAL_IDS
    ]
    for call in store.indexed:
        assert call["title"] not in out.out and call["raw_text"][:30] not in out.out
    _assert_no_secrets(out.out)


def test_bdd_e21_sin_secretos(monkeypatch, no_connections) -> None:
    """E21.
    Given cada una de las fallas de configuración de esta especificación
    When  se produce el error
    Then  el mensaje contiene el código estable y el nombre del campo o variable
    And   no contiene la EVAL_DATABASE_URL, la DATABASE_URL, la contraseña ni la GEMINI_API_KEY
    """
    cases = [
        ({"DATABASE_URL": RUNTIME_URL}, "eval_database_url_missing"),
        ({"EVAL_DATABASE_URL": f"postgres://u:{PASSWORD}@localhost/x_eval"}, "eval_database_url_scheme"),
        ({"EVAL_DATABASE_URL": f"postgresql://u:{PASSWORD}@localhost/x_eval?zz=1"}, "eval_database_url_malformed"),
        ({"EVAL_DATABASE_URL": RUNTIME_URL}, "eval_database_name"),
        ({"EVAL_DATABASE_URL": EVAL_URL, "DATABASE_URL": EVAL_URL}, "eval_database_is_runtime"),
    ]
    for environ, code in cases:
        error = _error_code(resolve_eval_database_url, environ)
        assert error.code == code
        assert code in str(error) and "EVAL_DATABASE_URL" in str(error)
        _assert_no_secrets(str(error), *environ.values())

    _set_env(monkeypatch, EVAL_DATABASE_URL=EVAL_URL, DATABASE_URL=RUNTIME_URL, GEMINI_API_KEY="")
    error = _error_code(prepare_eval_environment)
    assert error.code == "eval_gemini_key_missing" and "GEMINI_API_KEY" in str(error)
    _assert_no_secrets(str(error))
    assert no_connections.attempts == []


def test_bdd_e22_siembra_inyectada_sin_entorno(monkeypatch, no_connections) -> None:
    """E22.
    Given un repositorio y una tienda semántica en memoria
    And   variables EVAL_DATABASE_URL y DATABASE_URL que apuntan a bases reales
    When  se siembra el corpus con los dobles
    Then  los ocho incidentes quedan solo en el doble
    And   no se abre ninguna conexión a PostgreSQL
    """
    _set_env(monkeypatch, EVAL_DATABASE_URL=EVAL_URL, DATABASE_URL=RUNTIME_URL, GEMINI_API_KEY=FAKE_KEY)
    repository, store = InMemoryIncidentRepository(), RecordingStore()

    assert seed_eval_corpus(repository, store) == list(CANONICAL_IDS)

    assert sorted(i.incident_id for i in repository.list_active_incidents()) == sorted(CANONICAL_IDS)
    assert store.index_calls == 8
    assert no_connections.attempts == []


# -- Requisitos sin escenario --------------------------------------------------------------


_ALLOWED_SRC_IMPORTS = {
    "src.domain.models",
    "src.application.ports",
    "src.application.services",
    "src.adapters.outbound.factory",
    "src.adapters.outbound.pgvector_semantic_store",
}


def test_fr001_paquete_fuera_de_src() -> None:
    """FR-001/FR-010/RNF-001: evals/ vive fuera de src/, los módulos de este corte solo
    importan superficies públicas de src/ y no importan mlflow, y src/ no importa evals.

    La regla de mlflow se limita a los módulos de spec 008: spec 009 añade a propósito
    `evals/run_dedup_eval.py` y `evals/scorers/`, que sí lo importan.
    """
    evals_dir = PROJECT_ROOT / "evals"
    assert (evals_dir / "__init__.py").is_file() and (evals_dir / "seed_corpus.py").is_file()
    assert not (PROJECT_ROOT / "src" / "evals").exists()

    for path in (evals_dir / "__init__.py", evals_dir / "seed_corpus.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                assert name.split(".")[0] != "mlflow", f"{path.name} importa mlflow"
                if name.split(".")[0] == "src":
                    assert name in _ALLOWED_SRC_IMPORTS, f"{path.name} importa {name}"

    for path in (PROJECT_ROOT / "src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] != "evals", path
            elif isinstance(node, ast.Import):
                assert all(alias.name.split(".")[0] != "evals" for alias in node.names), path


def test_importar_evals_no_tiene_efectos() -> None:
    """FR-001: importar el paquete y el módulo no abre conexiones ni lee el fixture."""
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", "import evals, evals.seed_corpus"],
        cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=60,
        env={**os.environ, "EVAL_DATABASE_URL": "", "GEMINI_API_KEY": ""},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


# -- Integración con db-eval (marcador eval) -----------------------------------------------


def _eval_settings() -> Dict[str, str]:
    url = (os.environ.get("EVAL_DATABASE_URL") or "").strip()
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not url or not key:
        pytest.skip("necesita EVAL_DATABASE_URL (db-eval) y GEMINI_API_KEY")
    try:
        assert_safe_eval_dsn(url)
    except EvalSeedError as error:
        pytest.skip(f"EVAL_DATABASE_URL no pasa la guarda ({error.code})")
    try:
        with psycopg.connect(url, connect_timeout=2) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error:
        pytest.skip("db-eval no responde")
    return {"url": url, "key": key}


def _query(url: str, sql: str, params: tuple = ()) -> List[tuple]:
    with psycopg.connect(url, connect_timeout=2, autocommit=True) as connection:
        return connection.execute(sql, params).fetchall()


def _table_exists(url: str, table: str) -> bool:
    return bool(_query(url, "SELECT to_regclass(%s) IS NOT NULL", (table,))[0][0])


def _ids(url: str, table: str) -> List[str]:
    sql = {"incidents": "SELECT incident_id FROM incidents ORDER BY incident_id",
           "incident_embeddings": "SELECT incident_id FROM incident_embeddings ORDER BY incident_id"}[table]
    return [row[0] for row in _query(url, sql)]


def _drop_eval_tables(url: str) -> None:
    """Deja db-eval sin tablas de incidentes (solo en la base *_eval, ya validada)."""
    assert_safe_eval_dsn(url)
    _query(url, "DROP TABLE IF EXISTS incident_embeddings")
    _query(url, "DROP TABLE IF EXISTS incidents")


@pytest.mark.eval
def test_bdd_e7_primera_corrida_tablas_ausentes() -> None:
    """E7.
    Given una base de evaluación recién creada, sin tablas de incidentes ni de incrustaciones
    When  se reinician las tablas de evaluación
    Then  la operación termina sin error
    And   no se crea ninguna tabla
    """
    settings = _eval_settings()
    _drop_eval_tables(settings["url"])

    assert reset_eval_tables(settings["url"]) == ()

    assert not _table_exists(settings["url"], "incidents")
    assert not _table_exists(settings["url"], "incident_embeddings")


@pytest.mark.eval
def test_bdd_e8_reset_limpia_incidentes_e_incrustaciones() -> None:
    """E8.
    Given una base de evaluación con incidentes y vectores de una corrida anterior
    When  se reinician las tablas de evaluación
    Then  incidents e incident_embeddings quedan vacías
    And   la operación informa las dos tablas reiniciadas
    """
    settings = _eval_settings()
    prepare_eval_environment(api_key=settings["key"])
    assert _ids(settings["url"], "incidents") and _ids(settings["url"], "incident_embeddings")

    assert reset_eval_tables(settings["url"]) == ("incidents", "incident_embeddings")

    assert _ids(settings["url"], "incidents") == [] == _ids(settings["url"], "incident_embeddings")


@pytest.mark.eval
def test_bdd_e9_reset_conserva_politicas() -> None:
    """E9.
    Given una base de evaluación inicializada con las cuatro políticas SLA
    When  se reinician las tablas de evaluación
    Then  las cuatro políticas siguen presentes
    And   ninguna tabla fuera de la lista blanca cambia
    """
    settings = _eval_settings()
    prepare_eval_environment(api_key=settings["key"])
    tables_sql = "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    before_tables = [row[0] for row in _query(settings["url"], tables_sql)]
    policies_sql = "SELECT * FROM sla_policies ORDER BY 1"
    before_policies = _query(settings["url"], policies_sql)
    assert len(before_policies) == 4

    reset_eval_tables(settings["url"])

    assert [row[0] for row in _query(settings["url"], tables_sql)] == before_tables
    assert _query(settings["url"], policies_sql) == before_policies


@pytest.mark.eval
def test_bdd_e10_demo_no_contamina() -> None:
    """E10.
    Given una base de evaluación vacía, donde la inicialización siembra INC-2001…INC-2008
    When  se prepara el entorno de evaluación
    Then  la base contiene exactamente los ocho incidentes canónicos
    And   ningún INC-2001…INC-2008 sobrevive
    """
    settings = _eval_settings()
    _drop_eval_tables(settings["url"])

    ids = prepare_eval_environment(api_key=settings["key"])

    assert ids == list(CANONICAL_IDS)
    assert _ids(settings["url"], "incidents") == sorted(CANONICAL_IDS)
    assert not any(i.startswith("INC-20") for i in _ids(settings["url"], "incidents"))
    assert _ids(settings["url"], "incident_embeddings") == sorted(CANONICAL_IDS)


@pytest.mark.eval
def test_bdd_e11_dos_corridas_identicas() -> None:
    """E11.
    Given una base de evaluación preparada
    When  se prepara de nuevo el entorno de evaluación
    Then  vuelve a haber exactamente ocho incidentes y ocho incrustaciones
    And   los identificadores coinciden con los de la corrida anterior
    """
    settings = _eval_settings()
    first = prepare_eval_environment(api_key=settings["key"])
    first_rows = (_ids(settings["url"], "incidents"), _ids(settings["url"], "incident_embeddings"))

    second = prepare_eval_environment(api_key=settings["key"])

    assert first == second == list(CANONICAL_IDS)
    assert (_ids(settings["url"], "incidents"), _ids(settings["url"], "incident_embeddings")) == first_rows
    assert len(first_rows[0]) == len(first_rows[1]) == 8
    keys = dict(_query(settings["url"], "SELECT incident_id, duplicate_group_key FROM incidents"))
    assert keys["INC-1001"] == "payments-gateway:http-502-outage"


@pytest.mark.eval
def test_bdd_e20_comando_imprime_ocho() -> None:
    """E20.
    Given db-eval disponible y una GEMINI_API_KEY válida
    When  se ejecuta el comando de siembra
    Then  termina con código 0
    And   la salida lista los ocho identificadores canónicos, en orden
    And   no imprime la URL, la contraseña, la clave ni el texto de los incidentes
    """
    settings = _eval_settings()
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "evals.seed_corpus"],
        cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=180, env=dict(os.environ),
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["db-eval listo: 8 incidentes sembrados e indexados."] + [
        f"- {i}" for i in CANONICAL_IDS
    ]
    password = psycopg.conninfo.conninfo_to_dict(settings["url"]).get("password") or settings["url"]
    for secret in (settings["url"], str(password), settings["key"]):
        assert secret not in result.stdout + result.stderr
    for item in load_eval_corpus():
        assert item.incident.title not in result.stdout and item.raw_text[:30] not in result.stdout
