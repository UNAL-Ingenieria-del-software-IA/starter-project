<!--
Sync Impact Report (borrador para revisión humana; retirar antes de confirmar)
- Versión: 4.1.0 → 4.2.0 (MINOR: principio nuevo VIII y compuertas de calidad ampliadas;
  ninguna regla vigente se elimina ni se redefine de forma incompatible).
- Principios modificados:
  - I. Núcleo determinista único: 1.2 Pureza amplía la prohibición a lógica de prompts y
    guardrails de agentes (ADR-009).
  - II. Arquitectura hexagonal estricta: 2.3 aclara que `application/` tampoco aloja
    guardrails; 2.4 añade los controles de frontera de los adaptadores primarios.
  - IV. Verificación estática de fronteras con Ruff → IV. Verificación estática de
    fronteras y de seguridad con Ruff: nuevo 4.7 (familia `S` sobre `src/`).
  - V. Especificación BDD y verificación obligatoria: nuevo 5.7 (cobertura ≥ 80 %).
- Secciones añadidas: Principio VIII «Seguridad en las fronteras: guardrails en adaptadores
  y mínimo privilegio»; F6 «Compuertas de integración continua»; F4 (h).
- Secciones eliminadas: ninguna.
- Restricciones: T2 registra `pytest-cov` (ya en `pyproject.toml`) como dependencia de
  desarrollo pendiente de ADR; T4 confina el módulo de guardrails.
- Gobernanza: Revisión de cumplimiento pasa a I–VIII. ADR-009 aceptado el 2026-12-15
  (Enmienda punto 2 cumplido); queda abierta la desviación de `pytest-cov` sin ADR de stack.
- Plantillas dependientes (no modificadas por este comando; leen la Constitución en
  ejecución): .specify/templates/plan-template.md ✅ (sus gates se derivan del archivo);
  .specify/templates/spec-template.md ✅; .specify/templates/tasks-template.md ✅.
- Documentos que la Enmienda exige sincronizar (pendientes): docs/constitution.md
  (artículo equivalente al Principio VIII y desviación), AGENTS.md (comandos de las
  compuertas `S` y cobertura).
- TODO diferidos:
  - TODO(RUFF_S): `pyproject.toml` aún selecciona `E4,E7,E9,F,TID`; falta activar `S`
    sobre `src/` y en CI (4.7, F6).
  - TODO(V1_TRIAJE): el agente de triaje aún no aplica los guardrails (8.2, 8.3).
  - TODO(V4_HTTP): autenticación opcional y límites de entrada del canal HTTP (8.4).
-->

# Constitución — IncidentOps

## Core Principles

### I. Núcleo determinista único

**1.1 Fuente única de verdad.** Las reglas de triaje, la política SLA, el calendario,
los equipos, los estados y la clave de duplicados viven **solo** en `src/domain/`.
Los módulos canónicos son `models.py`, `triage_rules.py`, `sla_calculator.py`,
`working_time_calculator.py` y `holidays.py`. Ningún caso de uso, adaptador, DTO,
esquema, fixture o prueba DEBE reimplementar, aproximar ni sobrescribir esos valores.
La única excepción son los clasificadores con IA del Principio VI. Pueden proponer un
resultado de triaje, pero no definen reglas ni vocabulario. Su salida se expresa siempre con
los tipos y conjuntos cerrados del dominio.

**1.2 Pureza.** `src/domain/` NO DEBE importar `sqlite3`, `psycopg`, `argparse`, `json`,
`pathlib`, `os`, HTTP, frameworks (`fastapi`, `pydantic`, `typer`, `uvicorn`), clientes de
canal ni variables de entorno. Tampoco DEBE importar SDKs de LLM (`langchain_core`,
`langchain_google_genai` ni equivalentes), `langgraph` ni el SDK de MCP (`mcp`). Recibe
`datetime` como parámetro, no llama a `datetime.now()`, `datetime.today()` ni
`datetime.utcnow()`, no hace E/S de red, no imprime y devuelve valores inmutables.
`src/domain/` tampoco DEBE contener lógica de prompts ni de guardrails de agentes:
plantillas o mensajes para un modelo, delimitadores de contenido no confiable, patrones
de detección de inyección ni filtros de respuestas de un LLM (ADR-009). Esos conceptos
pertenecen a los adaptadores (Principio VIII). El dominio sí sigue siendo el piso de
toda decisión de un agente: sus reglas por impacto deciden la severidad mínima, sin
saber que existe un agente.

**1.3 Determinismo del núcleo y de la línea base.** `src/domain/` es 100 % determinista:
misma entrada + mismo `reference_time` ⇒ mismo resultado, en cualquier canal, proceso o
ejecución. La misma garantía rige para todo servicio compuesto con el clasificador de
reglas. Un clasificador con IA compuesto (Principio VI) no está obligado a ser
determinista. Su no determinismo DEBE quedar confinado a su adaptador y nunca alcanza la
política SLA, el calendario, los estados ni la clave de duplicados. El tiempo se inyecta
explícitamente o vía `ClockPort`; el núcleo nunca lee el reloj.

**1.4 Severidad por impacto, nunca por urgencia.** «urgente», «hoy» y «ASAP» se
registran como trampas léxicas y se documentan en el análisis; jamás cambian la
severidad.

**1.5 Pipeline de triaje invariante.** El orden
`extract_signals → decide_severity → route_component → correlate_batch`, sus umbrales
y la semántica de cada etapa forman parte del contrato de dominio y no pueden alterarse
sin enmienda de esta Constitución.

**1.6 Política SLA canónica.**

| Severidad | Límite (min) | Cómputo |
|---|---|---|
| P0 | 60 | Calendario 24x7 |
| P1 | 240 | Calendario 24x7 |
| P2 | 480 | Horario hábil |
| P3 | 1440 | Horario hábil |

**1.7 Horario hábil.** Lunes a viernes, 08:00–18:00, hora `America/Bogota`
(UTC-5 fijo, `COT`), excluyendo festivos nacionales colombianos calculados
dinámicamente (Ley 51/1983). Una fecha sin zona se interpreta como hora de Bogotá.

**1.8 Escalamiento e incumplimiento.** `escalation_limit = int(max * 0.75)`.
Se requiere escalamiento si el incidente no está resuelto en el instante evaluado (no
está `RESOLVED`, o su `resolved_at` es posterior a ese instante), no está incumplido y
`elapsed >= escalation_limit`. El tiempo transcurrido se mide hasta el instante evaluado
o hasta la resolución, lo que ocurra primero. Hay incumplimiento solo si `elapsed > max`; alcanzar el
límite exacto no incumple. Escalamiento e incumplimiento son excluyentes.
`requires_escalation` es un valor **derivado** del SLA: no se persiste ni se recalcula
en el adaptador. `ESCALATION_REQUIRED` es un estado del ciclo de vida, no un resultado
de la evaluación.

**1.9 Equipos válidos (conjunto cerrado).** `Backend-Core`, `Platform-SRE`, `Data-DBA`,
`Security-IAM`. Añadir o renombrar un equipo es cambio de dominio.

**1.10 Estados válidos.** `OPEN`, `IN_PROGRESS`, `ESCALATION_REQUIRED`, `RESOLVED`.
Son activos todos los estados distintos de `RESOLVED`: `OPEN`, `IN_PROGRESS` y
`ESCALATION_REQUIRED` (ADR-005); un incidente `RESOLVED` exige `resolved_at`.

**1.11 Duplicados.** La clave de grupo la calcula el dominio; los adaptadores solo la
transportan. Formatos canónicos: `<prefijo-componente>-availability` para caídas del
mismo componente y `database-performance-investigation` para causa raíz compartida de
rendimiento/BD. Tipos: `none`, `exact_duplicate`, `recurrence`, `related_incidents`.
Ventana de fusión: 30 minutos. `merge=true` solo para el duplicado exacto posterior;
una recurrencia nunca fusiona.

**1.12 Cambio de regla.** Toda modificación de dominio DEBE actualizar en el mismo
cambio la regresión `_run_demo`, la auditoría de `data/sample_incidents.json` y los
escenarios BDD afectados. Cambiar `data/sample_incidents.json` cambia clasificaciones
graduadas y exige enmienda de especificación.

**1.13 Línea base determinista.** El pipeline de reglas del Principio 1.5, expuesto por
`classify_incident_report` (y `classify_incident`), es la línea base de triaje y el
respaldo obligatorio de todo clasificador con IA (ADR-007). DEBE seguir funcionando sin
red, sin credenciales y sin cuota de proveedor. No puede eliminarse ni hacerse depender
de un clasificador con IA. Los oráculos del Principio V.5 se ejecutan siempre contra él.

**Rationale:** el resultado de triaje y SLA está graduado y es comparable entre
canales; una segunda fuente de verdad o una lectura implícita del reloj rompe la
reproducibilidad que sostiene la evaluación y la paridad REST/CLI/MCP.

### II. Arquitectura hexagonal estricta

**2.1 Dirección de dependencias.** `adapters → application → domain`. Ningún módulo de
`domain/` o `application/` DEBE importar `adapters/`. La única excepción deliberada es
la raíz de composición `src/main.py`, que conoce las implementaciones concretas y las
inyecta.

**2.2 `src/domain/`.** Entidades y valores, política y evaluación SLA, horario hábil,
festivos, triaje y correlación. Sin dependencias externas ni de otras capas. Es el
núcleo puro descrito en el Principio I.

**2.3 `src/application/`.** Casos de uso compartidos. DEBE contener `ports.py` para los
puertos secundarios y `services.py` para la orquestación (`IncidentService`). Depende
solo de `domain`; no conoce HTTP, MCP, Typer ni SQL. Valida antes de invocar el motor,
completa `created_at` desde `ClockPort` y proyecta la salida contractual una sola vez
para todos los canales. Igual que el dominio, no aloja prompts ni guardrails de agentes,
ni controles de acceso de un canal (Principio VIII): solo expone los tipos de valor que
los adaptadores necesitan para aplicarlos.

**2.4 Adaptadores primarios.** `src/adapters/inbound/api/` implementa el canal REST con
FastAPI y esquemas Pydantic v2 (`schemas.py`, `app.py`); `src/adapters/inbound/cli.py`
implementa el canal CLI con Typer. Cada adaptador solo traduce entrada a llamada del
caso de uso y resultado a formato de salida. Prohibido replicar triaje, SLA o duplicados
y prohibido ramificar por canal dentro de `domain/` o `application/`. Los controles de
seguridad propios de cada canal (control de acceso, límites de entrada, forma de los
errores, marcado de contenido no confiable) viven en el adaptador del canal, antes de
llamar al caso de uso (Principio VIII).

**2.5 Canales futuros.** MCP y cualquier otro canal futuro DEBE añadirse como paquete
nuevo en `src/adapters/inbound/` (por ejemplo `src/adapters/inbound/mcp/`) más su
registro en la raíz de composición. Un canal nuevo no reabre el núcleo ni modifica los
contratos de dominio.

**2.6 Adaptadores secundarios.** `src/adapters/outbound/` implementa los puertos
secundarios. Es también la única capa que aloja clasificadores con IA y clientes de
proveedores de modelos (Principio VI). La persistencia es dual (ADR-004): un adaptador SQLite sobre `sqlite3` de
la librería estándar y un adaptador PostgreSQL sobre `psycopg[binary]`. Ambos DEBEN:

- implementar el mismo `IncidentRepositoryPort` con la misma semántica en cada método;
- usar consultas parametrizadas con el marcador propio de su driver (`?` en SQLite,
  `%s` en PostgreSQL), nunca SQL concatenado;
- conservar el índice parcial cubriente y la lectura en streaming de ADR-001, con el
  predicado que fija ADR-005;
- guardar `created_at` y `resolved_at` como texto ISO 8601 en hora de Bogotá, con
  desfase explícito y la misma precisión fija en ambos motores, para que la ida y vuelta
  sea idéntica y el orden lexicográfico coincida con el cronológico.

La base PostgreSQL DEBE usar intercalación `C` (orden por bytes, equivalente a `BINARY`
en SQLite) para que ordenamientos e índices sobre texto den el mismo resultado en ambos
motores. Ninguna regla temporal ni de SLA se calcula en SQL (Principio 1.1, ADR-001). El
DDL, el SQL y el mapeo fila ↔ entidad de cada motor viven solo en su adaptador. Un
tercer motor exige un ADR aceptado nuevo.

**2.7 Paridad de canales.** REST, CLI y el futuro MCP DEBEN producir la misma
clasificación para el mismo reporte dentro de una misma composición. Todos invocan el
mismo `IncidentService` con el mismo `TriageClassifierPort`, y ningún canal elige ni
sustituye el clasificador. La paridad se verifica con una suite de contrato compartida,
no replicando lógica.

**Rationale:** el roadmap ya compromete al menos dos canales y dos motores sobre el
mismo núcleo graduado. Hexagonal convierte esos requisitos en fronteras de importación
verificables, en lugar de convenciones de revisión.

### III. Puertos mínimos y adaptadores intercambiables

**3.1 Declaración.** Los puertos secundarios se declaran con `typing.Protocol`
(tipado estructural), de la librería estándar. Los adaptadores no heredan de una clase
base del núcleo: solo satisfacen la forma del puerto.

**3.2 Catálogo mínimo.** `ClockPort` suministra el instante de referencia cuando el
canal no lo aporta. `IncidentRepositoryPort` localiza activos por componente y estado,
obtiene un incidente por identificador, guarda un incidente (con reemplazo para la
siembra; sin reemplazo para la creación, que rechaza un identificador existente) y
localiza los abiertos con la misma clave de grupo de duplicados.
`IncidentIdGeneratorPort` suministra identificadores `INC-<HEX8>`, para que el núcleo
no genere aleatoriedad (Principio 1.3). `TriageClassifierPort` (ADR-007) recibe un
reporte y su instante y devuelve un `TriageResult` del dominio. Lo satisfacen el
clasificador de reglas del dominio (por tipado estructural, sin importar `application`)
y los clasificadores con IA del Principio VI. Añadir un método
a un puerto obliga a todos los adaptadores y exige justificación en el ADR o
especificación correspondiente.

**3.3 Prohibiciones del puerto.** Un puerto NO DEBE exponer SQL, `sqlite3.Row`, filas o
cursores de `psycopg`, nombres de tabla, DSN ni detalles del motor. Los errores del
driver se traducen dentro del adaptador a las excepciones declaradas por el puerto. La semántica del puerto es de dominio y casos de
uso.

**3.4 Repositorio nulo.** Las operaciones sin efectos secundarios (por ejemplo, el
triaje de H001) DEBEN resolverse con un adaptador de repositorio nulo o doble en
memoria, sin condicionales de canal en el servicio.

**3.5 Selección por `DATABASE_URL`.** El adaptador de persistencia se selecciona
exclusivamente por `DATABASE_URL` en la raíz de composición. Ningún módulo de
`domain/` o `application/` lee esa variable ni conoce el motor elegido. Esquemas
admitidos (ADR-004, que amplía ADR-006):

- `sqlite:///:memory:` (por defecto): almacén en memoria sembrado con los incidentes de
  demostración;
- `sqlite:///<ruta>`: archivo SQLite, sin siembra;
- `postgresql://…`: base PostgreSQL dedicada.

Cualquier otro esquema DEBE fallar al arrancar. Como la URL de PostgreSQL contiene
credenciales, ningún mensaje, registro ni respuesta DEBE incluir la URL: solo su
esquema. SQLite en memoria sigue siendo el almacén de desarrollo, pruebas y CLI;
PostgreSQL es el del runtime dedicado. Ambos conviven.

**3.6 Verificación de intercambiabilidad.** Los casos de uso DEBEN poder ejecutarse con
dobles en memoria sin abrir una base de datos. Una prueba que requiera SQLite o
PostgreSQL para verificar una regla de negocio viola esta frontera. La suite de
conformidad del puerto DEBE ejecutarse contra ambos adaptadores. Cuando no haya una base
PostgreSQL configurada para pruebas, sus casos se omiten de forma explícita y visible
en el informe, nunca se dan por superados. Un cambio en el adaptador PostgreSQL o en el
esquema solo está terminado con esos casos ejecutados en verde.

**Rationale:** un puerto que filtra el motor reproduce el acoplamiento actual con otra
forma; un puerto mínimo mantiene el coste de sustitución en un solo adaptador.

### IV. Verificación estática de fronteras y de seguridad con Ruff

**4.1 Comando obligatorio.** `uv run ruff check src/` DEBE ejecutarse y terminar con
código 0 antes de integrar cualquier cambio. Un cambio con hallazgos de Ruff no está
terminado.

**4.2 Reglas de frontera codificadas.** La configuración de Ruff en `pyproject.toml`
DEBE expresar, como mínimo, que `src/domain/` no importa frameworks, E/S, `os`,
`sqlite3` ni `psycopg`; que `src/application/` y `src/adapters/inbound/` no importan
`sqlite3` ni `psycopg`; y que `src/domain/` y `src/application/` no importan
`src.adapters`; y que `src/domain/`, `src/application/` y `src/adapters/inbound/` no
importan `mlflow` (Principio 7.2).
La comprobación DEBE fallar de forma automática ante una importación prohibida; no
basta con una convención documentada.

**4.3 Dependencia de desarrollo.** Ruff DEBE declararse en el grupo de desarrollo y
ejecutarse con la versión fijada por `uv.lock`. No se admite una instalación global
como sustituto.

**4.4 Supresiones.** Prohibido silenciar reglas de frontera con `# noqa` genéricos o
por directorio. Una excepción puntual exige ADR aceptado con justificación y fecha de
expiración.

**4.5 Complementariedad.** La prueba AST de `tests/test_arquitectura.py` se mantiene:
Ruff aporta verificación estática y la prueba aporta verificación semántica (por
ejemplo, ausencia de lectura del reloj). Ninguna sustituye a la otra.

**4.6 Alcance.** Ruff no reemplaza `uv run pytest -v`; ambas verificaciones son
obligatorias y se ejecutan en ese orden: lint primero, pruebas después.

**4.7 Análisis estático de seguridad.** La familia de reglas `S` de Ruff (seguridad,
equivalente a `flake8-bandit`) DEBE estar seleccionada para todo `src/` y ejecutarse en
`uv run ruff check src/` y en la integración continua (F6). Un hallazgo `S` bloquea la
integración. Solo se admite suprimirlo en la línea concreta, con el código exacto
(`# noqa: S<código>`) y un comentario que justifique por qué no es explotable; se
prohíben las supresiones genéricas, por archivo o por directorio y retirar `S` de la
selección (Principio 4.4). `tests/` y `evals/` pueden excluir reglas que choquen con su
propósito (por ejemplo `assert` en pruebas), nunca `src/`.

**Rationale:** `typing.Protocol` no valida en ejecución y el intérprete acepta una
importación prohibida hasta que se ejecuta. Ruff convierte la frontera hexagonal en un
fallo determinista y barato de detectar, y la familia `S` hace lo mismo con los patrones
inseguros conocidos (SQL armado con cadenas, `subprocess` con shell, secretos en el
código, deserialización insegura) antes de que lleguen a revisión.

### V. Especificación BDD y verificación obligatoria

**5.1 Especificación previa.** Toda capacidad del roadmap DEBE especificarse en
`Given / When / Then`, en español, antes de implementarse: un escenario por regla
observable. El escenario es el criterio de aceptación.

**5.2 Automatización.** Cada escenario aceptado DEBE tener una prueba automatizada en
`tests/`. Una capacidad sin escenario verde no se considera entregada.

**5.3 Comando obligatorio.** `uv run pytest -v` DEBE ejecutarse y terminar con código 0.
Incluye como mínimo los escenarios BDD de la especificación vigente y las pruebas de
fronteras arquitectónicas.

**5.4 Confinamiento de frameworks de prueba.** `pytest`, `httpx` y cualquier utilidad
de prueba viven solo en `tests/` y en el grupo de desarrollo. No pueden importarse desde
`domain/` ni `application/`.

**5.5 Oráculos de regresión de dominio.** Además de pytest, todo cambio de dominio DEBE
mantener en verde:

```bash
uv run python -X utf8 -m src.sla_calculator
uv run python -X utf8 -m src.triage_rules
```

`src.sla_calculator` ejecuta 12 aserciones y sale con código 1 si falla. La auditoría de
`src.triage_rules` se ejecuta sobre `data/sample_incidents.json` y su salida no puede
cambiar sin enmienda de especificación.

**5.6 Prohibición de debilitar pruebas.** No se permite relajar una aserción, ampliar
una tolerancia o cambiar una clasificación esperada para hacer pasar una implementación.
Si el comportamiento correcto cambia, se enmienda primero la especificación y esta
Constitución.

**5.7 Cobertura mínima del núcleo.** La cobertura de líneas de `src/domain/` y
`src/application/`, medida con `pytest-cov` sobre la suite offline de `uv run pytest -v`,
DEBE ser ≥ 80 %, y la integración continua DEBE fallar por debajo de ese umbral (F6).
Las pruebas omitidas por falta de infraestructura (`postgres`, `docker`, `eval`) no
cuentan para la cobertura. Rebajar el umbral, excluir módulos del núcleo de la medición
o añadir pruebas sin aserciones para alcanzarlo exige enmienda de esta Constitución
(Principio 5.6).

**Rationale:** el proyecto es un repositorio docente con resultados graduados; la
verificación debe ser reproducible y no negociable en cada entrega.

### VI. Clasificación con IA tras puerto y con respaldo determinista

**6.1 Ubicación.** Todo clasificador de triaje que use un modelo de lenguaje, un grafo de
agentes (LangGraph) o cualquier proveedor de IA DEBE residir en `src/adapters/outbound/`
e implementar `TriageClassifierPort`. `src/domain/` y `src/application/` no conocen el
proveedor, el modelo ni el grafo. Ningún adaptador primario (REST, CLI, MCP) invoca un
clasificador con IA directamente: lo consume a través de `IncidentService`.

**6.2 Respaldo determinista garantizado.** Todo clasificador con IA DEBE recibir el
clasificador de reglas del Principio 1.13 como respaldo. Debe devolver su resultado ante
cualquier falla: sin red, sin credenciales, cuota agotada, tiempo de espera excedido o
respuesta inválida o fuera del vocabulario del dominio. Una falla del proveedor nunca
deja un reporte sin severidad ni se propaga como error al canal.

**6.3 Vocabulario cerrado.** La salida de un clasificador con IA DEBE proyectarse sobre
los tipos del dominio (`TriageResult`, severidades, equipos del Principio 1.9,
componentes y claves de grupo del Principio 1.11). Una salida que no encaje se descarta
a favor del respaldo. La severidad sigue decidiéndose por impacto (Principio 1.4).

**6.4 Composición.** Solo la raíz de composición decide qué implementación de
`TriageClassifierPort` recibe el servicio y con qué respaldo. Sin la configuración del
proveedor, el servicio DEBE recibir el clasificador de reglas y comportarse como la
línea base. Un clasificador con IA puede reutilizar otros puertos de `application` (por
ejemplo `IncidentSemanticSearchPort`) para obtener contexto, nunca un adaptador concreto.

**6.5 Pruebas 100 % offline.** Toda prueba automatizada de un clasificador con IA, y de
cualquier caso de uso compuesto con él, DEBE ejecutarse sin red ni credenciales reales.
Inyecta dobles de prueba del modelo o del grafo, deterministas. Ninguna prueba de
`uv run pytest -v` DEBE llamar a un proveedor real. Las pruebas DEBEN cubrir al menos el
camino del respaldo (proveedor no disponible y respuesta inválida) y la paridad de
canales con el doble compuesto.

**6.6 Privacidad.** Los clasificadores con IA no registran títulos, `raw_text` ni
credenciales; sus registros contienen solo identificadores, estrategia, resultado y
duración. La clave del proveedor nunca se imprime ni se registra.

**Rationale:** las reglas fallan ante paráfrasis y descripciones de seguridad en
lenguaje de negocio, pero son la única garantía de disponibilidad y reproducibilidad. El
puerto añade comprensión semántica sin introducir red ni dependencias en el núcleo, y el
respaldo conserva el comportamiento graduado cuando el proveedor no está.

### VII. Evaluación de agentes aislada, dual y auditada

**7.1 Fuera del núcleo de negocio.** Todo código de evaluación de agentes (corpus,
siembra, scorers, jueces, ejecutores e inspectores de corridas) DEBE residir en el paquete
`evals/`, en la raíz del repositorio y fuera de `src/` (ADR-008). `evals/` es un consumidor
de desarrollo del sistema, como `tests/`: solo importa superficies públicas de `src/`
(servicio, puertos, adaptadores). Ningún módulo de `src/` DEBE importar `evals/`, y
`tests/test_spec_008_eval_seed_corpus.py::test_fr001_paquete_fuera_de_src` lo verifica. `evals/`
puede componer repositorio, almacén vectorial y detectores por su cuenta. Es la única
excepción reconocida a la raíz de composición del Principio 2.1, y no habilita a ningún
otro módulo.

**7.2 Veto estático a `mlflow`.** El SDK de evaluación (`mlflow`) se confina a `evals/` y
`tests/`. Las reglas `TID251` (`flake8-tidy-imports.banned-api`) de `src/domain/ruff.toml`,
`src/application/ruff.toml` y `src/adapters/inbound/ruff.toml` DEBEN prohibir `mlflow`.
Cada mensaje cita el artículo que lo sustenta. Retirar o debilitar cualquiera de esos
vetos exige enmienda de esta Constitución (Principios 4.2 y 4.4). Ningún adaptador de
`src/adapters/outbound/` instrumenta experimentos de evaluación.

**7.3 Infraestructura dedicada y base operativa intocable.** Las evaluaciones DEBEN
ejecutarse contra contenedores dedicados declarados con `profiles: ["eval"]` en
`docker-compose.yml`: la base `db-eval` (base `incidentops_eval`, volumen propio) y el
servidor `mlflow` (imagen fijada, volumen propio). Ambos se publican solo en el loopback.
`docker compose up -d` sin perfil NO DEBE levantarlos. La evaluación NUNCA se dirige a la
base operativa `db` ni a su volumen. Por eso `EVAL_DATABASE_URL` DEBE ser `postgresql://`,
con un nombre de base terminado en `_eval` y distinto de `DATABASE_URL` (por cadena y por
`(host, puerto, base)`). Nunca recurre a `DATABASE_URL` como respaldo. Truncar y resembrar
solo ocurren tras revalidar esa guarda.

**7.4 Evaluación dual: scorers deterministas + LLM-as-a-Judge.** Toda evaluación de
agentes DEBE combinar:

- **scorers deterministas** sobre los contratos estructurados del sistema (por ejemplo
  `is_duplicate`, `duplicate_of`, `possible_duplicates`, `severity`, `component`): misma
  corrida sobre el mismo corpus ⇒ mismas métricas exactas;
- **un juez LLM-as-a-Judge** sobre las justificaciones, cuyo modelo se parametriza con
  `GEMINI_JUDGE_MODEL`. Un valor por defecto documentado se admite solo cuando la variable
  falta o está vacía. El modelo efectivo queda registrado en cada corrida.

El veredicto del juez complementa las métricas exactas y nunca las sustituye. Una corrida
sin scorers deterministas no es una evaluación válida. Un fallo del juez (sin red, sin
clave o con cuota agotada) DEBE permitir correr solo los scorers deterministas (por ejemplo
con `--skip-judge`) sin alterar sus resultados.

**7.5 Pruebas unitarias 100 % offline.** Scorers, jueces, guardas de entorno, carga del
corpus, ejecutores e inspectores DEBEN tener pruebas automatizadas en `tests/` que corran
sin red, sin credenciales y sin los contenedores del perfil `eval`. Usan dobles
deterministas del juez, del servidor de seguimiento y de la base. Ninguna prueba de
`uv run pytest -v` DEBE llamar al proveedor de modelos ni a un servidor MLflow real. Las
pruebas de integración que sí los necesitan llevan el marcador `eval`. Sin su
infraestructura se omiten de forma visible y nunca cuentan como cobertura unitaria
(Principio 3.6).

**7.6 Auditoría periódica contra juicio humano.** El juez LLM solo es válido mientras su
acuerdo con el juicio humano esté medido. Una persona DEBE calificar a mano una muestra de
los casos calificados por el juez y registrar la tasa de acuerdo junto con la versión del
juez. El registro va en la especificación de evaluación vigente o en su anexo versionado,
nunca solo en `evals/reports/`, que está ignorado por git. La auditoría DEBE repetirse al
menos:

- en cada hito que use la métrica del juez para decidir;
- al cambiar `GEMINI_JUDGE_MODEL`, la instrucción del juez o el corpus.

Mientras la auditoría esté ausente o vencida, la métrica del juez es informativa y no
justifica activar un agente por defecto.

**7.7 Privacidad de la evaluación.** Las trazas de MLflow guardan títulos y `raw_text` en
un servidor sin autenticación, así que solo se admite el loopback. Ningún script de
`evals/` imprime ni registra `EVAL_DATABASE_URL`, `DATABASE_URL`, la URI de seguimiento con
credenciales ni la clave del proveedor. Los errores se emiten como
`error [<código>] <campo>: <mensaje>`. El envío de texto de incidentes al juez es egreso
de datos y requiere el ADR de stack (T5). Mientras no exista, sigue siendo una desviación
abierta (D-G11).

**Rationale:** el Principio VI garantiza que el sistema funciona sin el agente, pero no dice
si el agente lo mejora. Responderlo exige comparar estrategias con métricas reproducibles.
Esa comparación no debe contaminar el núcleo ni los datos operativos, ni confiar en un juez
automático que nadie ha contrastado con criterio humano.

### VIII. Seguridad en las fronteras: guardrails en adaptadores y mínimo privilegio

**8.1 Ubicación de la defensa (ADR-009).** Toda defensa frente a entradas hostiles y a la
manipulación de agentes vive en los adaptadores, nunca en `domain/` ni en
`application/` (Principios 1.2 y 2.3):

- los guardrails de agentes LLM residen en `src/adapters/outbound/`, en un módulo puro y
  compartido: solo librería estándar y tipos de valor de `application`, sin red, sin
  proveedor y sin dependencias nuevas. Todo adaptador basado en un LLM DEBE aplicarlo;
- los controles de frontera de cada canal residen en su adaptador primario de
  `src/adapters/inbound/` (Principio 2.4).

Un modelo guardia o un proxy externo solo puede añadirse como capa adicional, con su
propio ADR (T5), y nunca sustituye a los guardrails puros ni al piso del dominio.

**8.2 Delimitación obligatoria del contenido externo no confiable.** El título y el
`raw_text` de un reporte y todo incidente recuperado del almacén semántico como contexto
son datos escritos por terceros, nunca instrucciones. Todo adaptador basado en un LLM
DEBE, antes de enviarlos al modelo:

- sanearlos (neutralizar directivas incrustadas, caracteres invisibles y variantes
  tipográficas) sin alterar el texto de un reporte legítimo;
- encerrarlos en delimitadores explícitos de contenido no confiable, separados de las
  instrucciones del sistema, y marcar los candidatos recuperados sospechosos.

En el canal MCP, toda herramienta que devuelva texto de incidentes DEBE marcarlo como no
confiable para el cliente LLM, y las instrucciones del servidor DEBEN declararlo. El
marcado vive en el adaptador del canal, no en las proyecciones compartidas.

**8.3 Filtro de salida y piso del dominio.** La respuesta de un modelo DEBE filtrarse
antes de publicarse: se descarta todo lo que provenga de contenido marcado como hostil,
y un veredicto inválido o sospechoso se sustituye por el respaldo determinista
(Principio 6.2). Ningún texto, legítimo u hostil, puede hacer que un agente publique una
severidad menor que la que deciden las reglas del dominio por impacto, ni desviar el
equipo responsable de un incidente crítico. La garantía no depende de detectar el
ataque: la da el piso del dominio (Principios 1.4 y 6.3).

**8.4 Mínimo privilegio por defecto.** Toda superficie arranca con el menor privilegio
que le permite funcionar, y ampliarlo es una decisión explícita de configuración:

- el contenedor de ejecución DEBE correr con un usuario sin privilegios de
  administrador, y los servicios se publican solo en el loopback salvo configuración
  explícita;
- un canal expuesto fuera del loopback DEBE activar su control de acceso (en HTTP, la
  autenticación opcional por clave de API), y la clave nunca se imprime, registra ni
  devuelve;
- todo canal DEBE rechazar entradas que excedan sus límites de tamaño antes de
  procesarlas, y responder a los fallos con errores genéricos del sobre común, sin
  trazas, mensajes del driver, rutas, URLs ni credenciales;
- el canal MCP ofrece un modo de solo lectura que impide escribir antes de tocar el
  servicio;
- los flujos de integración continua se ejecutan con permisos de solo lectura y sin
  secretos.

**8.5 Desarrollo guiado por escenarios de abuso.** Cada vector de amenaza (inyección
directa e indirecta en agentes, abuso de canales, exposición del runtime) DEBE tener
escenarios de abuso reproducibles en `tests/`, 100 % offline con dobles del modelo, que
fallan antes de la defensa (fase roja) y pasan después (fase verde). Un cambio en los
patrones de los guardrails DEBE mantener en verde la prueba de texto benigno sin
alterar, y DEBE reevaluarse con los benchmarks del Principio VII con más de una corrida,
porque el modelo no es determinista. Una corrida con respaldos activados no es evidencia
válida de una defensa.

**8.6 Registros sin contenido hostil.** Los guardrails y los controles de frontera
registran solo identificadores, etiquetas del hallazgo, conteos, estrategia y duración.
Nunca el texto del ataque, el `raw_text`, la clave de acceso ni la URL de una base.

**Rationale:** los agentes LLM y el canal MCP reciben texto de terceros que puede llevar
instrucciones, y un error de triaje manipulado (un P0 rebajado a P3) es el más costoso del
sistema. Defender cada frontera en su adaptador mantiene el núcleo puro y comprobable sin
red, y anclar la decisión al dominio hace que la garantía de negocio no dependa de que la
detección sea completa.

## Restricciones tecnológicas

**T1 Runtime.** Python >=3.10 gestionado con `uv`; `uv sync` DEBE ser reproducible.
En Windows todos los comandos conservan `-X utf8` para evitar `UnicodeEncodeError` con
la salida acentuada. Detrás de un proxy TLS local se usa `uv sync --system-certs`.

**T2 Stack adoptado.** Las dependencias de ejecución permitidas son `fastapi`,
`uvicorn`, `pydantic` v2, `typer`, `tiktoken` y `psycopg[binary]` (ADR-004). Las de
desarrollo son `pytest`, `httpx`, `ruff` y `pytest-cov` (compuerta del Principio 5.7;
adoptada sin ADR, pendiente del ADR de stack, T5). Pydantic v2 se usa solo en los esquemas de
entrada/salida de `src/adapters/inbound/api/`; los modelos de dominio son dataclasses
puras.

**T3 Persistencia.** Se admiten dos motores (ADR-004, que reemplaza parcialmente
ADR-001): SQLite, exclusivamente a través de `sqlite3` de la librería estándar, y
PostgreSQL, exclusivamente a través de `psycopg[binary]`. El SQL se escribe a mano y
siempre va parametrizado; prohibida la concatenación. Prohibidos los ORM y las capas de
abstracción o generación de SQL (incluido SQLAlchemy Core), `pandas` y las librerías de
calendario. Un pool de conexiones u otra extensión de `psycopg` que añada una dependencia
exige su propio ADR (T5).

**T4 Confinamiento.** FastAPI, Pydantic, Typer, Uvicorn, httpx y pytest se confinan a
`src/adapters/inbound/` y `tests/`. `psycopg` se confina a `src/adapters/outbound/` y a
`tests/`. Los SDKs de LLM y `langgraph` se confinan a `src/adapters/outbound/` y a
`tests/`; el SDK de MCP, a `src/adapters/inbound/`; el SDK de evaluación (`mlflow`), a
`evals/` y `tests/` (Principio VII). El módulo de guardrails de agentes no importa
ninguno de ellos (Principio 8.1). Ningún artículo de esta Constitución
autoriza a `domain/` o `application/` a importarlos. Este confinamiento no autoriza
dependencias nuevas: rige T5.

**T5 Dependencias nuevas.** Toda dependencia fuera de T2 exige ADR aceptado que
justifique la necesidad, el coste y el confinamiento. La excepción histórica que
introdujo el stack de canales y pruebas sin ADR sigue abierta: un ADR propio DEBE
registrar esa decisión y enmendar las rutas de ADR-003 §3 (ver «Pendiente de
registro»).

**T6 Empaquetado.** `package = false` se mantiene: los módulos se ejecutan como
`-m src.<módulo>` y pytest resuelve `src` con `pythonpath = ["."]`. No se admite una
instalación del paquete como atajo.

**T7 Puentes heredados.** Los módulos planos de `src/` que aún reexportan desde
`src/domain/` solo pueden contener reexportaciones y funciones de arnés
(`_run_demo`, `load_reports`, `_run_triage_audit`). No pueden alojar reglas nuevas y
desaparecen en un hito con ADR propio.

## Flujo de desarrollo y calidad

**F1 Secuencia.** Especificación → plan → tareas → implementación. Ninguna
implementación de capacidad empieza sin especificación aceptada y escenarios BDD.

**F2 Comandos canónicos.** Desde la raíz del repositorio:

```bash
uv sync
uv run ruff check src/
uv run pytest -v
uv run python -X utf8 -m src.sla_calculator
uv run python -X utf8 -m src.triage_rules
uv run uvicorn src.main:app --host 127.0.0.1 --port 8080
docker compose up -d --build --wait
uv run python -X utf8 -m pytest -v -m postgres
uv run python -X utf8 -m pytest -v -m docker
docker compose --profile eval up -d --wait db-eval mlflow
uv run --env-file .env python -X utf8 -m evals.run_dedup_eval [--skip-judge]
uv run --env-file .env python -X utf8 -m pytest -v -m eval
```

`-m postgres` y `-m docker` necesitan PostgreSQL de pruebas
(`INCIDENTOPS_TEST_POSTGRES_URL`) y Docker con Compose v2. Los tres últimos necesitan el
perfil `eval`, y la corrida con juez y `-m eval` necesitan además la clave del proveedor
(Principio VII). Sin esa infraestructura, sus casos se omiten de forma visible
(Principio 3.6).

**F3 Contrato de canales.** REST expone `POST /v1/triage`, `GET /v1/health`,
`GET /api/v1/incidents/summary` (parámetros `component` y `reference_time`),
`POST /api/v1/incidents`, `GET /api/v1/incidents/{incident_id}/sla` (parámetro
`reference_time`) y `GET /health` (`200 {"status":"ok","database":"connected"}` /
`503 {"status":"error","database":"unavailable"}`, fuera del sobre común de errores).
El CLI ejecuta:

- `triage` con `--raw-text`, `--incident-id`, `--created-at`, `--now` y
  `--format table|json`;
- `summary` con `--component`, `--reference-time` y `--format table|json`;
- `create` con `--title`, `--raw-text`, `--incident-id`, `--created-at`, `--status`,
  `--resolved-at` y `--format table|json`;
- `sla <incident_id>` con `--reference-time` y `--format table|json`;
- `health` con `--format table|json`; códigos `0` / `4`.

El JSON del resumen, de la creación, de la auditoría de SLA y de la sonda es el mismo
cuerpo por ambos canales (ADR-006, spec 003, spec 004). Códigos de salida del CLI: `0` correcto, `1` entrada
inválida (incluidos incidente inexistente e identificador en conflicto), `2` error de
uso, `4` error interno. El código `3` queda retirado. Resultados a stdout, diagnósticos
a stderr.

**F4 Criterio de terminado.** Un cambio está terminado solo si: (a) `uv run ruff check
src/` pasa; (b) `uv run pytest -v` pasa; (c) los oráculos de dominio del Principio V.5
pasan; (d) no existe lógica de triaje, SLA o duplicados fuera de `domain/`, salvo los
clasificadores con IA que cumplen el Principio VI; (e) REST, CLI y MCP producen la misma
clasificación dentro de una misma composición; (f) ADR, especificación y documentación
están actualizados; (g) si el cambio toca `evals/` o un agente evaluado, sus pruebas
offline del Principio 7.5 pasan y ningún módulo de `src/` importa `evals/` ni `mlflow`;
(h) las compuertas de F6 están en verde (cobertura ≥ 80 % y Ruff `S` sin hallazgos sin
justificar) y, si el cambio toca un agente, un canal o los guardrails, sus escenarios de
abuso del Principio 8.5 pasan.

**F5 Trazabilidad.** `AGENTS.md` es la guía operativa de comandos y mapa de código;
esta Constitución manda en lo normativo. Los ADR no se reescriben: se reemplazan.

**F6 Compuertas de integración continua.** Todo push a `main` y todo pull request DEBEN
pasar, en este orden y sin secretos, estas compuertas bloqueantes:

1. instalación reproducible con `uv sync --locked`;
2. Ruff con las fronteras hexagonales (Principio 4.2) y la familia `S` sobre `src/`
   (Principio 4.7);
3. `uv run pytest -v` con cobertura de `src/domain/` y `src/application/` ≥ 80 %
   (Principio 5.7);
4. validación de la configuración de Compose, incluido el perfil `eval`.

Una compuerta en rojo impide integrar. Ninguna compuerta se desactiva, se marca como no
bloqueante ni se salta para una entrega; hacerlo exige enmienda. Las pruebas que
necesitan infraestructura o proveedor (`postgres`, `docker`, `eval`) se omiten de forma
visible en CI y no sustituyen a su ejecución local cuando el Principio 3.6 la exige.

## Governance

**Supremacía.** Esta Constitución es la norma superior de IncidentOps y prevalece sobre
ADR, especificaciones, planes, código y documentación operativa. Toda contradicción se
resuelve a favor de este documento.

**Enmienda.** Toda modificación exige: (1) cambio explícito de
`.specify/memory/constitution.md`; (2) ADR aceptado que justifique la decisión;
(3) actualización de `AGENTS.md` si cambian comandos, rutas o stack; (4) informe de
impacto revisado y retirado antes de confirmar; (5) ejecución de
`uv run ruff check src/` y `uv run pytest -v` en verde.

**Versionado.** Se usa semver `MAJOR.MINOR.PATCH`:
`MAJOR` para eliminaciones o redefiniciones incompatibles de principios o gobernanza;
`MINOR` para principios o secciones nuevas, o guía ampliada materialmente;
`PATCH` para aclaraciones, correcciones de redacción o refinamientos no semánticos.

**Revisión de cumplimiento.** Toda revisión DEBE verificar los Principios I–VIII, las
restricciones T1–T7 y las compuertas F6. Un cambio que los incumpla no se integra. La complejidad añadida
DEBE justificarse frente a la alternativa más simple.

**Excepciones.** Una excepción exige ADR aceptado con justificación, alcance y fecha de
expiración. Ninguna capa puede invocar «urgencia operativa» para saltarse un artículo
sin esa excepción documentada.

**Pendiente de registro.** Un ADR propio DEBE registrar el stack de canales y pruebas
adoptado (FastAPI, Pydantic v2, Typer, pytest, Ruff) y enmendar las rutas de ADR-003 §3
(`rest/` y `cli/`) a las rutas canónicas de esta Constitución (`api/` y `cli.py`). Ese
ADR estaba reservado como ADR-004, pero ese número quedó asignado a la persistencia
dual; el número del ADR de stack está pendiente de asignar. Mientras ese ADR no exista,
rige el texto de esta Constitución.

**Desviación abierta: enmienda 3.0.0 sin ADR.** La versión 3.0.0 se adoptó sin el ADR
que exige el punto (2) de la Enmienda, por decisión del 2026-11-24. Cambió:

- F3: rutas `POST /api/v1/incidents` y `GET /api/v1/incidents/{incident_id}/sla`,
  subcomandos `create` y `sla`, y códigos de salida `0/1/2/4`;
- Principio 3.2: `IncidentIdGeneratorPort`, inserción sin reemplazo y búsqueda de
  abiertos por clave de grupo en `IncidentRepositoryPort`;
- Principio 1.8: el escalamiento se evalúa según el estado en el instante evaluado.

La justificación de cada cambio está en
`specs/003-incident-lifecycle-sla/research.md` §R2, §R4, §R5, §R7 y §R11. ADR-006 no se
edita; sus filas sobre `find_open_duplicates` y el catálogo de puertos quedan
desplazadas por esta Constitución hasta que un ADR las reemplace. Mientras ese ADR no
exista, el criterio F4 (f) no se cumple para H003.

**Desviación abierta: stack de evaluación sin ADR de stack.** El Principio VII se apoya en
ADR-008 (`docs/adr/008-plataforma-evaluacion-agentes-mlflow-autohospedado.md`), aceptado el
2026-12-09, así que la enmienda 4.1.0 cumple el punto (2) de la Enmienda. ADR-008 no
registra la dependencia `mlflow` ni el egreso de texto de incidentes al juez (D-G10, D-G11):
eso sigue correspondiendo al ADR de stack (T5). Mientras tanto, el criterio F4 (f) no se
cumple para specs 008–012. `docs/constitution.md` recoge el principio en su Art. 3.8 y esta
desviación en su Art. 4.4.

**Desviación abierta: `pytest-cov` sin ADR de stack (enmienda 4.2.0).** El Principio VIII,
las ampliaciones de los Principios 1.2, 2.3, 2.4, 4.7 y 5.7 y la compuerta F6 se apoyan en
ADR-009 (`docs/adr/009-estrategia-seguridad-y-guardrails-en-adaptadores.md`), aceptado el
2026-12-15, así que la enmienda 4.2.0 cumple el punto (2) de la Enmienda. Sigue abierto que
`pytest-cov` está pendiente del ADR de stack (T5): mientras tanto, el criterio F4 (f) no se
cumple para el hito H007 en lo que toca a esa dependencia.

**Version**: 4.2.0 | **Ratified**: 2026-11-23 | **Last Amended**: 2026-12-15
