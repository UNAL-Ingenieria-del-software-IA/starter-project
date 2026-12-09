"""Corpus canónico de evaluación en la base aislada `db-eval` (spec 008).

Uso, desde la raíz del repositorio y con `db-eval` levantado
(`docker compose --profile eval up -d --wait db-eval`):

    uv run --env-file .env python -X utf8 -m evals.seed_corpus

El comando valida `EVAL_DATABASE_URL` con una guarda (esquema `postgresql://`, base
terminada en `_eval` y distinta de `DATABASE_URL`), inicializa el esquema con el adaptador
existente, reinicia `incidents` e `incident_embeddings`, y siembra e indexa los ocho
incidentes canónicos de `data/sample_incidents.json`. `INC-1006` e `INC-1008` quedan
fuera: son las consultas de duplicación de la evaluación.

Desviación abierta D-G9 (spec 008 §7): este módulo compone el repositorio PostgreSQL y la
tienda pgvector fuera de `src/main.py`, como herramienta de desarrollo.

Nunca se imprimen ni registran la URL, la contraseña, `GEMINI_API_KEY`, los títulos ni
los `raw_text` (RNF-002): la salida son solo los identificadores.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import psycopg
from psycopg.conninfo import conninfo_to_dict

from src.adapters.outbound.factory import create_repository
from src.adapters.outbound.pgvector_semantic_store import (
    DEFAULT_EMBEDDING_MODEL,
    PgVectorIncidentSemanticStore,
)
from src.application.ports import IncidentRepositoryPort, IncidentSemanticSearchPort
from src.application.services import ValidationError, parse_instant
from src.domain.models import Incident, SeverityLevel, TeamName

EVAL_DATABASE_URL_ENV = "EVAL_DATABASE_URL"
EVAL_DB_SUFFIX = "_eval"
_RUNTIME_DATABASE_URL_ENV = "DATABASE_URL"
_GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
_GEMINI_EMBEDDING_MODEL_ENV = "GEMINI_EMBEDDING_MODEL"
_POSTGRESQL_PREFIX = "postgresql://"
_DEFAULT_POSTGRES_PORT = "5432"

CANONICAL_IDS: Tuple[str, ...] = (
    "INC-1001", "INC-1002", "INC-1003", "INC-1004",
    "INC-1005", "INC-1007", "INC-1009", "INC-1010",
)
EXCLUDED_IDS: Tuple[str, ...] = ("INC-1006", "INC-1008")

# Ruta resuelta desde el módulo, no desde el directorio de trabajo (FR-006).
DEFAULT_SAMPLE_PATH: Path = Path(__file__).resolve().parent.parent / "data" / "sample_incidents.json"

# Límites de la creación (spec 003); el corpus no pasa por `IncidentService`.
_TITLE_MAX_LENGTH = 200
_RAW_TEXT_MAX_LENGTH = 5_000

# Metadatos congelados por la especificación (§4): título, componente, severidad, equipo y
# clave. No se derivan del clasificador para que el ground truth no cambie con las reglas.
# `INC-1001` lleva `payments-gateway:http-502-outage` por decisión del usuario del
# 2026-12-08; el resto, claves sintéticas `eval-<ID>`.
_CANONICAL_METADATA: Mapping[str, Tuple[str, str, SeverityLevel, TeamName, str]] = {
    "INC-1001": (
        "Pasarela de pagos devuelve HTTP 502 en todas las transacciones con tarjeta",
        "payment-gateway", "P0", "Backend-Core", "payments-gateway:http-502-outage",
    ),
    "INC-1002": (
        "Cuenta bloqueada tras varios intentos de acceso",
        "auth-identity", "P2", "Security-IAM", "eval-INC-1002",
    ),
    "INC-1003": (
        "Dashboard de reportes históricos lento con más de 10.000 órdenes",
        "application-performance", "P2", "Backend-Core", "eval-INC-1003",
    ),
    "INC-1004": (
        "Solicitud de cambio de color del botón de exportar CSV",
        "frontend-ui", "P3", "Backend-Core", "eval-INC-1004",
    ),
    "INC-1005": (
        "Nodo primario de PostgreSQL al 94 % de conexiones con timeouts",
        "database-cluster", "P1", "Data-DBA", "eval-INC-1005",
    ),
    "INC-1007": (
        "Facturas de otra organización visibles al cambiar company_id",
        "security-tenant-isolation", "P0", "Security-IAM", "eval-INC-1007",
    ),
    "INC-1009": (
        "Exportación mensual a Excel demora unos 20 segundos",
        "reporting-export", "P3", "Backend-Core", "eval-INC-1009",
    ),
    "INC-1010": (
        "Certificado TLS de staging vence en 14 días",
        "infrastructure-tls", "P3", "Platform-SRE", "eval-INC-1010",
    ),
}

# Lista blanca del reinicio, en orden de comprobación (FR-004). Sentencias constantes: el
# módulo nunca interpola nombres de tabla.
_RESET_TABLES: Tuple[str, ...] = ("incidents", "incident_embeddings")
_TABLE_EXISTS_SQL = "SELECT to_regclass(%s) IS NOT NULL AS present"
_TRUNCATE_SQL: Mapping[str, str] = {
    "incidents": "TRUNCATE TABLE incidents",
    "incident_embeddings": "TRUNCATE TABLE incident_embeddings",
}

# Tiempos de espera de la conexión de reinicio (RNF-004).
_RESET_CONNECT_OPTIONS: Dict[str, Any] = {
    "connect_timeout": 2,
    "options": "-c statement_timeout=5000 -c lock_timeout=5000",
}


class EvalSeedError(RuntimeError, ValueError):
    """Fallo de configuración o infraestructura del corpus. Nunca cita el DSN ni la clave.

    `str(error)` sigue el formato `[<código>] <campo>: <mensaje>` (RNF-009). También es
    `ValueError` (spec 011 FR-004): una URL de evaluación inválida es un valor inválido.
    """

    def __init__(self, code: str, message: str, field: str = "") -> None:
        self.code = code
        self.field = field
        self.message = message
        prefix = f"[{code}] {field}: " if field else f"[{code}]: "
        super().__init__(prefix + message)


@dataclass(frozen=True)
class CorpusIncident:
    """Incidente canónico y el relato que se indexa (el dominio no guarda `raw_text`)."""

    incident: Incident
    raw_text: str


# -- Guarda de la URL de evaluación (FR-002, FR-003) ------------------------------------


def _identity(conninfo: Mapping[str, Any]) -> Tuple[str, str, str]:
    host = str(conninfo.get("host") or conninfo.get("hostaddr") or "").lower()
    port = str(conninfo.get("port") or _DEFAULT_POSTGRES_PORT)
    return host, port, str(conninfo.get("dbname") or "")


def assert_safe_eval_dsn(eval_dsn: str, *, database_url: Optional[str] = None) -> None:
    """Exige que `eval_dsn` apunte a una base de evaluación y no al runtime.

    Reglas, en orden: no vacía, prefijo `postgresql://`, parseable sin red con `dbname`,
    `dbname` terminado en `_eval` (sensible a mayúsculas) y distinta de `DATABASE_URL`
    (cadena idéntica o misma terna host/puerto/base). `database_url=None` lee
    `DATABASE_URL` del entorno.

    Raises:
        EvalSeedError: con el código de la regla incumplida; el mensaje nunca incluye la
            URL, la contraseña ni el host.
    """
    field = EVAL_DATABASE_URL_ENV
    dsn = (eval_dsn or "").strip()
    if not dsn:
        raise EvalSeedError("eval_database_url_missing", "falta la URL de db-eval (base *_eval).", field)
    if not dsn.startswith(_POSTGRESQL_PREFIX):
        raise EvalSeedError("eval_database_url_scheme", "debe empezar por 'postgresql://'.", field)
    try:
        conninfo = conninfo_to_dict(dsn)
    except Exception:  # noqa: BLE001 — el mensaje de libpq podría citar la URL.
        raise EvalSeedError("eval_database_url_malformed", "la URL de PostgreSQL está mal formada.", field) from None
    dbname = str(conninfo.get("dbname") or "")
    if not dbname:
        raise EvalSeedError("eval_database_url_malformed", "la URL no indica la base de datos.", field)
    if not dbname.endswith(EVAL_DB_SUFFIX):
        raise EvalSeedError(
            "eval_database_name", f"la base de evaluación debe terminar en '{EVAL_DB_SUFFIX}'.", field
        )

    runtime = (os.environ.get(_RUNTIME_DATABASE_URL_ENV) if database_url is None else database_url) or ""
    runtime = runtime.strip()
    if not runtime:
        return
    same = runtime == dsn
    if not same and runtime.startswith(_POSTGRESQL_PREFIX):
        try:
            same = _identity(conninfo_to_dict(runtime)) == _identity(conninfo)
        except Exception:  # noqa: BLE001 — un DATABASE_URL ilegible no es la misma base.
            same = False
    if same:
        raise EvalSeedError(
            "eval_database_is_runtime", f"apunta a la misma base que {_RUNTIME_DATABASE_URL_ENV}.", field
        )


def resolve_eval_database_url(environ: Optional[Mapping[str, str]] = None) -> str:
    """Lee solo `EVAL_DATABASE_URL`, la recorta y la valida (FR-002).

    Nunca cae a `DATABASE_URL` ni a un valor por defecto. Con `environ` inyectado, también
    toma de ahí el `DATABASE_URL` contra el que compara.
    """
    env = os.environ if environ is None else environ
    dsn = (env.get(EVAL_DATABASE_URL_ENV) or "").strip()
    if not dsn:
        raise EvalSeedError(
            "eval_database_url_missing", "falta la variable (db-eval, base *_eval).", EVAL_DATABASE_URL_ENV
        )
    assert_safe_eval_dsn(dsn, database_url=env.get(_RUNTIME_DATABASE_URL_ENV) or "")
    return dsn


# -- Reinicio de las tablas de evaluación (FR-004) -------------------------------------


def reset_eval_tables(eval_dsn: str) -> Tuple[str, ...]:
    """Vacía `incidents` e `incident_embeddings` si existen, en una sola transacción.

    Revalida la guarda (no confía en el llamador), no crea tablas, no usa `CASCADE` y no
    toca `sla_policies` ni ninguna otra tabla.

    Returns:
        Las tablas realmente truncadas, en orden de comprobación.

    Raises:
        EvalSeedError: de la guarda, o `eval_reset_failed` sin el mensaje del driver.
    """
    assert_safe_eval_dsn(eval_dsn)
    truncated: List[str] = []
    try:
        with psycopg.connect(eval_dsn, autocommit=False, **_RESET_CONNECT_OPTIONS) as connection:
            try:
                for table in _RESET_TABLES:
                    row = connection.execute(_TABLE_EXISTS_SQL, (table,)).fetchone()
                    if row is not None and row[0]:
                        connection.execute(_TRUNCATE_SQL[table])
                        truncated.append(table)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    except Exception:  # noqa: BLE001 — ningún mensaje de psycopg cruza esta frontera.
        raise EvalSeedError(
            "eval_reset_failed", "no se pudieron reiniciar las tablas de evaluación.", EVAL_DATABASE_URL_ENV
        ) from None
    return tuple(truncated)


# -- Corpus canónico (FR-005, FR-006) --------------------------------------------------


def _fixture_error(message: str, field: str = "fixture") -> EvalSeedError:
    return EvalSeedError("eval_fixture_invalid", message, field)


def _required_text(item: Mapping[str, Any], incident_id: str, key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _fixture_error(f"{incident_id} no trae '{key}'.", key)
    return value


def load_eval_corpus(sample_path: Path = DEFAULT_SAMPLE_PATH) -> Tuple[CorpusIncident, ...]:
    """Carga los ocho incidentes canónicos del fixture graduado, en orden canónico.

    Exige exactamente los diez ids `CANONICAL_IDS ∪ EXCLUDED_IDS`, sin repetir, cada uno
    con `id`, `raw_text` y `created_at`. Descarta explícitamente `EXCLUDED_IDS`.

    Raises:
        EvalSeedError: `eval_fixture_invalid` antes de devolver nada; el mensaje nombra el
            id o el campo, nunca la ruta completa.
    """
    try:
        items = json.loads(Path(sample_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _fixture_error(f"no se pudo leer '{Path(sample_path).name}' como JSON.") from None
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise _fixture_error("debe ser una lista de objetos.")

    by_id: Dict[str, Mapping[str, Any]] = {}
    for position, item in enumerate(items, start=1):
        incident_id = item.get("id")
        if not isinstance(incident_id, str) or not incident_id.strip():
            raise _fixture_error(f"el elemento {position} no trae 'id'.", "id")
        if incident_id in by_id:
            raise _fixture_error(f"{incident_id} está repetido.", "id")
        by_id[incident_id] = item

    expected = set(CANONICAL_IDS) | set(EXCLUDED_IDS)
    missing = sorted(expected - set(by_id))
    if missing:
        raise _fixture_error(f"faltan {', '.join(missing)}.", "id")
    unexpected = sorted(set(by_id) - expected)
    if unexpected:
        raise _fixture_error(f"sobran {', '.join(unexpected)}.", "id")

    corpus: List[CorpusIncident] = []
    for incident_id in CANONICAL_IDS + EXCLUDED_IDS:
        item = by_id[incident_id]
        raw_text = _required_text(item, incident_id, "raw_text")
        created_text = _required_text(item, incident_id, "created_at")
        try:
            created_at = parse_instant(created_text, "created_at")
        except ValidationError:
            raise _fixture_error(f"{incident_id} tiene un 'created_at' que no es ISO-8601.", "created_at") from None
        if incident_id in EXCLUDED_IDS:
            continue  # Consultas reservadas: se validan, pero no se siembran.
        if len(raw_text) > _RAW_TEXT_MAX_LENGTH:
            raise _fixture_error(f"{incident_id} supera {_RAW_TEXT_MAX_LENGTH} caracteres.", "raw_text")
        title, component, severity, team, key = _CANONICAL_METADATA[incident_id]
        if len(title) > _TITLE_MAX_LENGTH:
            raise _fixture_error(f"{incident_id} supera {_TITLE_MAX_LENGTH} caracteres.", "title")
        incident = Incident(
            incident_id=incident_id,
            title=title,
            component=component,
            severity=severity,
            status="OPEN",
            created_at=created_at,
            resolved_at=None,
            recommended_team=team,
            duplicate_group_key=key,
        )
        corpus.append(CorpusIncident(incident=incident, raw_text=raw_text))
    return tuple(corpus)


# Alias público (spec 011 FR-003): la misma función, no un envoltorio.
load_seed_corpus = load_eval_corpus


# -- Siembra (FR-007) -------------------------------------------------------------------


def seed_eval_corpus(
    repository: IncidentRepositoryPort,
    semantic_store: Optional[IncidentSemanticSearchPort] = None,
    sample_path: Path = DEFAULT_SAMPLE_PATH,
) -> List[str]:
    """Guarda (upsert) los ocho canónicos y, con tienda, los indexa, en orden canónico.

    No lee el entorno, no reinicia tablas y no usa el reloj. Los fallos del repositorio o
    de la tienda se propagan: una siembra a medias nunca se reporta como exitosa.
    """
    corpus = load_eval_corpus(sample_path)
    for item in corpus:
        repository.save_incident(item.incident)
    if semantic_store is not None:
        for item in corpus:
            incident = item.incident
            semantic_store.index_incident(
                incident.incident_id, incident.title, item.raw_text, incident.component, incident.status
            )
    return [item.incident.incident_id for item in corpus]


# -- Preparación completa (FR-008) ------------------------------------------------------


def _close_quietly(resource: Any) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001 — cerrar no debe ocultar el resultado de la corrida.
            pass


def prepare_eval_environment(
    *,
    sample_path: Path = DEFAULT_SAMPLE_PATH,
    api_key: Optional[str] = None,
) -> List[str]:
    """Deja `db-eval` con los ocho canónicos guardados e indexados (FR-008, FR-014).

    Orden normativo: guarda de la URL → clave → repositorio → sonda (inicializa el esquema
    y puede sembrar la demo) → reinicio (borra la demo y corridas previas) → tienda
    pgvector → siembra → cierre de conexiones.
    """
    eval_dsn = resolve_eval_database_url()
    key = (api_key if api_key is not None else os.environ.get(_GEMINI_API_KEY_ENV) or "").strip()
    if not key:
        raise EvalSeedError("eval_gemini_key_missing", "falta la variable.", _GEMINI_API_KEY_ENV)
    model = (os.environ.get(_GEMINI_EMBEDDING_MODEL_ENV) or "").strip() or DEFAULT_EMBEDDING_MODEL

    try:
        repository = create_repository(eval_dsn)
    except ValueError:
        raise EvalSeedError(
            "eval_database_url_malformed", "la URL de PostgreSQL está mal formada.", EVAL_DATABASE_URL_ENV
        ) from None
    store: Optional[Any] = None
    try:
        if not repository.check_health():
            raise EvalSeedError("eval_store_unavailable", "db-eval no responde.", EVAL_DATABASE_URL_ENV)
        reset_eval_tables(eval_dsn)
        store = PgVectorIncidentSemanticStore(eval_dsn, api_key=key, model=model)
        return seed_eval_corpus(repository, store, sample_path)
    finally:
        if store is not None:
            _close_quietly(store)
        _close_quietly(repository)


# -- Comando (FR-009) -------------------------------------------------------------------


def main() -> int:
    """Prepara `db-eval` e imprime los identificadores; `0` éxito, `1` cualquier fallo."""
    try:
        ids = prepare_eval_environment()
    except EvalSeedError as error:
        print(f"error {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 — solo el tipo: el mensaje podría tener secretos.
        print(f"error [eval_seed_failed]: fallo inesperado ({type(error).__name__})", file=sys.stderr)
        return 1
    print(f"db-eval listo: {len(ids)} incidentes sembrados e indexados.")
    for incident_id in ids:
        print(f"- {incident_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
