# Especificación de funcionalidad: Detección semántica de posibles duplicados

**Rama de la funcionalidad**: `006-semantic-duplicate-detection`

**Creado**: 2026-11-29

**Estado**: Implementada (2026-11-29) después de especificarse, pero **sin el ADR** que piden
D-G1 a D-G3: por decisión del usuario del 2026-11-29 la implementación no esperó al ADR.
Esas dependencias de gobernanza siguen abiertas (ver «Dependencias»).

**Entrada**: Descripción del usuario: "Definir en `src/application/ports.py` los puertos
`IncidentSemanticSearchPort` (`index_incident`, `search_similar`) y `DuplicateDetectorPort`
(`detect_open_duplicates`) como `typing.Protocol` con `@runtime_checkable`, e implementar
`src/adapters/outbound/pgvector_semantic_store.py` (`PgVectorIncidentSemanticStore`) sobre
PostgreSQL + pgvector con embeddings `gemini-embedding-001` de 768 dimensiones, índice HNSW
coseno y similitud `1 - (embedding <=> %s::vector)`, sin contaminar `src/domain/`."

**Respaldo**: Constitución (`docs/constitution.md`), Art. 1.2 y 1.3 (dominio puro y
determinista), 1.11 (la clave de grupo la calcula el dominio), 2.1, 2.3 y 2.4 (puertos y
fronteras), III.5 (solo la raíz de composición lee el entorno) y 3.2 (dependencias nuevas
solo con ADR). Amplía el contrato de creación de spec 003 y lo hereda en los tres canales
(spec 001/003 REST y CLI, spec 005 MCP).

**Autoridad**: subordinada a la Constitución, que prevalece sobre esta especificación,
sobre los ADR y sobre el código.

---

## Resumen

Hoy un incidente nuevo solo se reconoce como duplicado si el dominio le asigna la misma
`duplicate_group_key` que a otro incidente activo (spec 003). Dos reportes que describen el
mismo problema con palabras distintas («el checkout no cobra» y «pagos rechazados en la
pasarela») pasan inadvertidos si las reglas no les dan la misma clave, y un reporte sin
clave nunca se compara con nada.

Esta funcionalidad añade una segunda señal, **consultiva**: al registrar un incidente, el
sistema busca incidentes activos con un texto semánticamente parecido y los devuelve como
`possible_duplicates`, con su puntuación de similitud. La señal exacta de spec 003
(`is_duplicate`, `duplicate_of`) no cambia de significado: sigue siendo determinista y
basada solo en la clave.

La búsqueda semántica es opcional y degradable. Sin PostgreSQL con pgvector, sin clave de
Gemini, o con cualquiera de los dos caído, el registro funciona igual que hoy y la respuesta
lo indica en `semantic_search`.

## Escenarios de usuario y pruebas

Todas las pruebas usan un **proveedor de embeddings falso y determinista** inyectado en el
adaptador (sin red ni clave de Gemini): asigna el mismo vector a textos con las mismas
palabras normalizadas y vectores cercanos a textos que comparten la mayoría. Los escenarios
de la Historia 1 y 2 corren sobre un doble en memoria del puerto semántico; la Historia 3
necesita PostgreSQL con pgvector (marcador `postgres`).

### Historia 1 — Ver posibles duplicados al registrar (Prioridad: P1)

Un operador registra un incidente y quiere saber si ya hay otro activo que describe lo
mismo, aunque esté redactado distinto.

**Prueba independiente**: servicio compuesto con el almacén de demostración en memoria, un
reloj fijo y un doble del puerto semántico con el proveedor falso.

**Escenarios de aceptación**:

- **E1 — Un reporte redactado distinto aparece como posible duplicado**
  - **Given** un incidente activo `INC-SEM-1` registrado con el texto «el checkout no
    cobra a los clientes»,
  - **When** se registra `INC-SEM-2` con el texto «el checkout no cobra a ningún cliente»,
    sin la misma `duplicate_group_key`,
  - **Then** la respuesta trae `is_duplicate: false` y `duplicate_of: []`,
  - **And** `possible_duplicates` contiene `INC-SEM-1` con `similarity_score ≥ 0.45`,
  - **And** `semantic_search` es `"enabled"`.

- **E2 — Un incidente resuelto no se propone**
  - **Given** un incidente `INC-SEM-3` registrado con estado `RESOLVED` y el mismo texto
    que el nuevo reporte,
  - **When** se registra `INC-SEM-4` con ese texto,
  - **Then** `possible_duplicates` no contiene `INC-SEM-3`.

- **E3 — El incidente nunca se propone a sí mismo ni repite la señal exacta**
  - **Given** un incidente activo con la misma clave de grupo y el mismo texto que el nuevo,
  - **When** se registra el nuevo reporte,
  - **Then** `duplicate_of` contiene el existente,
  - **And** `possible_duplicates` no contiene ni el nuevo `incident_id` ni ningún id que ya
    esté en `duplicate_of`.

- **E4 — Por debajo del umbral no hay propuesta**
  - **Given** un incidente activo con un texto sin palabras en común con el nuevo,
  - **When** se registra el nuevo reporte,
  - **Then** `possible_duplicates` es `[]`.

- **E5 — Orden y tope de las propuestas**
  - **Given** siete incidentes activos con similitudes distintas, todas sobre el umbral,
  - **When** se registra el nuevo reporte,
  - **Then** `possible_duplicates` tiene exactamente 5 elementos,
  - **And** van por `similarity_score` descendente y, a igual puntuación, por `incident_id`.

- **E6 — Los tres canales devuelven el mismo cuerpo**
  - **Given** dos servicios idénticos con el doble semántico,
  - **When** se registra el mismo reporte por `POST /api/v1/incidents`, por
    `create --format json` y por la herramienta MCP `create_incident`,
  - **Then** los tres cuerpos son idénticos, incluidos `possible_duplicates` y
    `semantic_search`.

---

### Historia 2 — Registrar sin búsqueda semántica (Prioridad: P1)

El registro no puede depender de un servicio externo. Si la búsqueda semántica no está
configurada o falla, el incidente se registra igual.

**Prueba independiente**: servicio compuesto sin puerto semántico, o con un doble que lanza
`SemanticSearchUnavailableError` al indexar o al buscar.

**Escenarios de aceptación**:

- **E7 — Sin configuración la búsqueda está desactivada**
  - **Given** `DATABASE_URL` sin definir (SQLite en memoria) o `GEMINI_API_KEY` vacía,
  - **When** se registra un incidente,
  - **Then** la respuesta es la de spec 003 con `possible_duplicates: []` y
    `semantic_search: "disabled"`,
  - **And** el código de salida o de estado es el mismo que hoy (`0`, `201`).

- **E8 — Un fallo semántico no rompe el registro**
  - **Given** un puerto semántico que falla al indexar o al buscar,
  - **When** se registra un incidente que además es duplicado exacto de `INC-2001`,
  - **Then** el incidente queda guardado y la respuesta trae `is_duplicate: true` con
    `INC-2001` en `duplicate_of`,
  - **And** `possible_duplicates` es `[]` y `semantic_search` es `"unavailable"`,
  - **And** ningún registro de log contiene el título, el `raw_text`, la clave de API ni el
    DSN.

- **E9 — La sonda de salud no depende de la búsqueda semántica**
  - **Given** el almacén de incidentes disponible y el puerto semántico caído,
  - **When** se consulta `GET /health`, el subcomando `health` o la herramienta
    `check_health`,
  - **Then** la respuesta sigue siendo `{"status": "ok", "database": "connected"}`.

---

### Historia 3 — Almacén vectorial en PostgreSQL (Prioridad: P2)

Quien opera el runtime en contenedores necesita que el almacén vectorial se inicialice
solo y responda igual que el doble en memoria.

**Prueba independiente**: `PgVectorIncidentSemanticStore` contra la base de pruebas
desechable (marcador `postgres`), con el proveedor falso. Un `pytest -m postgres` omitido
no cuenta como verde (Constitución 3.6).

**Escenarios de aceptación**:

- **E10 — El esquema se crea solo y es idempotente**
  - **Given** una base PostgreSQL con la extensión `vector` disponible pero sin instalar,
  - **When** dos instancias del adaptador indexan a la vez su primer incidente,
  - **Then** existen la extensión `vector`, la tabla `incident_embeddings` y el índice HNSW
    coseno,
  - **And** ninguna de las dos falla.

- **E11 — Indexar dos veces el mismo id reemplaza la fila**
  - **Given** un incidente indexado con estado `OPEN`,
  - **When** se indexa de nuevo con estado `RESOLVED`,
  - **Then** hay una sola fila para ese id y `search_similar(only_open=True)` ya no lo
    devuelve.

- **E12 — Conformidad con el doble en memoria**
  - **Given** los mismos incidentes indexados en el adaptador PostgreSQL y en el doble,
  - **When** se ejecuta la misma batería de `search_similar` (con y sin `only_open`, con y
    sin `exclude_incident_id`, distintos `limit` y `min_similarity`),
  - **Then** ambos devuelven los mismos ids en el mismo orden, con puntuaciones iguales a 4
    decimales.

### Trazabilidad de escenarios

| Escenario | Prueba (`tests/test_spec_006_semantic_duplicates.py`) | Requisitos |
|---|---|---|
| E1 | `test_bdd_e1_redaccion_distinta_es_posible_duplicado` | FR-001, FR-006, FR-008 |
| E2 | `test_bdd_e2_resuelto_no_se_propone` | FR-003, FR-008 |
| E3 | `test_bdd_e3_sin_autopropuesta_ni_repeticion` | FR-003, FR-009 |
| E4 | `test_bdd_e4_bajo_umbral_sin_propuesta` | FR-003 |
| E5 | `test_bdd_e5_orden_y_tope` | FR-003, FR-009 |
| E6 | `test_bdd_e6_paridad_de_canales` | FR-010 |
| E7 | `test_bdd_e7_sin_configuracion_desactivada` | FR-011, FR-012 |
| E8 | `test_bdd_e8_fallo_semantico_no_rompe_registro` | FR-004, FR-012, RNF-002 |
| E9 | `test_bdd_e9_sonda_independiente` | FR-013 |
| E10 | `test_bdd_e10_esquema_idempotente` (marcador `postgres`) | FR-014 |
| E11 | `test_bdd_e11_reindexar_reemplaza` (marcador `postgres`) | FR-002, FR-015 |
| E12 | `test_bdd_e12_conformidad_con_doble` (marcador `postgres`) | FR-003, FR-015 |

Pruebas de requisito sin escenario:

| Prueba | Requisito |
|---|---|
| `test_fr005_precondiciones_de_search_similar` | FR-005 |
| `test_fr010_tabla_cli_muestra_similares` | FR-010 |
| `test_fr016_dimension_distinta_de_768` | FR-016 |
| `test_rnf001_dominio_intacto` (en `tests/test_arquitectura.py`) | RNF-001 |
| `test_rnf003_puertos_runtime_checkable` | RNF-003, FR-011 |
| `test_rnf005_sqlite_no_carga_pgvector_ni_langchain` | RNF-005 |

E10–E12 leen `INCIDENTOPS_TEST_PGVECTOR_URL` o, si no está, `INCIDENTOPS_TEST_POSTGRES_URL`.
La base debe tener disponible la extensión `vector`; el servicio `db-test` de
`docker-compose.yml` usa `pgvector/pgvector:pg16`, que la trae.

### Casos borde

- **Reporte sin `duplicate_group_key`**: nunca es duplicado exacto (spec 003), pero sí se
  compara semánticamente. Es justamente el caso que esta funcionalidad cubre.
- **Concurrencia**: el nuevo incidente se indexa **antes** de buscar (mismo esquema
  «guardar y después buscar» de spec 003 research §R5), así que dos registros
  simultáneos parecidos pueden verse entre sí.
- **Incidentes anteriores a la funcionalidad y datos de demostración**: no están indexados
  y no se proponen. No hay reindexación masiva en este corte (ver «Fuera de alcance»).
- **`save_incident` directo** (arnés de benchmark): no indexa. Solo `create_incident`
  alimenta el índice.
- **Cambio de estado**: no existe caso de uso que cambie el estado de un incidente; el
  estado indexado es el de la creación. Cuando exista, deberá reindexar (FR-002).
- **Similitud negativa**: la similitud coseno va de `-1` a `1`. El umbral por defecto
  (`0.45`) deja fuera cualquier valor negativo.
- **Vectores no normalizados**: con `output_dimensionality < 3072` Gemini no normaliza los
  vectores. La distancia coseno no depende de la norma, así que no afecta al resultado.
- **Menos resultados que el tope**: el índice HNSW filtra después de buscar, así que con
  muchos incidentes resueltos puede devolver menos de `limit` aunque existan más
  coincidencias. Es aceptable para una señal consultiva.

## Requisitos

### Contrato de puertos (`src/application/ports.py`)

Ambos puertos son `typing.Protocol` decorados con `@runtime_checkable`. Sus tipos de valor
viven en `src/application/`, no en `src/domain/`; solo importan `IncidentStatus` del
dominio.

```python
@dataclass(frozen=True)
class SimilarIncidentMatch:
    incident_id: str
    title: str
    component: str
    status: IncidentStatus
    similarity_score: float  # 1 - distancia coseno, redondeado a 4 decimales


@dataclass(frozen=True)
class DuplicateDetectionResult:
    incident_id: str
    duplicate_of: tuple[str, ...]                          # solo por clave (spec 003)
    possible_duplicates: tuple[SimilarIncidentMatch, ...]  # semánticos, sin los de duplicate_of
    semantic_search: Literal["enabled", "disabled", "unavailable"]


class SemanticSearchUnavailableError(RuntimeError): ...


@runtime_checkable
class IncidentSemanticSearchPort(Protocol):
    def index_incident(self, incident_id: str, title: str, raw_text: str,
                       component: str, status: IncidentStatus) -> None: ...
    def search_similar(self, query_text: str, limit: int = 5, only_open: bool = True,
                       exclude_incident_id: str | None = None,
                       min_similarity: float = 0.45) -> list[SimilarIncidentMatch]: ...


@runtime_checkable
class DuplicateDetectorPort(Protocol):
    def detect_open_duplicates(self, incident_id: str, title: str, raw_text: str,
                               duplicate_group_key: str | None) -> DuplicateDetectionResult: ...
```

### Requisitos funcionales

- **FR-001**: `create_incident` DEBE devolver, además de los campos de spec 003,
  `possible_duplicates` (lista) y `semantic_search` (`"enabled"`, `"disabled"` o
  `"unavailable"`).
- **FR-002**: `index_incident` DEBE ser un upsert idempotente por `incident_id`: indexar de
  nuevo reemplaza texto, componente, estado y vector.
- **FR-003**: `search_similar` DEBE devolver como máximo `limit` coincidencias con
  `similarity_score ≥ min_similarity`, sin `exclude_incident_id`, solo con estados de
  `ACTIVE_STATUSES` cuando `only_open=True`, ordenadas por `similarity_score` descendente y
  luego por `incident_id`.
- **FR-004**: Ante un fallo de infraestructura (base vectorial o proveedor de embeddings),
  ambos métodos DEBEN lanzar `SemanticSearchUnavailableError`, sin el DSN, la clave ni la
  causa del driver en el mensaje.
- **FR-005**: `search_similar` DEBE lanzar `ValueError` si `query_text` está vacío o en
  blanco, si `limit` no está en `1..50` o si `min_similarity` no está en `[-1, 1]`.
- **FR-006**: El texto que se indexa y el que se busca DEBEN construirse igual: título y
  `raw_text` separados por una línea en blanco.
- **FR-007**: `detect_open_duplicates` NUNCA DEBE lanzar por la parte semántica: un fallo
  se traduce en `semantic_search: "unavailable"` con `possible_duplicates` vacío.
- **FR-008**: `create_incident` DEBE seguir este orden: `add_incident`, buscar duplicados
  por clave, indexar el nuevo incidente, buscar similares excluyéndolo. Si indexar falla,
  no se busca. *Enmienda de spec 007 FR-009:* cuando el servicio tiene `semantic_store`,
  indexa él tras `add_incident` y el detector ya no indexa.
- **FR-009**: `possible_duplicates` NO DEBE contener el propio incidente ni ningún id que
  ya esté en `duplicate_of`, y usa `limit = 5` y `min_similarity = 0.45`. *Enmienda de
  spec 007:* el detector LangGraph recupera con `min_similarity = 0.50`.
- **FR-010**: Los tres canales DEBEN publicar los dos campos nuevos con la misma proyección
  (`creation_to_contract`). En `--format table`, la CLI DEBE imprimir en stdout una línea
  `SIMILAR: <id> (<score>)` por cada posible duplicado, después del `AVISO` de spec 003.
- **FR-011**: La raíz de composición DEBE activar la búsqueda semántica solo si
  `DATABASE_URL` es `postgresql://…` **y** `GEMINI_API_KEY` no está vacía. En cualquier otro
  caso compone un adaptador nulo y la respuesta dice `"disabled"`.
- **FR-012**: La búsqueda semántica NO DEBE cambiar el código de salida de la CLI, el
  estado HTTP ni el resultado de la herramienta MCP respecto de spec 003.
- **FR-013**: Las sondas de salud (`GET /health`, `health`, `check_health`) NO DEBEN
  consultar el almacén vectorial ni el proveedor de embeddings.
- **FR-014**: El adaptador PostgreSQL DEBE inicializar su esquema una vez por proceso, bajo
  un bloqueo consultivo propio: ejecutar y confirmar `CREATE EXTENSION IF NOT EXISTS vector`
  **antes** de `register_vector(conn)`, y después crear la tabla `incident_embeddings`
  (`incident_id TEXT PRIMARY KEY`, `title`, `raw_text`, `component`, `status` como
  `TEXT NOT NULL`, `embedding vector(768) NOT NULL`) y el índice
  `USING hnsw (embedding vector_cosine_ops)`.
- **FR-015**: La similitud DEBE calcularse en SQL como `1 - (embedding <=> %s::vector)`,
  ordenando por la distancia para que el índice HNSW se use, con SQL constante y
  parametrizado (una constante por combinación de `only_open` y `exclude_incident_id`).
- **FR-016**: El adaptador DEBE lanzar `ValueError` antes de tocar la base si el proveedor
  devuelve un vector de dimensión distinta de 768.
- **FR-017**: El proveedor de embeddings por defecto DEBE ser
  `GoogleGenerativeAIEmbeddings(model="gemini-embedding-001", output_dimensionality=768)`.
  El adaptador DEBE aceptar otro proveedor inyectado (las pruebas usan uno falso) y recibir
  la clave como parámetro: no lee el entorno.

### Requisitos no funcionales

- **RNF-001**: `src/domain/` NO DEBE cambiar. Ni los puertos ni el adaptador añaden tipos,
  reglas ni importaciones al dominio.
- **RNF-002**: Ningún registro ni mensaje de error DEBE contener títulos, `raw_text`, el
  texto de consulta, vectores, `GEMINI_API_KEY`, `DATABASE_URL` ni partes de ellos.
- **RNF-003**: `pgvector`, `langchain_core` y `langchain_google_genai` DEBEN quedar
  confinados a `src/adapters/outbound/` y `tests/` (Ruff TID251 y prueba de arquitectura).
- **RNF-004**: La llamada al proveedor de embeddings DEBE acotarse a 5 s; al vencer, se
  trata como `SemanticSearchUnavailableError`.
- **RNF-005**: Las invocaciones con SQLite NO DEBEN importar `pgvector` ni LangChain; la
  raíz de composición los carga solo al activar la búsqueda semántica.

### Decisiones de alcance

- **La señal semántica es consultiva.** No modifica `is_duplicate` ni `duplicate_of`.
  Motivo: los embeddings dependen de un modelo externo que puede cambiar de versión, y el
  Art. 1.3 exige que la clasificación sea determinista. La decisión de fusionar queda en
  la clave del dominio (Art. 1.11).
- **`duplicate_group_key` admite `None`** en `DuplicateDetectorPort`, porque un reporte sin
  clave es el que más se beneficia de la comparación semántica.
- **Mismo DSN que el almacén de incidentes.** La tabla `incident_embeddings` vive en la
  misma base PostgreSQL; no se añade otra variable de entorno.
- **Sin búsqueda semántica expuesta como operación propia.** Solo se enriquece el registro;
  no hay endpoint, subcomando ni herramienta MCP de búsqueda en este corte. *Spec 007 añade
  la herramienta MCP `search_similar_incidents`.*

### Contrato observable

El cuerpo de creación de spec 003 gana dos campos al final:

```json
{
  "...": "campos de spec 003 sin cambios",
  "is_duplicate": false,
  "duplicate_of": [],
  "possible_duplicates": [
    {"incident_id": "INC-SEM-1", "title": "…", "component": "…",
     "status": "OPEN", "similarity_score": 0.8731}
  ],
  "semantic_search": "enabled"
}
```

Es un cambio aditivo. Las pruebas de spec 003 y spec 005 que comparan el cuerpo completo
deberán incluir los dos campos (`[]` y `"disabled"` sobre el almacén de demostración).

### Fuera de alcance

- Reindexación masiva de incidentes existentes o del seed de demostración.
- Búsqueda semántica sobre SQLite.
- Fusión automática de incidentes por similitud.
- Agentes LangGraph (`langgraph_triage_agent`). `langgraph_duplicate_detector` lo cubre
  spec 007.
- Pool de conexiones para el almacén vectorial (necesitaría su propio ADR, como en ADR-004).

## Criterios de éxito

- **SC-001**: E1–E9 pasan sin red ni clave de Gemini.
- **SC-002**: E10–E12 pasan con `pytest -m postgres` sobre la base desechable con pgvector.
- **SC-003**: `uv run ruff check src/`, `pytest`, `-m src.sla_calculator` y la auditoría de
  triaje pasan, y la auditoría no cambia su salida.
- **SC-004**: `git diff` sobre `src/domain/` está vacío.

## Supuestos

- La imagen de base del runtime incluye la extensión `vector` (pgvector ≥ 0.5).
- El usuario de la base tiene permiso para `CREATE EXTENSION` en la base de la aplicación.
- `langchain-google-genai` acepta `output_dimensionality` en el constructor de
  `GoogleGenerativeAIEmbeddings`; se verifica en la implementación contra la versión fijada
  en `uv.lock`.

## Dependencias

### De gobernanza (abiertas, bloqueantes)

- **D-G1**: `pgvector`, `langchain-google-genai` y `langgraph` ya están en `pyproject.toml`
  sin ADR. El Art. 3.2 y T5 exigen uno que registre el almacén vectorial, el proveedor de
  embeddings y su confinamiento a `src/adapters/outbound/`.
- **D-G2**: enviar títulos y `raw_text` de incidentes a la API de Google es una salida de
  datos a un tercero. Debe aceptarse explícitamente en un ADR (o en el mismo de D-G1),
  incluida la política de qué pasa con datos sensibles en el texto.
- **D-G3**: `docker-compose.yml` cambió la imagen de `db` y `db-test` de `postgres:16-alpine`
  (fijada por ADR-004) a `pgvector/pgvector:pg16` y publica `db` en loopback. Spec 004
  (FR-017, RNF-003, RNF-004, E15) quedó enmendada, pero hace falta un ADR que reemplace
  parcialmente ADR-004.

La implementación se hizo con D-G1 a D-G3 abiertas, por decisión del usuario del
2026-11-29. Mientras sigan abiertas, el criterio F4 (f) no se cumple para esta
funcionalidad.

### Técnicas

- `pgvector` (paquete Python): `register_vector` para el tipo `vector` en psycopg 3.
- `langchain-google-genai`: `GoogleGenerativeAIEmbeddings` y la interfaz `Embeddings` de
  `langchain_core`.

## Preguntas abiertas

- ¿El umbral `0.45` es adecuado para `gemini-embedding-001` a 768 dimensiones? Debe
  calibrarse con `data/sample_incidents.json` antes de fijarlo; podría pasar a ser
  configurable.
- ~~¿Conviene usar el tipo de tarea `SEMANTIC_SIMILARITY`?~~ Resuelta en la implementación:
  sí, porque se comparan incidentes con incidentes. El proveedor por defecto la fija para
  indexar y para buscar.
- ¿Debe existir una operación de reindexación para el seed y los incidentes previos?
