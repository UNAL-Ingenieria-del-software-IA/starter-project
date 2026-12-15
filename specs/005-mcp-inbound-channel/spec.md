# Especificación de funcionalidad: Canal MCP para asistentes LLM

**Rama de la funcionalidad**: `005-mcp-inbound-channel`

**Creado**: 2026-11-29

**Estado**: Implementada antes de especificarse (commit `9fa3f49`, 2026-11-29). Esta
especificación es **retroactiva**: incumple la secuencia de F1 (especificación → plan →
tareas → implementación) y lo deja registrado. Las dependencias de gobernanza D-G1 y D-G2
siguen abiertas (ver «Dependencias»).

**Entrada**: Descripción del usuario: "Tercer adaptador primario MCP en
`src/adapters/inbound/mcp_server.py` con el SDK oficial de MCP v2 (`MCPServer`) que delegue
exclusivamente en `IncidentService`, envíe los diagnósticos solo a `stderr`, exponga
`triage_incident`, `create_incident`, `get_active_incidents_summary`,
`evaluate_incident_sla` y `check_health` con docstrings detallados y arranque con
`mcp.run()` sobre stdio."

**Respaldo**: Constitución 3.2.0 (`.specify/memory/constitution.md`), Principios 2.4, 2.5
y 2.7 (el canal MCP ya está previsto y debe dar la misma clasificación que REST y CLI),
3.4 y IV; restricciones T4 y T5. Contratos de cuerpo heredados de spec 001 §5.2, spec 002,
spec 003 y spec 004.

**Autoridad**: subordinada a la Constitución, que prevalece sobre esta especificación,
sobre los ADR y sobre el código.

---

## Resumen

Un asistente basado en un modelo de lenguaje (Claude Desktop, Claude Code u otro cliente
MCP) puede usar IncidentOps directamente: clasificar un reporte, registrar un incidente,
consultar los incidentes activos, auditar el SLA de uno de ellos y comprobar si el almacén
responde. Lo hace por el protocolo MCP sobre la entrada y salida estándar de un proceso
local, sin red ni puertos.

El canal no añade reglas. Cada herramienta es una traducción del caso de uso que ya
comparten REST y CLI, y devuelve exactamente el mismo cuerpo JSON. Lo nuevo es lo que el
modelo necesita para usarlo bien: cada herramienta describe qué hace, si modifica estado,
qué espera, qué devuelve y cómo falla, y los errores llegan como texto que el modelo puede
leer y corregir.

## Escenarios de usuario y pruebas

### Historia 1 — Consultar y registrar incidentes desde un asistente (Prioridad: P1)

Un operador conversa con su asistente y le pide clasificar un reporte, registrarlo, ver
qué está abierto o saber si un incidente incumple su SLA. El asistente obtiene las mismas
respuestas que daría la API o la terminal.

**Prueba independiente**: se construye el servidor MCP sobre un almacén en memoria con los
incidentes de demostración y un reloj fijo, y se invocan las herramientas en proceso. Las
respuestas se comparan con `--format json` del CLI sobre un almacén equivalente.

**Escenarios de aceptación**:

- **E1 — El asistente recibe el mismo cuerpo que la terminal**
  - **Given** dos almacenes de demostración idénticos y el instante de referencia
    `2026-11-24T09:00:00`,
  - **When** el asistente invoca una herramienta y la terminal ejecuta el subcomando
    equivalente con `--format json`,
  - **Then** el resultado estructurado de la herramienta es idéntico al cuerpo JSON de la
    terminal,
  - **And** el texto de la respuesta es ese mismo JSON.
  - **And** el resumen lleva además `untrusted_content_warning`, exclusivo de este canal.

  | Herramienta | Argumentos | Subcomando |
  |---|---|---|
  | `triage_incident` | `incident_id="INC-X"`, caída total del checkout de pagos «urgente» | `triage` |
  | `get_active_incidents_summary` | `reference_time="2026-11-24T09:00:00"` | `summary` |
  | `get_active_incidents_summary` | `component=" Payment-Gateway "`, `reference_time="2026-11-24T14:00:00Z"` | `summary --component …` |
  | `evaluate_incident_sla` | `incident_id="INC-2001"`, `reference_time="2026-11-24T09:00:00"` | `sla INC-2001` |
  | `create_incident` | `incident_id="INC-PAR-1"`, `created_at="2026-11-24T08:30:00"` | `create …` |
  | `check_health` | — | `health` |

- **E2 — Un incidente registrado se puede auditar en la misma sesión**
  - **Given** un servidor MCP en marcha sobre el almacén de demostración en memoria,
  - **When** el asistente registra un incidente sin identificador y después audita su SLA
    con el identificador devuelto,
  - **Then** el identificador tiene la forma `INC-<HEX8>`,
  - **And** la auditoría encuentra el incidente con estado `OPEN`.

- **E3 — Registrar un incidente avisa de duplicados abiertos**
  - **Given** el almacén de demostración, donde `INC-2001` está abierto como caída de pagos,
  - **When** el asistente registra otro reporte de caída total del gateway de pagos,
  - **Then** la respuesta indica `is_duplicate: true`,
  - **And** `duplicate_of` incluye `INC-2001`, que no se modifica.

- **E4 — Clasificar un reporte no depende del almacén**
  - **Given** un almacén que falla al listar incidentes,
  - **When** el asistente clasifica el reporte «Error 500 en login»,
  - **Then** recibe un resultado con `severity`, `component`, `recommended_team` y `action`.

---

### Historia 2 — Errores que el asistente puede entender y corregir (Prioridad: P1)

Cuando una petición no se puede atender, el asistente necesita saber por qué y qué campo
corregir, sin ver detalles internos del servicio ni credenciales.

**Prueba independiente**: se invocan las herramientas con entradas inválidas y con dobles
del almacén que no responden o fallan de forma inesperada.

**Escenarios de aceptación**:

- **E5 — Un error previsto llega con código y campo**
  - **Given** el almacén de demostración,
  - **When** el asistente invoca una herramienta con una entrada que el caso de uso rechaza,
  - **Then** la respuesta es un error de herramienta,
  - **And** su texto contiene `error [<código>] <campo>:` con el mismo código que usa la
    terminal.

  | Herramienta | Entrada | Código | Campo |
  |---|---|---|---|
  | `evaluate_incident_sla` | `INC-9999` | `incident_not_found` | `incident_id` |
  | `evaluate_incident_sla` | `reference_time="ayer"` | `invalid_timestamp` | `reference_time` |
  | `evaluate_incident_sla` | `reference_time` anterior a la creación | `reference_before_creation` | `reference_time` |
  | `get_active_incidents_summary` | `component="   "` | `invalid_payload` | `component` |
  | `get_active_incidents_summary` | `reference_time="no-es-fecha"` | `invalid_timestamp` | `reference_time` |
  | `triage_incident` | `raw_text="   "` | `invalid_payload` | `reports[0].raw_text` |
  | `triage_incident` | `incident_id="  "` | `invalid_payload` | `incident_id` |
  | `create_incident` | `title=""` | `invalid_payload` | `title` |
  | `create_incident` | `raw_text` de 5 001 caracteres | `invalid_payload` | `raw_text` |
  | `create_incident` | `incident_id="mal id"` | `invalid_payload` | `incident_id` |
  | `create_incident` | `created_at="ayer"` | `invalid_timestamp` | `created_at` |
  | `create_incident` | `incident_id="INC-2001"` (ya existe) | `incident_id_conflict` | `incident_id` |

- **E6 — Un almacén que deja de responder se nombra como tal**
  - **Given** un almacén que pierde la conexión al leer,
  - **When** el asistente audita un SLA o pide el resumen de activos,
  - **Then** recibe el error `error [database_unavailable]`,
  - **And** el texto no menciona la URL de la base ni el motor.

- **E7 — Un fallo inesperado no revela detalles internos**
  - **Given** un almacén que falla con un mensaje interno «fallo simulado del almacén»,
  - **When** el asistente pide el resumen de activos,
  - **Then** recibe `error [internal_error] -: RuntimeError`,
  - **And** el mensaje interno no aparece.

- **E8 — La sonda informa la base caída como resultado**
  - **Given** un almacén que no responde a la sonda,
  - **When** el asistente invoca `check_health`,
  - **Then** recibe como resultado, no como error, el cuerpo exacto
    `{"status": "error", "database": "unavailable"}`.

---

### Historia 3 — Conectar el servidor a un cliente MCP (Prioridad: P2)

Quien configura el asistente arranca el servidor como un proceso local y necesita que el
protocolo funcione sin ruido y que una mala configuración falle de forma clara.

**Prueba independiente**: se arranca `uv run python -X utf8 -m src.adapters.inbound.mcp_server`
como subproceso y se habla JSON-RPC por su entrada y salida estándar. Es la única batería
que necesita un proceso aparte, porque lo que se verifica es justamente el flujo de stdout;
no usa red ni puertos.

**Escenarios de aceptación**:

- **E9 — La salida estándar solo transporta el protocolo**
  - **Given** el servidor arrancado sobre stdio con el almacén de demostración en memoria,
  - **When** un cliente lo inicializa, lista sus herramientas y llama a
    `get_active_incidents_summary`, `evaluate_incident_sla` con `INC-9999` y `check_health`,
  - **Then** cada línea de stdout es un mensaje JSON-RPC 2.0,
  - **And** las seis herramientas (cinco desde la enmienda de spec 007) aparecen en orden, el resumen tiene incidentes activos, la
    auditoría de `INC-9999` es un error y la sonda responde `connected`.

- **E10 — Una configuración inválida impide arrancar sin exponer credenciales**
  - **Given** `DATABASE_URL=mysql://usuario:clave@host/db`,
  - **When** se arranca el servidor,
  - **Then** el proceso termina con código `4`,
  - **And** stdout queda vacío,
  - **And** stderr nombra el esquema `'mysql'` y no contiene `clave`.

---

### Historia 4 — Que el modelo elija bien la herramienta (Prioridad: P2)

El modelo decide qué herramienta usar y cómo llamarla leyendo solo su descripción y sus
anotaciones.

**Escenarios de aceptación**:

- **E11 — Cada herramienta se describe por completo**
  - **Given** el servidor MCP,
  - **When** un cliente lista sus herramientas,
  - **Then** aparecen `triage_incident`, `create_incident`, `get_active_incidents_summary`,
    `evaluate_incident_sla` y `check_health`, en ese orden,
  - **And** cada descripción ocupa al menos diez líneas con las secciones «Funcionamiento y
    efectos», «Args», «Returns» y «Errors»,
  - **And** nombra cada uno de los parámetros de su esquema de entrada.

- **E12 — Solo el registro se anuncia como escritura**
  - **Given** el servidor MCP,
  - **When** un cliente lista sus herramientas,
  - **Then** `create_incident` declara que modifica estado,
  - **And** las demás (`search_similar_incidents` incluida, spec 007) se declaran de solo lectura.

### Trazabilidad de escenarios

| Escenario | Prueba (`tests/test_spec_005_mcp_channel.py`) | Requisitos |
|---|---|---|
| E1 | `test_bdd_e1_mismo_cuerpo_que_la_terminal` | FR-002, FR-003, FR-012 |
| E2 | `test_bdd_e2_registro_visible_en_la_misma_sesion` | FR-004, FR-005 |
| E3 | `test_bdd_e3_registro_avisa_duplicados` | FR-003, FR-004 |
| E4 | `test_bdd_e4_triaje_no_depende_del_almacen` | FR-004 |
| E5 | `test_bdd_e5_error_previsto_con_codigo_y_campo` | FR-007 |
| E6 | `test_bdd_e6_almacen_caido_es_database_unavailable` | FR-008, RNF-002 |
| E7 | `test_bdd_e7_fallo_inesperado_sin_detalles` | FR-009, RNF-002 |
| E8 | `test_bdd_e8_sonda_unavailable_como_resultado` | FR-006 |
| E9 | `test_bdd_e9_stdout_solo_protocolo` | FR-001, RNF-001 |
| E10 | `test_bdd_e10_configuracion_invalida_sale_con_4` | FR-010, RNF-001, RNF-002 |
| E11 | `test_bdd_e11_herramientas_descritas_por_completo` | FR-002, FR-013 |
| E12 | `test_bdd_e12_solo_el_registro_es_escritura` | FR-014 |

Pruebas de requisito sin escenario (mismo archivo):

| Prueba | Requisito |
|---|---|
| `test_fr011_argumento_obligatorio_ausente` | FR-011 |
| `test_fr012_salida_estructurada_sin_envoltorio` | FR-012 |
| `test_rnf001_fuente_sin_print_ni_stdout` | RNF-001 |
| `test_rnf002_registros_solo_con_metadatos` | RNF-002 |
| `test_rnf003_fuente_sin_imports_prohibidos` | RNF-003 |

### Casos borde

- **`incident_id` en `triage_incident`**: es una etiqueta de presentación, como
  `--incident-id` del CLI. Se rechaza si está vacía y no aparece en la salida, porque el
  contrato de triaje no tiene identidad (spec 001 §5.2).
- **Instante sin zona**: se interpreta como hora de Bogotá, igual que en los demás canales.
  Se admite el sufijo `Z`.
- **Almacén en memoria**: el servidor vive toda la sesión del cliente, así que lo registrado
  se conserva mientras el proceso siga en marcha (E2) y se pierde al cerrarlo. Para
  conservarlo hay que usar `sqlite:///<ruta>` o `postgresql://…`.
- **Base caída al arrancar**: el servidor arranca igual (FR-006); `check_health` informa
  `unavailable` y las demás herramientas responden `database_unavailable` mientras dure.
- **Reintento de un registro**: `create_incident` no es idempotente. Si un registro falla
  con `internal_error` después de guardar, reintentar con el mismo `incident_id` devuelve
  `incident_id_conflict`, lo que confirma que existe (spec 003, guardar y después buscar).
- **Prefijo del SDK**: el texto de error empieza con `Error executing tool <nombre>: ` antes
  de `error [<código>] …`. Lo añade el SDK; el canal no lo controla.

## Requisitos

### Requisitos funcionales

- **FR-001**: El canal MCP DEBE arrancar con
  `uv run python -X utf8 -m src.adapters.inbound.mcp_server` y hablar MCP sobre stdio.
- **FR-002**: El canal DEBE exponer exactamente seis herramientas (enmienda de spec 007
  FR-013, 2026-11-29; antes eran cinco), con estos nombres y parámetros:
  - `triage_incident(incident_id: str, raw_text: str)`;
  - `create_incident(title: str, raw_text: str, incident_id: str | None = None, created_at: str | None = None)`;
  - `get_active_incidents_summary(component: str | None = None, reference_time: str | None = None)`;
  - `evaluate_incident_sla(incident_id: str, reference_time: str | None = None)`;
  - `check_health()`;
  - `search_similar_incidents(query: str, limit: int = 5, only_open: bool = True)` (spec 007,
    solo canal MCP).
- **FR-003**: Cada herramienta DEBE delegar en un único caso de uso compartido y devolver
  la misma proyección de contrato que REST y CLI. El canal no reimplementa triaje, SLA ni
  duplicados (Art. 2.4, 2.7).
  - **Enmienda 2026-12-14 (V3)**: `get_active_incidents_summary` añade al cuerpo, y
    `search_similar_incidents` a cada elemento de `matches`, el campo
    `untrusted_content_warning` (str no vacío). Es exclusivo de este canal, porque su cliente
    es un LLM: las proyecciones compartidas, REST y CLI no cambian.
- **FR-004**: Solo `create_incident` DEBE modificar el almacén. `triage_incident` no lo
  consulta; las demás solo lo leen.
  - **Enmienda 2026-12-14 (V3)**: con `INCIDENTOPS_MCP_READONLY` en `1`, `true`, `yes` u `on`
    (apagada por defecto, leída en cada llamada), `create_incident` DEBE rechazarse antes de
    validar o llamar al servicio, con `error [mcp_readonly] -: …` encadenado a un
    `PermissionError`. Nada se guarda ni se indexa.
- **FR-005**: El servidor DEBE construir el servicio una sola vez por proceso, de modo que
  las herramientas de una misma sesión comparten almacén.
- **FR-006**: El servidor DEBE arrancar aunque el almacén no responda (arranque degradado,
  como HTTP en spec 004 FR-019). `check_health` informa la disponibilidad como resultado.
- **FR-007**: Un error previsto del caso de uso DEBE devolverse como error de herramienta
  con el texto `error [<código>] <campo>: <mensaje>`, con los códigos de la terminal:
  `invalid_payload`, `invalid_timestamp`, `reference_before_creation`,
  `incident_not_found` (≈ HTTP 404) e `incident_id_conflict` (≈ HTTP 409).
- **FR-008**: Si el almacén deja de responder durante una herramienta, el error DEBE ser
  `database_unavailable`.
- **FR-009**: Cualquier otro fallo DEBE devolverse como `internal_error` con solo el nombre
  del tipo de excepción.
- **FR-010**: Si la configuración del almacén es inválida al arrancar, el proceso DEBE
  terminar con código `4` y una línea de diagnóstico en stderr que nombre solo el esquema.
- **FR-011**: Los argumentos que no cumplen el esquema de entrada (por ejemplo, un
  obligatorio ausente) DEBEN rechazarse como error de herramienta antes de llegar al caso
  de uso.
- **FR-012**: El resultado estructurado DEBE ser el cuerpo del contrato tal cual, sin
  envoltorio, y el contenido de texto DEBE ser ese mismo JSON. La única adición permitida es
  `untrusted_content_warning` (FR-003).
- **FR-013**: Cada herramienta DEBE describirse en varias líneas con las secciones
  «Funcionamiento y efectos» (qué hace, cuándo usarla, si consulta o persiste), «Args»
  (formato, valores esperados y efecto de cada opcional en `None`), «Returns» (campos
  clave) y «Errors» (códigos posibles).
- **FR-014**: Las herramientas DEBEN anunciar si son de solo lectura: todas salvo
  `create_incident`.

### Requisitos no funcionales

- **RNF-001**: stdout pertenece al protocolo. El canal NO DEBE escribir en él fuera del
  SDK: sin `print` ni `sys.stdout`.
- **RNF-002**: Los registros van a stderr y solo llevan herramienta, resultado y duración.
  Ningún registro ni mensaje de error DEBE contener títulos, `raw_text`, `DATABASE_URL` ni
  partes de ella.
- **RNF-003**: El adaptador solo importa `mcp`, la biblioteca estándar y
  `src.application`. Ruff (`src/adapters/inbound/ruff.toml`) y la prueba de arquitectura
  vetan `sqlite3`, `psycopg`, `pgvector`, librerías de agentes, `src.domain.*` de reglas y
  `src.adapters.outbound`.
- **RNF-004**: El canal es local: transporte stdio, sin red, sin puerto y sin
  autenticación, igual que la API en loopback.
- **RNF-005**: Las invocaciones del CLI y de la API NO DEBEN importar el SDK `mcp`; la raíz
  de composición lo carga solo al construir el servidor.

### Decisiones de alcance

- `create_incident` no expone `status` ni `resolved_at`: un asistente registra incidentes
  nuevos, que nacen `OPEN`. Cargar incidentes ya resueltos sigue siendo cosa de REST y CLI.
- `triage_incident` clasifica un solo reporte con el instante del reloj, sin
  `created_at`; la correlación de lotes queda en REST (`POST /v1/triage`).
- El canal publica solo herramientas: ni recursos ni *prompts* MCP.

### Contrato observable

Los cuerpos son los de spec 001 §5.2 (`{"results": [...]}`), spec 002 (resumen), spec 003
(creación y auditoría de SLA) y spec 004 (sonda). Esta especificación no define cuerpos
nuevos: solo el nombre de cada herramienta, sus argumentos y el texto de los errores.

### Fuera de alcance

- Transportes `sse` y `streamable-http`, y cualquier autenticación.
- Herramientas para cambiar el estado o resolver un incidente (no existe ese caso de uso).
- Agentes, LLM o búsqueda semántica dentro de IncidentOps.

## Criterios de éxito

- **SC-001**: Los seis ejemplos de E1 dan cuerpos idénticos por MCP y por CLI.
- **SC-002**: Una sesión stdio real (E9) no produce en stdout ninguna línea que no sea
  JSON-RPC 2.0.
- **SC-003**: `uv run ruff check src/` y `uv run python -X utf8 -m pytest -v` pasan, y la
  auditoría de triaje no cambia su salida.

## Supuestos

- El cliente MCP habla la versión de protocolo `2025-06-18` o una que el SDK `mcp` 2.3.0
  negocie.
- El cliente arranca el servidor desde la raíz del repositorio, con `uv` disponible.

## Dependencias

### De gobernanza (abiertas)

- **D-G1**: la dependencia `mcp[cli]` está fuera de T2 y no tiene ADR, que T5 exige. El ADR
  de stack pendiente (número sin asignar) debe registrarla con su confinamiento a
  `src/adapters/inbound/` y `tests/`.
- **D-G2**: el Art. 2.5 pide un paquete `src/adapters/inbound/mcp/`; el canal vive en
  `mcp_server.py` por decisión del usuario (2026-11-29). El mismo ADR debe enmendar la ruta,
  o el módulo debe moverse al paquete.

Mientras D-G1 y D-G2 sigan abiertas, el criterio F4 (f) no se cumple para este canal.

### Técnicas

- SDK `mcp` 2.3.0 (`MCPServer`, `ToolError`, `ToolAnnotations`). Las herramientas se anotan
  `-> dict[str, Any]`: con `typing.Dict[...]` el SDK envuelve la salida en `{"result": …}`
  (incumple FR-012) y con `dict` sin parámetros no hay salida estructurada.

## Preguntas abiertas

- ¿Debe `triage_incident` aceptar varios reportes para correlacionarlos, como
  `POST /v1/triage`? Hoy no; cambiarlo cambia el contrato de la herramienta.
