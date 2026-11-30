# Especificación de funcionalidad: Verificación de posibles duplicados con LangGraph

**Rama de la funcionalidad**: `007-langgraph-duplicate-verification`

**Creado**: 2026-11-29

**Estado**: Borrador para revisión. Se escribe **antes** de implementar (Constitución F1).
Quedan abiertas las dependencias de gobernanza D-G1 a D-G6 (ver «Dependencias»).

**Entrada**: Descripción del usuario (2026-11-29), con los ajustes acordados ese mismo día:

1. `src/adapters/outbound/langgraph_duplicate_detector.py`: `LangGraphDuplicateDetector`,
   un `StateGraph` de LangGraph con estado tipado, tres nodos (`retrieve_candidates`,
   `verify_duplicates`, `fallback_heuristic`) y un enrutador condicional
   (`route_after_retrieval`). `verify_duplicates` usa `ChatGoogleGenerativeAI` con
   `.with_structured_output(...)` para separar duplicados reales de falsos positivos del
   mismo componente. `HeuristicDuplicateDetector` es el respaldo determinista por
   `duplicate_group_key`.
2. `IncidentService` acepta opcionalmente `semantic_store` y `duplicate_detector`, indexa el
   incidente creado y expone `search_similar_incidents(...)`, publicado como herramienta MCP.
3. `src/adapters/outbound/factory.py` gana `create_incident_service()`, que compone
   PostgreSQL + pgvector + LangGraph cuando hay `DATABASE_URL` `postgresql://…` y
   `GEMINI_API_KEY`, y `HeuristicDuplicateDetector` en cualquier otro caso.

**Decisiones del usuario (2026-11-29)**, que esta especificación fija:

| Tema | Decisión |
|---|---|
| Rol del LLM | Solo filtra `possible_duplicates`. `is_duplicate` y `duplicate_of` siguen saliendo solo de la clave (spec 003, spec 006 FR-012). |
| `strategy` | Solo en el log, no en el contrato público. |
| Umbral de recuperación | `min_similarity = 0.50` en el detector LangGraph. |
| Indexación | La hace `IncidentService` tras `add_incident`. Un fallo va al log y no aborta el registro. |
| Composición | `factory.create_incident_service()` lee el entorno y arma el servicio (desviación D-G5). |
| `snippet` | Hasta 160 caracteres de `raw_text`. Solo lo publica la herramienta nueva. |
| Canales de la búsqueda | Solo MCP. |
| Modelo de chat | `gemini-3.5-flash-lite`, configurable con `GEMINI_CHAT_MODEL`. |

**Respaldo**: Constitución (`docs/constitution.md`), Art. 1.3 (determinismo), 1.11 (la clave
de grupo la calcula el dominio), 2.1, 2.3 y 2.4 (puertos y fronteras), 2.8 y III.5 (raíz de
composición), 3.2 (dependencias solo con ADR). Amplía spec 006 (puertos semánticos) y
spec 005 (canal MCP).

**Autoridad**: subordinada a la Constitución, que prevalece sobre esta especificación,
sobre los ADR y sobre el código.

---

## Resumen

Spec 006 añadió `possible_duplicates`: incidentes activos con texto parecido, recuperados
por similitud coseno. Esa señal confunde con frecuencia incidentes distintos **del mismo
componente**. «El checkout no cobra con tarjeta» y «el checkout tarda en cargar el
carrito» comparten vocabulario y superan el umbral, aunque son fallas distintas.

Esta funcionalidad añade una **verificación** con un LLM: el detector recupera candidatos y
le pide a Gemini que conserve solo los que describen la misma falla o la misma causa raíz
probable. La verificación solo puede **quitar** candidatos, nunca añadirlos. Y nunca toca la
señal exacta de spec 003.

El flujo es un grafo de LangGraph con atajos y respaldo:

- Si no hay candidatos, no se llama al LLM.
- Si falla el almacén vectorial o el LLM, el resultado cae a la señal determinista por clave.

Además, la búsqueda semántica pasa a ser una operación propia, solo por MCP:
`search_similar_incidents`.

## Escenarios de usuario y pruebas

Todas las pruebas corren **sin red ni clave de Gemini**:

- El puerto semántico es el doble en memoria de spec 006 (`InMemorySemanticSearch` con
  `FakeEmbeddings`) o un doble que falla.
- El LLM se sustituye por un **verificador falso** inyectado en `LangGraphDuplicateDetector`.
  Recibe la misma entrada estructurada que el modelo real y devuelve una lista de ids
  programada por la prueba. También puede lanzar una excepción o tardar más que el límite.
- El verificador falso cuenta sus llamadas, para comprobar el atajo sin LLM.

### Historia 1 — El LLM descarta falsos positivos (Prioridad: P1)

Un operador registra un incidente y quiere ver como posibles duplicados solo los que de
verdad describen el mismo problema.

**Prueba independiente**: servicio compuesto con `InMemoryIncidentRepository`, reloj fijo,
`InMemorySemanticSearch` como `semantic_store` y `LangGraphDuplicateDetector` con el
verificador falso.

**Escenarios de aceptación**:

- **E1 — Un candidato confirmado por el LLM se propone**
  - **Given** un incidente activo `INC-LG-1` («el checkout no cobra a los clientes»),
  - **And** un verificador que confirma `INC-LG-1`,
  - **When** se registra `INC-LG-2` («el checkout no cobra a ningún cliente»),
  - **Then** `possible_duplicates` es exactamente `[INC-LG-1]` con `similarity_score ≥ 0.50`,
  - **And** `semantic_search` es `"enabled"` e `is_duplicate` es `false`,
  - **And** el verificador se llamó una vez y el log registra `strategy=llm_verified`.

- **E2 — Un falso positivo del mismo componente se descarta**
  - **Given** dos incidentes activos `INC-LG-3` e `INC-LG-4`, ambos sobre el umbral para el
    nuevo reporte,
  - **And** un verificador que solo confirma `INC-LG-3`,
  - **When** se registra el nuevo reporte,
  - **Then** `possible_duplicates` contiene `INC-LG-3` y no contiene `INC-LG-4`,
  - **And** se mantiene el orden de spec 006 FR-003 entre los confirmados.

- **E3 — El LLM no puede inventar ni repetir ids**
  - **Given** un verificador que devuelve un id que no estaba entre los candidatos, el propio
    `incident_id` nuevo y un id que ya está en `duplicate_of`,
  - **When** se registra el reporte,
  - **Then** ninguno de esos ids aparece en `possible_duplicates`,
  - **And** `duplicate_of` es el mismo que calcularía `find_open_duplicates`.

- **E4 — La señal exacta no depende del LLM**
  - **Given** un incidente activo con la misma `duplicate_group_key` que el nuevo
    (`INC-2001`, `payment-availability`),
  - **And** un verificador que rechaza todos los candidatos,
  - **When** se registra el reporte,
  - **Then** `is_duplicate` es `true` y `duplicate_of` contiene `INC-2001`.

### Historia 2 — Atajo y respaldo (Prioridad: P1)

El registro no puede pagar una llamada al LLM cuando no hace falta, ni fallar cuando el
LLM o el almacén vectorial no responden.

**Escenarios de aceptación**:

- **E5 — Sin candidatos no se llama al LLM**
  - **Given** un índice sin incidentes parecidos al nuevo (todos bajo `0.50`),
  - **When** se registra el reporte,
  - **Then** `possible_duplicates` es `[]` y `semantic_search` es `"enabled"`,
  - **And** el verificador tiene **0** llamadas y el log registra
    `strategy=semantic_short_circuit`,
  - **And** `duplicate_of` conserva los duplicados por clave, si los hay.

- **E6 — Un fallo del almacén vectorial cae al respaldo**
  - **Given** un puerto semántico que lanza `SemanticSearchUnavailableError` al buscar,
  - **When** se registra un incidente que es duplicado exacto de `INC-2001`,
  - **Then** el incidente queda guardado, `is_duplicate` es `true` con `INC-2001`,
  - **And** `possible_duplicates` es `[]`, `semantic_search` es `"unavailable"`,
  - **And** el verificador tiene 0 llamadas y el log registra `strategy=heuristic_fallback`.

- **E7 — Una excepción del LLM cae al respaldo**
  - **Given** candidatos sobre el umbral y un verificador que lanza una excepción cuyo
    mensaje contiene el texto del incidente,
  - **When** se registra el reporte,
  - **Then** la respuesta es la del respaldo (igual que E6),
  - **And** ningún registro de log contiene el título, el `raw_text`, la clave ni el mensaje
    de la excepción, solo su tipo.

- **E8 — Un LLM que tarda más del límite cae al respaldo**
  - **Given** un verificador que tarda más que `llm_timeout_seconds` (la prueba usa un límite
    de 0.2 s),
  - **When** se registra el reporte,
  - **Then** la creación termina en menos de 1 s con la respuesta del respaldo.

- **E9 — Sin clave de API el nodo de verificación cae al respaldo**
  - **Given** un `LangGraphDuplicateDetector` sin verificador inyectado y con `api_key` vacía,
  - **When** se registra un reporte con candidatos,
  - **Then** la respuesta es la del respaldo y no se intenta ninguna conexión de red.

### Historia 3 — Indexación desde el servicio (Prioridad: P1)

**Escenarios de aceptación**:

- **E10 — El servicio indexa antes de detectar**
  - **Given** un servicio con `semantic_store` y el detector LangGraph,
  - **When** se registran dos reportes parecidos seguidos,
  - **Then** el segundo ve al primero como candidato,
  - **And** cada creación indexa exactamente una vez (el doble cuenta las llamadas a
    `embed_documents`).

- **E11 — Un fallo al indexar no aborta el registro**
  - **Given** un `semantic_store` que lanza `SemanticSearchUnavailableError` al indexar,
  - **When** se registra un incidente,
  - **Then** el incidente queda guardado y la creación responde como hoy (`201` / exit `0`),
  - **And** hay un registro `WARNING` en `incidentops.semantic` con solo el `incident_id` y el
    tipo de la excepción.

- **E12 — Sin `semantic_store` ni detector, Semana 2 no cambia**
  - **Given** `IncidentService(clock, repository, id_generator)` sin argumentos nuevos,
  - **When** se registra un incidente,
  - **Then** el cuerpo es byte a byte el de spec 003 + spec 006 (`possible_duplicates: []`,
    `semantic_search: "disabled"`) y no se indexa nada.

### Historia 4 — Búsqueda por similitud desde un asistente MCP (Prioridad: P2)

Un asistente conectado por MCP quiere buscar incidentes parecidos a un texto libre sin
registrar uno nuevo.

**Prueba independiente**: `create_mcp_server` sobre un servicio con `InMemorySemanticSearch`
como `semantic_store`, invocado con `call_tool` como en spec 005.

**Escenarios de aceptación**:

- **E13 — La herramienta devuelve coincidencias con snippet**
  - **Given** dos incidentes indexados, uno activo y uno resuelto, parecidos a la consulta,
  - **When** se invoca `search_similar_incidents(query=…, limit=5, only_open=True)`,
  - **Then** el resultado es `{"query_limit": 5, "only_open": true, "total": 1, "matches": [...]}`
    con el activo,
  - **And** cada elemento tiene exactamente `incident_id`, `title`, `component`, `status`,
    `similarity_score` y `snippet`, con `snippet` de como máximo 160 caracteres.

- **E14 — Entradas inválidas se rechazan con código y campo**
  - **When** se invoca con `query` vacía o en blanco, con `limit <= 0` o con `limit > 50`,
  - **Then** la herramienta falla con `error [invalid_payload] query: …` o
    `error [invalid_payload] limit: …`,
  - **And** el puerto semántico no se llama.

- **E15 — Sin almacén vectorial la herramienta lo dice**
  - **Given** un servicio sin `semantic_store` (SQLite o sin `GEMINI_API_KEY`),
  - **When** se invoca la herramienta con una consulta válida,
  - **Then** falla con `error [semantic_search_disabled] …`,
  - **And** con un `semantic_store` caído falla con `error [semantic_search_unavailable] …`.

- **E16 — La herramienta se describe por completo**
  - **Given** la lista de herramientas del servidor,
  - **Then** hay **seis** herramientas, `search_similar_incidents` la última,
  - **And** su descripción contiene `Funcionamiento y efectos` (similitud coseno, umbral y
    orden), `Args` (`query`, `limit`, `only_open`), `Returns` (los seis campos) y `Errors`,
  - **And** se anuncia como solo lectura e idempotente.

### Historia 5 — Composición por entorno (Prioridad: P2)

**Escenarios de aceptación**:

- **E17 — Con PostgreSQL y clave se compone LangGraph**
  - **Given** `DATABASE_URL=postgresql://…` (inalcanzable) y `GEMINI_API_KEY` no vacía,
  - **When** se llama a `create_incident_service(require_health=False)`,
  - **Then** el servicio tiene `PostgresIncidentRepository`, `PgVectorIncidentSemanticStore`
    como `semantic_store` y `LangGraphDuplicateDetector` como detector,
  - **And** no se abrió ninguna conexión de red.

- **E18 — Sin clave o con SQLite se compone el respaldo**
  - **Given** `DATABASE_URL` sin definir, `sqlite:///<ruta>`, o PostgreSQL con
    `GEMINI_API_KEY` vacía,
  - **When** se llama a `create_incident_service()`,
  - **Then** el detector es `HeuristicDuplicateDetector`, no hay `semantic_store`,
  - **And** el proceso no importó `langgraph`, `langchain_*` ni `pgvector` (subproceso
    aislado, como en spec 006 RNF-005).

### Trazabilidad de escenarios

| Escenario | Prueba (`tests/test_spec_007_langgraph_duplicates.py`) | Requisitos |
|---|---|---|
| E1 | `test_bdd_e1_candidato_confirmado_se_propone` | FR-001, FR-003, FR-005 |
| E2 | `test_bdd_e2_falso_positivo_se_descarta` | FR-005, FR-006 |
| E3 | `test_bdd_e3_llm_no_inventa_ids` | FR-006, RNF-004 |
| E4 | `test_bdd_e4_senal_exacta_independiente` | FR-002 |
| E5 | `test_bdd_e5_sin_candidatos_sin_llm` | FR-004 |
| E6 | `test_bdd_e6_fallo_vectorial_respaldo` | FR-007 |
| E7 | `test_bdd_e7_excepcion_llm_respaldo` | FR-007, RNF-002 |
| E8 | `test_bdd_e8_timeout_llm_respaldo` | FR-007, RNF-003 |
| E9 | `test_bdd_e9_sin_clave_respaldo` | FR-007 |
| E10 | `test_bdd_e10_servicio_indexa_una_vez` | FR-009 |
| E11 | `test_bdd_e11_fallo_al_indexar_no_aborta` | FR-009, RNF-002 |
| E12 | `test_bdd_e12_compatibilidad_semana_2` | FR-010 |
| E13 | `test_bdd_e13_herramienta_con_snippet` | FR-011, FR-012 |
| E14 | `test_bdd_e14_entradas_invalidas` | FR-011 |
| E15 | `test_bdd_e15_sin_almacen_vectorial` | FR-011 |
| E16 | `test_bdd_e16_herramienta_descrita` | FR-013 |
| E17 | `test_bdd_e17_composicion_langgraph` | FR-014 |
| E18 | `test_bdd_e18_composicion_respaldo` | FR-014, RNF-005 |

Pruebas de requisito sin escenario:

| Prueba | Requisito |
|---|---|
| `test_fr008_heuristico_conforme_al_puerto` | FR-008 |
| `test_fr012_snippet_paridad_postgres` (marcador `postgres`) | FR-012 |
| `test_rnf001_dominio_intacto` (ya existe en `tests/test_arquitectura.py`) | RNF-001 |
| `test_rnf006_langgraph_confinado` (en `tests/test_arquitectura.py`) | RNF-006 |

### Casos borde

- **Reporte sin `duplicate_group_key`**: `duplicate_of` es `()` y el grafo corre igual.
- **Todos los candidatos rechazados**: `possible_duplicates: []` con `semantic_search:
  "enabled"`. El LLM respondió, así que la búsqueda no está «no disponible».
- **Candidatos que ya están en `duplicate_of`**: se quitan **antes** de llamar al LLM. Si
  después del filtro no queda ninguno, se toma el atajo de E5.
- **Respuesta estructurada inválida** (no se ajusta al esquema, o lista vacía con un formato
  distinto): cuenta como excepción y cae al respaldo.
- **El LLM ve 0 candidatos**: nunca ocurre; el enrutador lo impide.
- **Latencia de la creación**: en el peor caso, indexar (5 s) + buscar (5 s) + verificar
  (10 s). Se acepta para este corte; las pruebas fijan límites cortos.
- **Incidentes previos a spec 006**: siguen sin indexar (spec 006, «Fuera de alcance»).

## Requisitos

### Estado del grafo y nodos (`src/adapters/outbound/langgraph_duplicate_detector.py`)

```python
class DuplicateGraphState(TypedDict, total=False):
    incident_id: str
    title: str
    raw_text: str
    duplicate_group_key: Optional[str]
    duplicate_of: Tuple[str, ...]                # señal exacta, calculada antes del grafo
    candidates: List[SimilarIncidentMatch]       # recuperados y sin los de duplicate_of
    verified: Tuple[SimilarIncidentMatch, ...]   # confirmados por el LLM
    error: Optional[str]                         # nombre del tipo de excepción, nunca su mensaje
    strategy: Literal["llm_verified", "semantic_short_circuit", "heuristic_fallback"]
```

```
START → retrieve_candidates ─┬─ error ───────────→ fallback_heuristic → END
                             ├─ sin candidatos ──→ END  (semantic_short_circuit)
                             └─ con candidatos ──→ verify_duplicates ─┬─ ok ────→ END (llm_verified)
                                                                      └─ fallo ─→ fallback_heuristic → END
```

### Requisitos funcionales

- **FR-001**: `LangGraphDuplicateDetector(repository, semantic_search, verifier=None, *,
  api_key, model, llm_timeout_seconds=10.0)` DEBE implementar `DuplicateDetectorPort`. El
  grafo se compila una vez, en el constructor.
- **FR-002**: Antes de entrar en el grafo, el detector DEBE calcular `duplicate_of` con
  `repository.find_open_duplicates` (o `()` sin clave). Ningún nodo lo modifica. Un
  `StoreUnavailableError` se propaga, igual que en spec 006.
- **FR-003**: `retrieve_candidates` DEBE llamar a
  `search_similar(semantic_text(title, raw_text), limit=min(50, 5 + len(duplicate_of)),
  only_open=True, exclude_incident_id=incident_id, min_similarity=0.50)` y quitar los ids
  de `duplicate_of`.
  - Se usa `semantic_text` y no `f"{title}\n{raw_text}"`, por spec 006 FR-006.
  - El límite se amplía por el mismo motivo que en spec 006 FR-009.
- **FR-004**: `route_after_retrieval` DEBE enrutar así:
  - con `error`, a `fallback_heuristic`;
  - con `len(candidates) == 0`, a `END` con `strategy="semantic_short_circuit"`;
  - en otro caso, a `verify_duplicates`.
- **FR-005**: `verify_duplicates` DEBE pedir al verificador los ids que describen **la misma
  falla o la misma causa raíz probable** que el incidente nuevo, y rechazar los que solo
  comparten componente o vocabulario. Debe hacer una sola llamada por creación.
  - **Entrada** del verificador: `title` y `raw_text` del incidente nuevo; de cada candidato,
    `incident_id`, `title`, `component`, `status`, `similarity_score` y `snippet`.
  - **Verificador por defecto**: `ChatGoogleGenerativeAI(model=…, google_api_key=…,
    temperature=0).with_structured_output(_DuplicateVerdict)`. `_DuplicateVerdict` es un
    modelo Pydantic privado del adaptador con `duplicate_ids: list[str]`.
- **FR-006**: El resultado DEBE ser la intersección, en el orden de los candidatos (spec 006
  FR-003), de los ids devueltos por el verificador con los ids candidatos, con un tope de 5.
  Los ids desconocidos, repetidos o del propio incidente se ignoran.
- **FR-007**: El grafo DEBE pasar a `fallback_heuristic` en cuatro casos:
  - cualquier excepción del verificador;
  - verificador que supera `llm_timeout_seconds` (se ejecuta en un pool de hilos con
    `future.result(timeout=…)`, igual que los embeddings);
  - respuesta estructurada inválida;
  - `api_key` vacía sin verificador inyectado.

  `fallback_heuristic` DEBE delegar en `HeuristicDuplicateDetector` y devolver
  `possible_duplicates=()`, `semantic_search="unavailable"` y
  `strategy="heuristic_fallback"`. `detect_open_duplicates` nunca lanza por la parte
  semántica (spec 006 FR-007).
- **FR-008**: `HeuristicDuplicateDetector(repository)` DEBE implementar
  `DuplicateDetectorPort` usando solo `find_open_duplicates`, con
  `semantic_search="disabled"`. Vive en su propio módulo,
  `src/adapters/outbound/heuristic_duplicate_detector.py`, que no importa LangGraph, para
  cumplir RNF-005.
- **FR-009**: `IncidentService.__init__(clock, repository, id_generator=None,
  duplicate_detector=None, *, semantic_store=None)` acepta `semantic_store` solo como
  argumento por nombre. Si está configurado, `create_incident` DEBE seguir este orden:
  1. `add_incident`;
  2. `semantic_store.index_incident(...)`;
  3. el detector.

  Esto enmienda el orden de spec 006 FR-008 para esta composición. Un fallo al indexar DEBE
  registrarse con `logging` en `incidentops.semantic` (nivel `WARNING`, solo `incident_id` y
  el tipo de la excepción) y no aborta el registro. Un detector compuesto junto con
  `semantic_store` NO DEBE indexar por su cuenta. `SemanticDuplicateDetector` sigue
  indexando solo cuando se usa sin `semantic_store`, como en spec 006.
- **FR-010**: Sin `semantic_store` ni `duplicate_detector`, `create_incident` DEBE
  comportarse exactamente como hoy: `find_open_duplicates` y `semantic_search: "disabled"`.
  Las pruebas de spec 001–006 no cambian, salvo la lista de herramientas MCP (FR-013).
- **FR-011**: `IncidentService.search_similar_incidents(query, limit=5, only_open=True)`:
  - DEBE validar antes de llamar al puerto. `query` vacía o en blanco →
    `ValidationError("invalid_payload", …, "query")`. `limit` que no sea entero en `1..50` →
    `ValidationError("invalid_payload", …, "limit")`.
  - Sin `semantic_store` → `SemanticSearchDisabledError` (subclase de
    `SemanticSearchUnavailableError`).
  - Con el puerto caído → `SemanticSearchUnavailableError`.
  - Usa `min_similarity=0.50`, sin `exclude_incident_id`, y devuelve un
    `SimilarIncidentsResult` que `similar_incidents_to_contract()` proyecta.
- **FR-012**: `SimilarIncidentMatch` DEBE ganar `snippet: str = ""` al final (compatible con
  la construcción posicional actual). Es el prefijo de `raw_text` de como máximo 160
  caracteres.
  - PostgreSQL lo calcula en SQL con `left(raw_text, 160)` en las cuatro consultas de
    búsqueda. El doble en memoria usa `raw_text[:160]`. Ambos cuentan caracteres, no bytes.
  - `creation_to_contract` NO lo publica: el cuerpo de creación de spec 006 no cambia.
- **FR-013**: El canal MCP DEBE exponer una sexta herramienta,
  `search_similar_incidents(query: str, limit: int = 5, only_open: bool = True) ->
  dict[str, Any]`, anotada como solo lectura, idempotente y sin mundo abierto.
  - Su docstring sigue el formato de spec 005 E11: `Funcionamiento y efectos` (similitud
    coseno `1 − distancia`, umbral `0.50`, orden por similitud y luego id, sin efectos),
    `Args`, `Returns` (los seis campos de cada elemento) y `Errors` (`invalid_payload` sobre
    `query`/`limit`, `semantic_search_disabled`, `semantic_search_unavailable`).
  - `_invoke` traduce `SemanticSearchDisabledError` → `semantic_search_disabled` y
    `SemanticSearchUnavailableError` → `semantic_search_unavailable`.
  - Esto **enmienda spec 005** FR-002, E9, E11 y E12 («cinco» → «seis» herramientas). Hay
    que actualizar `TOOLS` en `tests/test_spec_005_mcp_channel.py`.
- **FR-014**: `create_incident_service(now=None, *, require_health=True)` en
  `src/adapters/outbound/factory.py` DEBE leer `DATABASE_URL`, `GEMINI_API_KEY`,
  `GEMINI_EMBEDDING_MODEL` y `GEMINI_CHAT_MODEL`, y componer:

  | Entorno | Repositorio | `semantic_store` | Detector |
  |---|---|---|---|
  | `postgresql://…` + clave no vacía | `PostgresIncidentRepository` | `PgVectorIncidentSemanticStore` | `LangGraphDuplicateDetector` (`gemini-3.5-flash-lite` por defecto) |
  | `postgresql://…` sin clave | `PostgresIncidentRepository` | — | `HeuristicDuplicateDetector` |
  | SQLite (por defecto o archivo) | `SQLiteIncidentRepository` | — | `HeuristicDuplicateDetector` |

  `main.build_service` delega en ella cuando no recibe `repository`, y conserva su firma y
  su comportamiento con `repository` inyectado. `main.build_semantic_search` se mantiene
  (lo usan las pruebas de spec 006) y comparte la lógica con la fábrica. Los errores de URL
  siguen nombrando solo el esquema.

### Requisitos no funcionales

- **RNF-001**: `src/domain/` NO DEBE cambiar.
- **RNF-002**: Ningún registro ni mensaje de error DEBE contener títulos, `raw_text`,
  `snippet`, la consulta, la respuesta del LLM, `GEMINI_API_KEY` ni `DATABASE_URL`. La
  línea de log del detector lleva solo `incident_id`, `strategy`, número de candidatos,
  número de confirmados y duración en ms.
- **RNF-003**: La llamada al verificador DEBE acotarse a `llm_timeout_seconds` (10 s por
  defecto). Al vencer, el hilo se abandona y el grafo sigue por el respaldo.
- **RNF-004**: El texto de los incidentes va al LLM como **datos**, delimitado y separado de
  las instrucciones del sistema. FR-006 garantiza que una inyección en `raw_text` solo pueda
  quitar candidatos, nunca añadirlos ni tocar `duplicate_of`.
- **RNF-005**: Las invocaciones con SQLite o sin clave NO DEBEN importar `langgraph`,
  `langchain_*` ni `pgvector`. La fábrica importa `langgraph_duplicate_detector` de forma
  perezosa, y ese módulo importa `ChatGoogleGenerativeAI` solo al construir el verificador
  por defecto.
- **RNF-006**: `langgraph`, `langchain_core` y `langchain_google_genai` siguen confinados a
  `src/adapters/outbound/` y `tests/`. Pydantic aparece en `src/adapters/outbound/` solo
  como esquema privado de salida estructurada (desviación D-G6).

### Contrato observable de `search_similar_incidents`

```json
{
  "query_limit": 5,
  "only_open": true,
  "total": 1,
  "matches": [
    {"incident_id": "INC-2001", "title": "…", "component": "payments",
     "status": "OPEN", "similarity_score": 0.8731,
     "snippet": "La pasarela de pagos está caída…"}
  ]
}
```

El cuerpo de creación de spec 003 + spec 006 **no cambia**.

### Decisiones de alcance

- **El LLM es consultivo y solo resta.** Motivo: Art. 1.3 (determinismo) y 1.11 (la clave la
  calcula el dominio). El LLM puede cambiar de versión, así que no se le deja decidir
  `is_duplicate`.
- **`strategy` no forma parte del contrato.** Publicarlo obligaría a cambiar los tres canales
  (spec 006 FR-010) y las pruebas de Semana 2 que comparan el cuerpo completo.
- **Umbral 0.50 solo en el detector LangGraph y en la herramienta.** `SemanticDuplicateDetector`
  mantiene 0.45 (spec 006 FR-009), que solo se aplica cuando se compone sin `semantic_store`.
- **La búsqueda solo por MCP.** REST y CLI no ganan endpoint ni subcomando en este corte. Esto
  levanta para MCP la decisión de spec 006 «Sin búsqueda semántica expuesta como operación
  propia».

### Fuera de alcance

- `langgraph_triage_agent` y cualquier otro agente.
- Publicar `strategy` o `snippet` en la respuesta de creación.
- `search_similar_incidents` por REST o CLI.
- Reindexación masiva y cambio de estado con reindexación.
- Caché de veredictos del LLM.

## Criterios de éxito

- **SC-001**: E1–E18 pasan sin red ni clave de Gemini.
- **SC-002**: `pytest -m postgres` pasa, incluida la paridad del `snippet` (FR-012) y E10–E12
  de spec 006.
- **SC-003**: `uv run ruff check src/`, `pytest`, `-m src.sla_calculator` y la auditoría de
  triaje pasan, y la auditoría no cambia su salida.
- **SC-004**: `git diff` sobre `src/domain/` está vacío. Las pruebas de spec 001–006 solo
  cambian en la lista `TOOLS` de spec 005.

## Supuestos

- `langgraph` (≥ 1.2, fijado en `uv.lock`) ofrece `StateGraph`, `START`, `END` y
  `add_conditional_edges` con estado `TypedDict`. Se verifica contra la versión instalada.
- `langchain-google-genai` (≥ 4.4) admite `ChatGoogleGenerativeAI(...).with_structured_output`
  con un modelo Pydantic.
- El modelo `gemini-3.5-flash-lite` está disponible para la clave del usuario. Si no lo está,
  `GEMINI_CHAT_MODEL` permite cambiarlo sin tocar código.

## Dependencias

### De gobernanza (abiertas)

- **D-G1 a D-G3**: heredadas de spec 006 (ADR del stack semántico, salida de datos a Google,
  imagen pgvector).
- **D-G4**: enviar el título y el `raw_text` del incidente nuevo, y el título y el `snippet`
  de los candidatos, a un **modelo de chat** de Google amplía la salida de datos de D-G2. El
  mismo ADR debe cubrirlo.
- **D-G5**: `factory.create_incident_service()` lee el entorno y arma `IncidentService` fuera
  de `src/main.py`. Contradice el Art. 2.8 y el III.5 (solo la raíz de composición conoce el
  entorno y ensambla) y el docstring actual de `factory.py`. Fue decisión del usuario del
  2026-11-29. Hace falta un ADR que amplíe la raíz de composición, o mover la función a
  `src/main.py`.
- **D-G6**: Pydantic en `src/adapters/outbound/` contradice T2 («Pydantic solo en los esquemas
  de `src/adapters/inbound/api/`»). Alternativa sin desviación: `with_structured_output` con
  un esquema JSON o un `TypedDict` (ver «Preguntas abiertas»).

Mientras sigan abiertas, el criterio F4 (f) no se cumple para esta funcionalidad, y
`AGENTS.md` lo registra como desviación.

### Técnicas

- `langgraph`: `StateGraph`, `START`, `END`.
- `langchain-google-genai`: `ChatGoogleGenerativeAI`.

## Preguntas abiertas

- ¿Se usa un `TypedDict` o un esquema JSON en lugar de Pydantic para el veredicto y se cierra
  D-G6 sin ADR?
- ¿El umbral `0.50` es adecuado para `gemini-embedding-001`? Igual que en spec 006, debe
  calibrarse con `data/sample_incidents.json`.
- ¿Debe el respaldo conservar los candidatos sin verificar (con `semantic_search: "enabled"`)
  en lugar de devolver `[]`? Esta especificación sigue el enunciado: el respaldo es solo la
  señal por clave.
