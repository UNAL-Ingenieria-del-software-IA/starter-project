"""Adaptador PostgreSQL + pgvector de `IncidentSemanticSearchPort` (spec 006).

- `psycopg` + `pgvector`, sin ORM. Todas las sentencias son constantes con marcadores
  `%s`; nunca se concatena SQL (una constante por combinación de filtros, FR-015).
- Esquema propio, independiente del de incidentes: tabla `incident_embeddings` con
  `vector(768)` e índice HNSW coseno (`vector_cosine_ops`).
- Inicialización única por proceso, serializada entre procesos con un candado consultivo
  de sesión (FR-014). `CREATE EXTENSION IF NOT EXISTS vector` se ejecuta y **confirma**
  antes de `register_vector(conn)`: el registro consulta el catálogo y falla si el tipo
  `vector` todavía no existe para la sesión.
- Conexión principal perezosa (el constructor no abre red), en `autocommit`, protegida por
  un candado; se descarta ante un fallo y la siguiente operación vuelve a conectar.
- Embeddings con `GoogleGenerativeAIEmbeddings` (`gemini-embedding-001`, 768 dimensiones)
  salvo que se inyecte otro proveedor. La clave llega como parámetro: este módulo no lee el
  entorno (Constitución III.5). La llamada al proveedor se acota a 5 s (RNF-004).
- Ningún tipo ni mensaje de `psycopg`, `pgvector` o del proveedor sale del adaptador: todo
  fallo de infraestructura es `SemanticSearchUnavailableError` sin causa encadenada. Nunca
  se registran títulos, textos, vectores, la clave ni el DSN (RNF-002).
"""

from __future__ import annotations

import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from src.application.ports import (
    SemanticSearchUnavailableError,
    SimilarIncidentMatch,
    semantic_text,
    sort_matches,
    validate_search_arguments,
)
from src.domain.models import IncidentStatus

EMBEDDING_DIMENSIONS = 768
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
# Tarea simétrica: se comparan incidentes con incidentes, no consultas con documentos
# (spec 006, pregunta abierta resuelta en la implementación).
_EMBEDDING_TASK_TYPE = "SEMANTIC_SIMILARITY"
_EMBEDDING_TIMEOUT_SECONDS = 5.0

# Mismos límites de red y de consulta que el adaptador de incidentes (spec 004 §R1–R2).
_CONNECT_OPTIONS: Dict[str, Any] = {
    "connect_timeout": 2,
    "tcp_user_timeout": 2000,
    "options": "-c statement_timeout=2000",
}

# Clave del candado consultivo de inicialización; distinta de la del almacén de incidentes.
_INIT_LOCK_KEY = 6_006_2026

_CREATE_EXTENSION_SQL = "CREATE EXTENSION IF NOT EXISTS vector"

_SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS incident_embeddings (
        incident_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        raw_text TEXT NOT NULL,
        component TEXT NOT NULL,
        status TEXT NOT NULL,
        embedding vector(768) NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_incident_embeddings_hnsw
    ON incident_embeddings USING hnsw (embedding vector_cosine_ops)
    """,
)

_LOCK_SQL = "SELECT pg_advisory_lock(%s)"
_UNLOCK_SQL = "SELECT pg_advisory_unlock(%s)"

_UPSERT_SQL = """
    INSERT INTO incident_embeddings (incident_id, title, raw_text, component, status, embedding)
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (incident_id) DO UPDATE SET
        title = EXCLUDED.title,
        raw_text = EXCLUDED.raw_text,
        component = EXCLUDED.component,
        status = EXCLUDED.status,
        embedding = EXCLUDED.embedding
"""

# La subconsulta ordena solo por distancia para que el índice HNSW se use; el umbral y el
# desempate por id se aplican fuera. Parámetros: vector, [exclude], vector, limit, umbral.
# `left(raw_text, 160)` cuenta caracteres, igual que `raw_text[:160]` en Python (spec 007 FR-012).
SEARCH_SQL = """
    SELECT incident_id, title, component, status, similarity_score, snippet FROM (
        SELECT incident_id, title, component, status, left(raw_text, 160) AS snippet,
               1 - (embedding <=> %s::vector) AS similarity_score
        FROM incident_embeddings
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    ) AS candidates
    WHERE similarity_score >= %s
"""

SEARCH_OPEN_SQL = """
    SELECT incident_id, title, component, status, similarity_score, snippet FROM (
        SELECT incident_id, title, component, status, left(raw_text, 160) AS snippet,
               1 - (embedding <=> %s::vector) AS similarity_score
        FROM incident_embeddings
        WHERE status IN ('OPEN', 'IN_PROGRESS', 'ESCALATION_REQUIRED')
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    ) AS candidates
    WHERE similarity_score >= %s
"""

SEARCH_EXCLUDING_SQL = """
    SELECT incident_id, title, component, status, similarity_score, snippet FROM (
        SELECT incident_id, title, component, status, left(raw_text, 160) AS snippet,
               1 - (embedding <=> %s::vector) AS similarity_score
        FROM incident_embeddings
        WHERE incident_id <> %s
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    ) AS candidates
    WHERE similarity_score >= %s
"""

SEARCH_OPEN_EXCLUDING_SQL = """
    SELECT incident_id, title, component, status, similarity_score, snippet FROM (
        SELECT incident_id, title, component, status, left(raw_text, 160) AS snippet,
               1 - (embedding <=> %s::vector) AS similarity_score
        FROM incident_embeddings
        WHERE status IN ('OPEN', 'IN_PROGRESS', 'ESCALATION_REQUIRED')
          AND incident_id <> %s
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    ) AS candidates
    WHERE similarity_score >= %s
"""


class EmbeddingsProvider(Protocol):
    """Forma mínima de `langchain_core.embeddings.Embeddings` que usa el adaptador."""

    def embed_documents(self, texts: List[str]) -> List[List[float]]: ...

    def embed_query(self, text: str) -> List[float]: ...


def default_embeddings(api_key: str, model: str = DEFAULT_EMBEDDING_MODEL) -> EmbeddingsProvider:
    """`GoogleGenerativeAIEmbeddings` de 768 dimensiones (spec 006 FR-017).

    La importación es diferida: solo se carga LangChain cuando la búsqueda semántica se
    activa (RNF-005).
    """
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(
        model=model,
        api_key=api_key,
        output_dimensionality=EMBEDDING_DIMENSIONS,
        task_type=_EMBEDDING_TASK_TYPE,
    )


# Hilos de la acotación temporal del proveedor (RNF-004). Una llamada que vence sigue en su
# hilo hasta que el proveedor responde, pero quien llama ya recibió el error.
_EMBEDDING_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="embeddings")


class PgVectorIncidentSemanticStore:
    """Implementación de `IncidentSemanticSearchPort` sobre PostgreSQL + pgvector."""

    def __init__(
        self,
        dsn: str,
        embeddings: Optional[EmbeddingsProvider] = None,
        *,
        api_key: Optional[str] = None,
        model: str = DEFAULT_EMBEDDING_MODEL,
        embedding_timeout: float = _EMBEDDING_TIMEOUT_SECONDS,
    ) -> None:
        # Perezoso: ni red ni proveedor en el constructor.
        self._dsn = dsn
        self._embeddings = embeddings
        self._embeddings_factory: Callable[[], EmbeddingsProvider] = lambda: default_embeddings(api_key or "", model)
        self._timeout = embedding_timeout
        self._lock = threading.Lock()
        self._connection: Optional[psycopg.Connection] = None
        self._initialized = False

    def __repr__(self) -> str:
        # Nunca se muestran el DSN ni la clave (RNF-002).
        return "PgVectorIncidentSemanticStore(<postgresql>)"

    # -- Embeddings -----------------------------------------------------------

    def _provider(self) -> EmbeddingsProvider:
        if self._embeddings is None:
            try:
                self._embeddings = self._embeddings_factory()
            except Exception:  # noqa: BLE001 — configuración inválida = búsqueda no disponible.
                raise SemanticSearchUnavailableError() from None
        return self._embeddings

    def _embed(self, call: Callable[[], Sequence[float]]) -> Vector:
        # copy_context: el hilo hereda el contexto del llamador (p. ej., la traza activa de MLflow).
        future = _EMBEDDING_EXECUTOR.submit(contextvars.copy_context().run, call)
        try:
            values = list(future.result(timeout=self._timeout))
        except FutureTimeoutError:
            raise SemanticSearchUnavailableError() from None
        except Exception:  # noqa: BLE001 — ningún mensaje del proveedor cruza el puerto.
            raise SemanticSearchUnavailableError() from None
        if len(values) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"El proveedor de embeddings devolvió {len(values)} dimensiones; se esperaban {EMBEDDING_DIMENSIONS}."
            )
        return Vector([float(value) for value in values])

    def _embed_document(self, text: str) -> Vector:
        provider = self._provider()
        return self._embed(lambda: provider.embed_documents([text])[0])

    def _embed_query(self, text: str) -> Vector:
        provider = self._provider()
        return self._embed(lambda: provider.embed_query(text))

    # -- Conexión -------------------------------------------------------------

    def _initialize(self) -> None:
        """Extensión, tabla e índice, una vez por proceso y serializado entre procesos."""
        with psycopg.connect(self._dsn, autocommit=False, **_CONNECT_OPTIONS) as connection:
            connection.execute(_LOCK_SQL, (_INIT_LOCK_KEY,))
            try:
                connection.execute(_CREATE_EXTENSION_SQL)
                connection.commit()  # La extensión debe existir antes de registrar el tipo.
                register_vector(connection)
                for statement in _SCHEMA_SQL:
                    connection.execute(statement)
                connection.commit()
            finally:
                connection.rollback()
                connection.execute(_UNLOCK_SQL, (_INIT_LOCK_KEY,))
                connection.commit()
        self._initialized = True

    def _main_connection(self) -> psycopg.Connection:
        if self._connection is None or self._connection.closed or self._connection.broken:
            self._discard()
            connection = psycopg.connect(self._dsn, autocommit=True, row_factory=dict_row, **_CONNECT_OPTIONS)
            register_vector(connection)
            self._connection = connection
        return self._connection

    def _discard(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001, S110 — cerrar una conexión rota no debe enmascarar el fallo.
                pass

    def _execute(self, sql: str, params: tuple) -> List[Dict[str, Any]]:
        with self._lock:
            try:
                if not self._initialized:
                    self._initialize()
                cursor = self._main_connection().execute(sql, params)
                return cursor.fetchall() if cursor.description is not None else []
            except psycopg.Error:
                self._discard()
                raise SemanticSearchUnavailableError() from None

    def close(self) -> None:
        """Cierra la conexión principal (fuera del puerto)."""
        with self._lock:
            self._discard()

    # -- Puerto ---------------------------------------------------------------

    def index_incident(
        self,
        incident_id: str,
        title: str,
        raw_text: str,
        component: str,
        status: IncidentStatus,
    ) -> None:
        if not title.strip() and not raw_text.strip():
            raise ValueError("No se puede indexar un incidente sin título ni texto.")
        embedding = self._embed_document(semantic_text(title, raw_text))
        self._execute(_UPSERT_SQL, (incident_id, title, raw_text, component, status, embedding))

    def search_similar(
        self,
        query_text: str,
        limit: int = 5,
        only_open: bool = True,
        exclude_incident_id: Optional[str] = None,
        min_similarity: float = 0.45,
    ) -> List[SimilarIncidentMatch]:
        validate_search_arguments(query_text, limit, min_similarity)
        embedding = self._embed_query(query_text)
        if exclude_incident_id is None:
            sql = SEARCH_OPEN_SQL if only_open else SEARCH_SQL
            params: tuple = (embedding, embedding, limit, min_similarity)
        else:
            sql = SEARCH_OPEN_EXCLUDING_SQL if only_open else SEARCH_EXCLUDING_SQL
            params = (embedding, exclude_incident_id, embedding, limit, min_similarity)
        rows = self._execute(sql, params)
        return sort_matches(
            SimilarIncidentMatch(
                incident_id=row["incident_id"],
                title=row["title"],
                component=row["component"],
                status=row["status"],
                similarity_score=round(float(row["similarity_score"]), 4),
                snippet=row["snippet"],
            )
            for row in rows
        )

