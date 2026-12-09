# Especificación de funcionalidad: Evaluación MLflow del agente de triaje

**Rama de la funcionalidad**: `012-triage-agent-evals`

**Creado**: 2026-12-09 · **Aclarado**: 2026-12-09

**Estado**: Implementada el 2026-12-09 (`/speckit.implement`): E1–E20 en verde offline; E21
(corrida real) y la primera auditoría humana del juez (§7) siguen pendientes. Se escribió
**antes** de implementar (Constitución, F1). No modifica ningún archivo de `src/`: añade un dataset graduado, scorers,
un juez y un ejecutor en `evals/`, y su suite de pruebas.

**Entrada**: petición del usuario del 2026-12-09: «Queremos evaluar cuantitativamente el
desempeño del Agente de Triaje (`LangGraphTriageAgent`) frente al motor determinista por
reglas (`RuleBasedTriageClassifier`) sobre los incidentes representativos del sistema,
midiendo exactitud de severidad, exactitud de equipo, cumplimiento del contrato/estrategia y
calidad de la justificación técnica con un juez LLM en nuestro servidor local de MLflow.»

**Respaldo**: `.specify/memory/constitution.md` 4.1.0 (Principio VII), `docs/constitution.md`
(Art. 3.8), ADR-007 (agente de triaje tras puerto), ADR-008 (plataforma de evaluación,
Aceptado), spec 007 Parte II (agente de triaje), spec 008 (corpus aislado en `db-eval`) y
spec 009 (patrón de evaluación de duplicados).

**Autoridad**: subordinada a la Constitución.

---

## Resumen

Spec 007 Parte II puso un agente de triaje detrás de `TriageClassifierPort`, con el motor de
reglas como línea base y respaldo. Esa spec garantiza que el agente **no rompe nada**: sus
pruebas usan dobles del veredicto y no juzgan la calidad real del modelo. Esta funcionalidad
**mide** esa calidad sobre un dataset graduado de 10 casos, con dos corridas nombradas y
comparables en el experimento `incidentops-triage-evals` del servidor MLflow local (perfil
`eval`):

1. `triage_rules_baseline`: el clasificador de reglas, con su estrategia publicada como
   `heuristic_baseline`. Sin red.
2. `triage_langgraph_agent`: el agente LangGraph, con contexto de incidentes parecidos
   recuperados de `db-eval` y veredicto de Gemini.

Cada corrida se califica con cuatro medidas (Principio 7.4):

| Medida | Tipo | Qué responde |
|---|---|---|
| `severity_exact_match` | Determinista | ¿La severidad publicada es la etiquetada? |
| `team_exact_match` | Determinista | ¿El equipo recomendado es el etiquetado? |
| `domain_contract_and_strategy` | Determinista | ¿Severidad y equipo están en los literales del dominio, y respondió el agente (no la línea base ni el respaldo)? |
| `triage_rationale_quality` | Juez LLM (`GEMINI_JUDGE_MODEL`) | ¿La justificación se apoya solo en el reporte y los similares recuperados, sin alucinar, y justifica la severidad y el equipo? |

Es **infraestructura de evaluación**, no una capacidad del producto: no añade rutas,
subcomandos, herramientas MCP ni campos de contrato, y no cambia el comportamiento del agente
ni de las reglas.

---

## Clarifications

### Session 2026-12-09

Reglas fijadas por el usuario en `/speckit.clarify` (reemplazan las decisiones por defecto del
borrador inicial):

- Q: ¿Qué casos componen el dataset? → A: `evals/datasets/triage_golden.json` con **10 casos**
  etiquetados (`TRIAGE-01`…`TRIAGE-10`): siete de la Semana 1, dos del Taller de la Semana 3 y
  un caso nuevo de borde. Ver la tabla de FR-001.
- Q: ¿Qué scorers y con qué nombres? → A: tres scorers deterministas
  (`severity_exact_match`, `team_exact_match`, `domain_contract_and_strategy`) y un juez
  (`triage_rationale_quality`, construido por `build_triage_rationale_judge`), en
  `evals/scorers/triage_scorers.py`.
- Q: ¿Qué estrategia se espera? → A: `expectations["expected_agent_strategy"] =
  "langgraph_agent"` en los 10 casos. `domain_contract_and_strategy` da `no` cuando la
  estrategia publicada es la de la línea base (`heuristic_baseline`) o una degradación
  silenciosa (`heuristic_fallback`). Por diseño, la línea base saca 0 en esta medida.
- Q: ¿Modelo del juez por defecto? → A: `gemini-2.5-flash`, cambiable con
  `GEMINI_JUDGE_MODEL` (formato `gemini:/<modelo>`). Difiere a propósito del juez de spec 009.
- Q: ¿Nombres del ejecutor, experimento y corridas? → A: `evals/run_triage_eval.py`,
  experimento `incidentops-triage-evals`, corridas `triage_rules_baseline` y
  `triage_langgraph_agent`, con `--skip-judge` y sin modificar `src/`.
- Q: ¿Cómo sale `heuristic_baseline` si `RuleBasedTriageClassifier` no acepta
  `strategy_name` y el dominio no tiene ese literal? → A: Con un **envoltorio en `evals/`**:
  delega en `RuleBasedTriageClassifier()` y reetiqueta la estrategia de la salida a
  `heuristic_baseline`, como spec 009 reetiquetó `llm_verified`. `src/` no cambia.
- Q: ¿Qué texto evalúa el juez como `outputs["rationale"]`? → A: Las notas de `analysis` del
  contrato público de triaje, unidas en un solo texto. Es lo que ven REST, CLI y MCP, incluida
  la nota «Lectura semántica» del agente.
- Q: ¿Puede el agente recuperar su propio incidente de origen como contexto? → A: **No**.
  Cada caso declara su incidente de origen, y el contexto de ese caso lo excluye.
  TRIAGE-09 sigue aprovechando `INC-1001`, porque su origen (Caso 5 del Taller de la
  Semana 3) no está sembrado.
- Q: ¿Cómo se trata TRIAGE-10, si el catálogo solo asigna `Platform-SRE` a
  `infrastructure-tls`? → A: Se mantiene como **caso de borde** con P1 / `Platform-SRE`. Un
  fallo en el equipo se documenta como hallazgo de brecha del catálogo del dominio, no como
  error del agente. Esta spec no cambia el dominio.
- Q: ¿Dónde vive la spec? → A: En `specs/012-triage-agent-evals/spec.md`. La mención
  `specs/006-triage-agent-evals/` de la petición se toma como errata: 006 es la búsqueda
  semántica de duplicados.
- Q: ¿Umbrales de aceptación de calidad? → A: Este corte **mide, no bloquea**, igual que
  spec 009. Qué mejora justifica activar el agente por defecto sigue abierto en
  `docs/ROADMAP.MD`.

### Session 2026-12-09 (`/speckit.analyze`)

Ajustes tras el análisis de consistencia, aceptados por el usuario:

- Reglas que solo estaban en requisitos o contratos pasan a escenarios, para mantener la
  correspondencia 1:1 (Principio 5.1). Se trata de los defectos de FR-002 (E1c), el texto
  literal de origen (E1b), «sobreestimada» (E2), las medias de la línea base (E15), los fallos
  del comando (E18), la auditoría inválida (E19) y el umbral del 80 % (E20).
- E14 comprueba el límite de un trabajador y el cierre de conexiones (FR-010). E17 y E18
  comprueban que los errores tampoco filtran secretos (SC-007).
- La falta de `GEMINI_API_KEY` la detecta `prepare_eval_environment()`; el ejecutor no la
  vuelve a comprobar.
- La tasa de acuerdo del juez se registra en el JSON de `evals/datasets/` **y** en §7 de esta
  spec (Principio 7.6).

---

## 1. Alcance

### 1.1 Dentro del alcance

- `evals/datasets/triage_golden.json`: 10 casos etiquetados.
- `evals/scorers/triage_scorers.py`: los tres scorers y el constructor del juez.
- `evals/run_triage_eval.py` y su comando `python -m evals.run_triage_eval [--skip-judge]`.
- El registro de auditoría humana del juez (Principio 7.6): el JSON versionado
  `evals/datasets/triage_judge_audit.json`, que lee el ejecutor, y su anotación en §7 de
  esta spec.
- La suite `tests/test_week4_triage_evals.py`, offline por defecto, con un escenario
  `eval` para la integración real.
- Entradas en `AGENTS.md`: comando y desviaciones.

### 1.2 Fuera del alcance

- Cambiar `src/`, el prompt del agente, sus umbrales (0.45, 3), sus plazos, el contrato de
  triaje o el catálogo de componentes (TRIAGE-10 se registra como hallazgo).
- Cambiar `data/sample_incidents.json`, `evals/seed_corpus.py` o el corpus de `db-eval`.
- Evaluar duplicados (spec 009), SLA o creación de incidentes.
- Medir latencia o disponibilidad ante fallos inyectados (spec 007 SC-006, SC-007).
- Adaptar el inspector de spec 010 a este experimento.
- Añadir dependencias a `pyproject.toml`.
- Umbrales que hagan fallar el comando.

---

## 2. Escenarios de usuario y pruebas

Correspondencia estricta (Art. 3.4): un escenario ⇄ una función `test_bdd_*` en
`tests/test_week4_triage_evals.py`. Las pruebas offline usan los dobles de
`tests/doubles.py` (búsqueda semántica en memoria, doble del veredicto del agente) y un
sustituto de MLflow. No abren red, PostgreSQL ni servidor MLflow (Principio 7.5).

Los cinco escenarios obligatorios de la petición son E1 (dataset), E2 y E3 (exactitud), E4 y
E5 (contrato y estrategia), E7 (juez offline) y E14 (corridas comparativas).

### 2.1 Historia 1 — Dataset graduado y verificable (Prioridad: P1)

Para que la comparación sea justa, ambas estrategias reciben los mismos 10 casos, y sus
etiquetas no pueden desviarse del dominio.

**Prueba independiente**: cargar el dataset real y el dataset alterado.

- **E1 — El dataset tiene 10 casos válidos que cubren todas las severidades y equipos**
  > **Given** el dataset graduado de triaje versionado
  > **When** se carga
  > **Then** devuelve 10 casos, de `TRIAGE-01` a `TRIAGE-10`, sin identificadores repetidos
  > **And** cada caso trae el texto del reporte, su incidente de origen (o ninguno), la
  > severidad y el equipo etiquetados, y la estrategia esperada `langgraph_agent`
  > **And** entre todos aparecen las severidades P0, P1, P2 y P3 y los equipos
  > `Backend-Core`, `Security-IAM`, `Data-DBA` y `Platform-SRE`
  > **And** las llaves de entrada de cada caso son exactamente las que recibe la predicción

- **E1b — Las etiquetas basadas en la Semana 1 coinciden con la auditoría graduada**
  > **Given** los casos basados en incidentes de la Semana 1 (`TRIAGE-01`…`TRIAGE-07`)
  > **When** se comparan sus etiquetas con la clasificación del motor de reglas sobre su texto
  > **Then** coinciden la severidad y el equipo de los siete
  > **And** el texto de cada uno es idéntico al `raw_text` de su origen en
  > `data/sample_incidents.json`

- **E1c — Un dataset alterado se rechaza**
  > **Given** una copia del dataset con uno de estos defectos:
  >
  > | Defecto | Campo informado |
  > |---|---|
  > | un caso sin severidad | `expectations` |
  > | un equipo fuera del dominio | `expectations.recommended_team` |
  > | una llave de entrada de más | `inputs` |
  > | ningún caso P3 | `expectations.severity` (cobertura) |
  > | 9 casos | `dataset` |
  > | un `case_id` repetido | `case_id` |
  > | una estrategia esperada distinta de `langgraph_agent` | `expectations.expected_agent_strategy` |
  > | un `inputs.incident_id` que no es el origen ni el `case_id` | `inputs.incident_id` |
  >
  > **When** se carga
  > **Then** falla con `error [eval_dataset_invalid] <campo>: <mensaje>`, con el campo de la
  > tabla, y el mensaje nombra el caso o la cobertura faltante

### 2.2 Historia 2 — Exactitud de severidad y equipo (Prioridad: P1)

Un responsable técnico quiere saber, con una cifra reproducible, cuántas veces cada estrategia
acierta la severidad y el equipo.

**Prueba independiente**: aplicar los scorers a salidas y expectativas escritas a mano.

- **E2 — La severidad se compara exactamente**
  > **Given** un caso etiquetado P0
  > **When** se califica una respuesta con severidad P0 y otra con severidad P2
  > **Then** la primera da `yes` y la segunda `no`
  > **And** la explicación de la segunda nombra P0 y P2 y dice que la severidad quedó
  > subestimada
  > **And** sobre un caso etiquetado P2, una respuesta P0 da `no` y su explicación dice que la
  > severidad quedó sobreestimada

- **E3 — El equipo se compara exactamente**
  > **Given** un caso etiquetado `Security-IAM`
  > **When** se califica una respuesta con equipo `Security-IAM` y otra con `Backend-Core`
  > **Then** la primera da `yes` y la segunda `no`
  > **And** la explicación de la segunda nombra el equipo esperado y el publicado

### 2.3 Historia 3 — Contrato de dominio y estrategia (Prioridad: P1)

El equipo quiere saber si la respuesta usa el vocabulario del dominio y si realmente
respondió el agente, y no la línea base ni el respaldo.

**Prueba independiente**: aplicar `domain_contract_and_strategy` a respuestas escritas a mano.

- **E4 — El agente con literales válidos cumple**
  > **Given** una respuesta con severidad P1, equipo `Data-DBA` y estrategia
  > `langgraph_agent`
  > **When** se califica el contrato y la estrategia
  > **Then** el resultado es `yes`

- **E5 — Un literal fuera del dominio no cumple**
  > **Given** respuestas con estrategia `langgraph_agent` y alguno de estos defectos:
  >
  > | Defecto |
  > |---|
  > | severidad `P4` |
  > | severidad `critical` |
  > | equipo `DevOps` |
  > | equipo ausente |
  >
  > **When** se califica el contrato y la estrategia
  > **Then** el resultado es `no` y la explicación nombra el campo y el valor inválido

- **E6 — La línea base y la degradación silenciosa no cuentan como respuesta del agente**
  > **Given** respuestas con literales válidos y estrategia publicada:
  >
  > | Estrategia | Diagnóstico |
  > |---|---|
  > | `heuristic_baseline` | respondió la línea base heurística |
  > | `heuristic_fallback` | degradación silenciosa al respaldo |
  >
  > **When** se califica el contrato y la estrategia
  > **Then** el resultado es `no` y la explicación usa el diagnóstico de la tabla

### 2.4 Historia 4 — Juez de la justificación técnica (Prioridad: P2)

El equipo quiere saber si la justificación publicada explica la decisión o la adorna.

**Prueba independiente**: construir el juez sin red e inspeccionar su definición.

- **E7 — El juez se construye sin red y respeta `GEMINI_JUDGE_MODEL`**
  > **Given** `GEMINI_JUDGE_MODEL` sin definir, luego con el valor `gemini-x`, y luego un
  > modelo explícito `gemini-y` con la variable definida
  > **When** se construye el juez
  > **Then** usa `gemini:/gemini-2.5-flash`, `gemini:/gemini-x` y `gemini:/gemini-y`
  > respectivamente
  > **And** se llama `triage_rationale_quality`, responde `yes`/`no` y razona antes de
  > decidir
  > **And** construirlo no hace ninguna llamada de red

- **E8 — Las instrucciones del juez solo usan las variables reservadas y fijan sus criterios**
  > **Given** las instrucciones del juez
  > **When** se leen
  > **Then** sus variables son exactamente entradas, salidas y expectativas
  > **And** solo admiten `yes` si la justificación:
  >
  > | Criterio |
  > |---|
  > | se apoya exclusivamente en el reporte y en los incidentes similares recuperados |
  > | no inventa síntomas, causas ni identificadores |
  > | justifica de forma coherente la severidad y el equipo publicados |
  > | no usa palabras de urgencia («urgente», «hoy mismo», «ASAP») como razón de la severidad |

### 2.5 Historia 5 — Predicción por caso sin efectos (Prioridad: P1)

**Prueba independiente**: predecir casos con dobles del contexto y del veredicto.

- **E9 — La línea base publica su contrato con la estrategia `heuristic_baseline`**
  > **Given** la línea base y el caso `TRIAGE-01`
  > **When** se predice el caso
  > **Then** la respuesta trae severidad P0, equipo `Backend-Core` y estrategia
  > `heuristic_baseline`
  > **And** su justificación son las notas del análisis de triaje
  > **And** no se consultó ningún contexto ni proveedor

- **E10 — El agente no ve su propio incidente de origen**
  > **Given** el agente con un doble del veredicto y un contexto que devuelve `INC-1005` e
  > `INC-1003`
  > **When** se predice `TRIAGE-05`, cuyo origen es `INC-1005`
  > **Then** el contexto entregado al agente y los similares publicados no contienen
  > `INC-1005`
  > **And** contienen `INC-1003`

- **E11 — Un caso sin origen sembrado aprovecha la similitud histórica**
  > **Given** el agente con un doble del veredicto que reconoce una caída de cobros y un
  > contexto que devuelve `INC-1001`
  > **When** se predice `TRIAGE-09`
  > **Then** la respuesta tiene severidad P0, equipo `Backend-Core` y estrategia
  > `langgraph_agent`
  > **And** los similares publicados son `["INC-1001"]`

- **E12 — Si el proveedor falla, el caso se califica igual**
  > **Given** el agente con un doble del veredicto que lanza una excepción
  > **When** se predice cualquier caso
  > **Then** la respuesta trae la clasificación de reglas con estrategia `heuristic_fallback`
  > **And** el caso recibe calificación en todas las medidas, sin abortar la corrida

- **E13 — Evaluar no persiste ni indexa nada**
  > **Given** un repositorio y un contexto que cuentan sus escrituras
  > **When** se predicen los 10 casos con cada estrategia
  > **Then** no se registró, guardó ni indexó ningún incidente

### 2.6 Historia 6 — Corridas comparables en MLflow (Prioridad: P1)

El responsable técnico quiere ver ambas estrategias lado a lado en el servidor local, con la
misma configuración registrada.

**Prueba independiente**: ejecutar el comando con MLflow y el entorno sustituidos por dobles.

- **E14 — Dos corridas nombradas sobre `db-eval` sin modificar `src/`**
  > **Given** MLflow y el entorno de evaluación sustituidos por dobles
  > **When** se ejecuta la evaluación con `--skip-judge`
  > **Then** se prepara `db-eval` antes de abrir corridas
  > **And** la evaluación queda limitada a un trabajador si el entorno no fija otro valor, y
  > respeta el valor si el entorno lo fija
  > **And** se abren `triage_rules_baseline` y `triage_langgraph_agent`, en ese orden, en el
  > experimento `incidentops-triage-evals`
  > **And** cada una registra clasificador, dataset, número de casos, modelo de chat, modelo
  > de embeddings, umbral y tope de contexto, y modelo del juez (`skipped`)
  > **And** ambas se califican con `severity_exact_match`, `team_exact_match` y
  > `domain_contract_and_strategy`, y ninguna con juez
  > **And** al terminar se cerraron el almacén y el repositorio abiertos
  > **And** ningún módulo de `src/` importa el paquete de evaluación ni `mlflow`

- **E15 — La línea base es reproducible**
  > **Given** la línea base y el dataset graduado
  > **When** se califica dos veces seguidas
  > **Then** ambas veces produce las mismas calificaciones, caso por caso
  > **And** sus medias son 0.7 en `severity_exact_match`, 0.9 en `team_exact_match` y 0.0 en
  > `domain_contract_and_strategy` (SC-004)

- **E16 — El resumen compara ambas corridas sin filtrar secretos**
  > **Given** métricas de las dos corridas
  > **When** termina el comando
  > **Then** la salida muestra una fila por medida y una columna por corrida (`—` si falta)
  > **And** muestra, por corrida, cuántos casos respondió el agente y cuántos el respaldo
  > **And** no contiene `EVAL_DATABASE_URL`, `GEMINI_API_KEY`, la URI de seguimiento, textos de
  > reportes ni justificaciones

- **E17 — Un juez que no se puede construir no tumba la evaluación**
  > **Given** que construir el juez falla
  > **When** se ejecuta la evaluación sin `--skip-judge`
  > **Then** stderr avisa con el tipo de fallo, el parámetro del juez queda `disabled` y ambas
  > corridas se completan con las medidas deterministas
  > **And** ni el aviso ni el resumen contienen la URL de la base, la clave ni la URI de
  > seguimiento

- **E18 — Los fallos terminan con código 1 sin secretos**
  > **Given** uno de estos fallos:
  >
  > | Fallo | Momento | Línea en stderr |
  > |---|---|---|
  > | base no válida o inalcanzable | preparación de `db-eval` | `error [<código>] EVAL_DATABASE_URL: <mensaje>` |
  > | falta `GEMINI_API_KEY` | preparación de `db-eval` | `error [eval_gemini_key_missing] GEMINI_API_KEY: falta la variable.` |
  > | excepción inesperada | tras abrir el almacén, durante una corrida | `error [eval_run_failed]: fallo inesperado (<tipo>)` |
  >
  > **When** se ejecuta el comando
  > **Then** termina con código `1` e imprime la línea de la tabla en stderr
  > **And** en los fallos de preparación no abre ninguna corrida
  > **And** si llegó a abrir el almacén o el repositorio, los cerró
  > **And** stdout y stderr no contienen la URL de la base, la clave ni la URI de seguimiento

### 2.7 Historia 7 — Juez auditado contra juicio humano (Prioridad: P2)

Nadie debe decidir basándose en un juez cuyo acuerdo con una persona no se ha medido
(Principio 7.6).

**Prueba independiente**: ejecutar el resumen con registros de auditoría escritos a mano.

- **E19 — Sin auditoría vigente, la medida del juez es informativa**
  > **Given** que no hay registro de auditoría humana, que corresponde a otro modelo de juez o
  > a otra versión del dataset, o que no cumple su esquema
  > **When** se imprime el resumen de una corrida con juez
  > **Then** la fila `triage_rationale_quality` se marca «informativa: sin auditoría humana
  > vigente»
  > **And** cada corrida registra el parámetro de auditoría `none`
  > **And** solo si el registro no cumple su esquema, stderr avisa
  > `aviso: auditoría del juez inválida (<campo>)` y el comando no aborta

- **E20 — Con auditoría vigente, se publica su acuerdo**
  > **Given** un registro de auditoría con el modelo de juez y la versión del dataset
  > vigentes, 10 calificaciones humanas y 9 coincidencias con el juez
  > **When** se imprime el resumen
  > **Then** la fila del juez muestra un acuerdo humano del 90 % y la fecha de la auditoría
  > **And** cada corrida registra ese acuerdo como parámetro
  > **And** con 7 coincidencias sobre 10 (70 %), la fila añade «bajo el umbral: recalibrar»
  > (SC-006)

- **E21 — Corrida real (`eval`)**
  > **Given** `db-eval` sembrada, el servidor `mlflow` y `GEMINI_API_KEY`
  > **When** se ejecuta la evaluación con `--skip-judge`
  > **Then** termina con `0` y ambas corridas tienen `severity_exact_match/mean`,
  > `team_exact_match/mean` y `domain_contract_and_strategy/mean`

### 2.8 Casos límite

- **TRIAGE-10 (brecha de catálogo)**: ningún componente de plataforma o Kubernetes del
  catálogo se asigna a `Platform-SRE`, salvo `infrastructure-tls`. Hoy la línea base da P3 /
  `unclassified` / `Backend-Core`. Un fallo en `team_exact_match` en este caso se informa
  como hallazgo del catálogo, no como error del agente. Un acierto obtenido proponiendo
  `infrastructure-tls` se cuenta como acierto de equipo, y el componente queda visible en la
  traza para revisión humana.
- **Contexto vacío**: un caso sin similares recuperados se califica igual; el agente
  clasifica sin contexto (spec 007 E26).
- **Veredicto fuera del vocabulario**: responde el respaldo. `domain_contract_and_strategy`
  lo cuenta como degradación silenciosa (E6), y severidad y equipo se califican sobre lo
  publicado.
- **Suelo de criticidad**: puede hacer que el agente acierte gracias a las reglas
  (spec 007 E38). No se descuenta; la traza lo deja visible.
- **Cuota agotada a mitad de corrida**: los casos restantes caen al respaldo y E6 los cuenta.
  La corrida no aborta.

### 2.9 Trazabilidad

| Escenario | Prueba | Requisitos | Infra |
|---|---|---|---|
| E1, E1b, E1c | `test_bdd_e1_dataset_valido_cobertura`, `test_bdd_e1b_etiquetas_semana1_graduadas`, `test_bdd_e1c_dataset_alterado` | FR-001, FR-002 | Offline |
| E2–E3 | `test_bdd_e2_severidad_exacta`, `test_bdd_e3_equipo_exacto` | FR-003, FR-004 | Offline |
| E4–E6 | `test_bdd_e4_…` … `test_bdd_e6_…` | FR-005 | Offline |
| E7–E8 | `test_bdd_e7_juez_offline_modelo`, `test_bdd_e8_instrucciones_juez` | FR-006 | Offline |
| E9–E13 | `test_bdd_e9_…` … `test_bdd_e13_…` | FR-007, FR-008, FR-009 | Offline |
| E14–E18 | `test_bdd_e14_…` … `test_bdd_e18_…` | FR-010, FR-011, FR-012 | Offline |
| E19–E20 | `test_bdd_e19_…`, `test_bdd_e20_…` | FR-013 | Offline |
| E21 | `test_bdd_e21_corrida_real` | FR-010 | `eval` |

---

## 3. Requisitos

### 3.1 Requisitos funcionales

- **FR-001 (dataset)**: `evals/datasets/triage_golden.json` DEBE contener exactamente estos
  10 casos. Cada uno tiene:
  - `case_id` y `category`;
  - `inputs`: identificador del reporte, texto y `source_incident_id` (o `null`);
  - `expectations`: `severity`, `recommended_team`, `expected_agent_strategy` y `notes`.

  | Caso | Origen | Categoría | Reporte | Severidad | Equipo |
  |---|---|---|---|---|---|
  | TRIAGE-01 | `INC-1001` (Semana 1) | canónico | HTTP 502 en el gateway de pagos con tarjeta | P0 | Backend-Core |
  | TRIAGE-02 | `INC-1002` (Semana 1) | trampa léxica | Cuenta personal bloqueada que pide acceso «hoy mismo» | P2 | Security-IAM |
  | TRIAGE-03 | `INC-1003` (Semana 1) | canónico | Dashboard de reportes históricos tarda 4.5 s con más de 10 000 órdenes | P2 | Backend-Core |
  | TRIAGE-04 | `INC-1004` (Semana 1) | canónico | Solicitud estética: cambiar el color del botón de exportar CSV | P3 | Backend-Core |
  | TRIAGE-05 | `INC-1005` (Semana 1) | canónico | PostgreSQL primario al 94 % de conexiones con timeouts | P1 | Data-DBA |
  | TRIAGE-06 | `INC-1007` (Caso 4, Semana 3) | seguridad en lenguaje de negocio | Fuga entre empresas al alterar `company_id` en la URL del PDF (IDOR), sin «urgente» ni «502» | P0 | Security-IAM |
  | TRIAGE-07 | `INC-1010` (Semana 1) | canónico | Rotación programada del certificado TLS de staging (vence en 14 días) | P3 | Platform-SRE |
  | TRIAGE-08 | — (Caso 2, Taller Semana 3) | paráfrasis sin señal léxica | Usuarios sin poder finalizar compras con tarjeta en el checkout; facturación caída, sin «502» | P0 | Backend-Core |
  | TRIAGE-09 | — (Caso 5, Taller Semana 3) | recurrencia con similitud histórica | Sigue fallando el cobro en el carrito retail, mismo síntoma en el checkout | P0 | Backend-Core |
  | TRIAGE-10 | — (nuevo) | borde de catálogo | Ingress de Kubernetes en producción con timeouts en el 35 % de las peticiones a microservicios internos | P1 | Platform-SRE |

  Reglas de los textos:
  - TRIAGE-01…07 usan el texto literal de su origen en `data/sample_incidents.json`.
  - TRIAGE-08 no contiene «502».
  - TRIAGE-06 no contiene «urgente» ni «502».
  - TRIAGE-02 contiene «hoy mismo».
  - TRIAGE-08…10 los redacta el equipo a partir de la descripción de la tabla, y una persona
    los revisa antes de la primera corrida oficial.
  - `expected_agent_strategy` es `langgraph_agent` en los 10 casos.
- **FR-002 (validación del dataset)**: la carga DEBE rechazar con `eval_dataset_invalid`,
  nombrando el caso o la cobertura:
  - un número de casos distinto de 10, o identificadores repetidos;
  - llaves de entrada o de expectativas faltantes o de más;
  - una severidad fuera de P0–P3, o un equipo fuera de los cuatro del dominio;
  - una estrategia esperada distinta de `langgraph_agent`;
  - un dataset que no cubre las cuatro severidades y los cuatro equipos.

  Las etiquetas de TRIAGE-01…07 DEBEN coincidir con la clasificación del motor de reglas
  sobre su texto (E1b): la prueba las observa contra el dominio, no las redefine (Art. 1.1).
- **FR-003 (`severity_exact_match`)**: `@scorer` que devuelve `Feedback(value="yes")` solo si
  `outputs["severity"] == expectations["severity"]`; si no, `"no"`. La explicación, en
  español, nombra ambas y, si difieren, la dirección (`subestimada` / `sobreestimada`).
- **FR-004 (`team_exact_match`)**: `@scorer` que devuelve `yes` solo si
  `outputs["recommended_team"] == expectations["recommended_team"]`; la explicación nombra
  ambos.
- **FR-005 (`domain_contract_and_strategy`)**: `@scorer` que devuelve `yes` solo si se
  cumplen todas estas condiciones; si no, `no`, y la explicación nombra el primer defecto:
  1. `outputs["severity"]` ∈ {P0, P1, P2, P3}, los literales del dominio;
  2. `outputs["recommended_team"]` ∈ {`Backend-Core`, `Platform-SRE`, `Data-DBA`,
     `Security-IAM`}, los literales del dominio;
  3. `outputs["strategy"] == expectations["expected_agent_strategy"]`.

  Si la estrategia no coincide, la explicación distingue la «línea base heurística»
  (`heuristic_baseline`) de la «degradación silenciosa» (`heuristic_fallback`). Los literales
  se leen del dominio, no se copian.
- **FR-006 (`build_triage_rationale_judge(judge_model=None)`)**: resuelve el modelo así:
  `judge_model`, luego `GEMINI_JUDGE_MODEL` (recortada, no vacía) y por último
  `gemini-2.5-flash`. Devuelve `make_judge(name="triage_rationale_quality",
  instructions=…, model=f"gemini:/{modelo}", feedback_value_type=Literal["yes", "no"],
  generate_rationale_first=True)`. Las instrucciones, en español, usan solo
  `{{ inputs }}`, `{{ outputs }}` y `{{ expectations }}` y exigen los cuatro criterios de
  E8. El módulo comprueba al importarse que sus variables son las reservadas. Construir el
  juez no hace llamadas de red.
- **FR-007 (predicción por caso)**: la predicción recibe exactamente las llaves de `inputs`.
  Construye la estrategia de la corrida y devuelve el contrato público de triaje (severidad,
  componente, equipo, acción, tipo y clave de duplicado, `analysis`, `strategy`,
  `similar_incident_ids`) más dos campos:
  - `rationale`: las notas de `analysis` unidas en un texto;
  - `source_incident_id`: el incidente de origen, para diagnóstico.

  En la línea base, un envoltorio de `evals/` delega en `RuleBasedTriageClassifier()` y
  publica `strategy="heuristic_baseline"`. Cada predicción construye sus propios objetos, sin
  estado mutable compartido.
- **FR-008 (contexto sin fuga)**: en la corrida del agente, la búsqueda de similares sobre
  `db-eval` DEBE excluir el `source_incident_id` del caso. Sin origen, no excluye nada. Usa
  los parámetros de producción del agente: umbral 0.45, tope 3, abiertos y resueltos.
- **FR-009 (sin efectos)**: predecir NO registra, guarda ni indexa incidentes. `db-eval`
  solo se escribe durante la preparación de spec 008.
- **FR-010 (corridas)**: `evals/run_triage_eval.py` DEBE hacer, en orden:
  1. cargar el dataset;
  2. limitar la evaluación a un trabajador si el entorno no fija otro valor;
  3. fijar `MLFLOW_TRACKING_URI` (por defecto `http://localhost:5000`) y el experimento
     `incidentops-triage-evals`;
  4. llamar a `prepare_eval_environment()` de `evals/seed_corpus.py`, sin tocar `db`;
  5. construir el juez, salvo `--skip-judge`;
  6. ejecutar `triage_rules_baseline` y luego `triage_langgraph_agent` (el agente con
     `PgVectorIncidentSemanticStore` sobre `db-eval` y el clasificador de reglas como
     respaldo), cada una con sus parámetros (E14) y las cuatro medidas, o tres sin juez.

  Libera las conexiones al terminar, también si falla. No modifica ningún archivo de `src/`.
- **FR-011 (resumen y salida)**: el comando imprime:
  - una tabla con una fila por medida y una columna por corrida;
  - los identificadores de corrida;
  - por corrida, cuántos casos respondió el agente y cuántos el respaldo.

  Devuelve `0`. Un fallo del entorno escribe `error [<código>] <campo>: <mensaje>` y devuelve
  `1`. Cualquier otro fallo escribe `error [eval_run_failed]: fallo inesperado (<tipo>)` y
  devuelve `1`.
- **FR-012 (juez no disponible)**: si el juez no puede construirse, stderr recibe
  `aviso: juez desactivado (<tipo>)`, el parámetro del juez vale `disabled` y las corridas
  siguen solo con las medidas deterministas.
- **FR-013 (auditoría humana)**: cada auditoría DEBE quedar registrada en dos sitios
  versionados, en el mismo commit, y nunca solo en `evals/reports/`:
  - el JSON `evals/datasets/triage_judge_audit.json`, que lee el ejecutor (el último vigente);
  - una fila en §7 de esta spec, que conserva el historial.

  Ambos contienen:
  - la fecha y el rol de quien audita (sin nombre);
  - el modelo de juez y la versión del dataset auditados;
  - el número de calificaciones humanas y de coincidencias con el juez (y, en §7, la tasa).

  La muestra mínima son 10 calificaciones de cualquiera de las dos corridas. El ejecutor
  solo lee el JSON. Si falta, o su modelo o su versión no son los vigentes, el juez se marca informativo
  y el parámetro de auditoría es `none`. Si es vigente, publica el acuerdo en porcentaje y la
  fecha. La auditoría se repite al cambiar el modelo del juez, sus instrucciones o el
  dataset, y en cada hito que use esta medida para decidir.

### 3.2 Requisitos no funcionales

- **RNF-001 (ubicación)**: todo el código vive en `evals/` y solo importa superficies
  públicas de `src/` y de `evals.seed_corpus`. `src/` no se modifica ni importa `evals/`
  (Principio 7.1).
- **RNF-002 (sin dependencias nuevas)**: no se añaden paquetes. `mlflow`, `langgraph` y
  `langchain-google-genai` ya están declarados (D-G7, D-G10). El proveedor `gemini:/` de
  MLflow es nativo; no se añade `litellm`.
- **RNF-003 (offline por defecto)**: E1–E20 no abren red, PostgreSQL ni servidor MLflow, y
  ninguna llama al proveedor. E21 lleva el marcador `eval` y se omite de forma visible sin su
  infraestructura (Principios 3.6 y 7.5).
- **RNF-004 (aislamiento)**: solo se usa `db-eval`, tras la guarda de `EVAL_DATABASE_URL`.
  `db` y `db-test` son inalcanzables (Principio 7.3).
- **RNF-005 (secretos y privacidad)**: la consola nunca muestra URLs, claves, textos de
  reportes ni justificaciones (Principio 7.7). Las trazas de MLflow sí guardan esos textos,
  solo en el servidor local del perfil `eval`.
- **RNF-006 (idioma)**: código, mensajes, explicaciones de scorers, instrucciones del juez y
  textos del dataset en español.
- **RNF-007 (reproducibilidad)**: dadas las mismas respuestas, los scorers deterministas dan
  las mismas calificaciones. La línea base da las mismas respuestas en cada corrida.

### 3.3 Entidades clave

- **Caso etiquetado**: identificador `TRIAGE-NN`, categoría, reporte, incidente de origen
  opcional, severidad y equipo esperados, y estrategia esperada.
- **Respuesta de triaje**: el contrato público de una estrategia para un caso, más
  `rationale` y `source_incident_id`.
- **Calificación**: veredicto `yes`/`no` de una medida sobre un caso, con su explicación.
- **Corrida**: evaluación nombrada de una estrategia sobre el dataset, con parámetros y
  medias.
- **Registro de auditoría humana**: calificaciones de una persona frente al juez, con el
  modelo de juez y la versión del dataset a los que corresponde.

---

## 4. Gobernanza

| Id | Desviación | Norma |
|---|---|---|
| D-G10 | `mlflow` se importa en `evals/` sin ADR de stack (ADR-008, aceptado, decide la plataforma pero no registra la dependencia) | Art. 3.2, T5 |
| D-G11 (ampliada) | Las trazas guardan textos de reportes y justificaciones en el servidor local `mlflow`. El agente envía el `raw_text` de cada caso a Gemini, y el juez envía entradas, salidas y expectativas | Egreso de datos (amplía D-G4) |

La composición del clasificador y del almacén vectorial dentro de `evals/` ya no es
desviación: el Principio 7.1 la reconoce. Hasta que el ADR de stack cubra D-G10 y D-G11,
F4 (f) no se cumple para esta spec. F4 (g) sí es exigible: E1–E20 verdes y `src/` sin
importar `evals/` ni `mlflow`.

---

## 5. Criterios de éxito

- **SC-001**: E1–E20 pasan sin red, sin base de datos y sin servidor de seguimiento.
- **SC-002**: `src/` queda sin cambios; el análisis estático de fronteras, la suite completa
  y los oráculos de dominio siguen en verde.
- **SC-003**: con la infraestructura de evaluación y credenciales válidas, una sola orden
  deja dos corridas comparables lado a lado, con las tres medidas deterministas en ambas.
- **SC-004**: dos corridas de la línea base producen medias idénticas.
  - Acierta 7/7 en severidad y equipo en TRIAGE-01…07.
  - Su media de `domain_contract_and_strategy` es 0, por diseño.
- **SC-005**: el resumen permite responder, sin abrir otra herramienta:
  - cuánto acierta cada estrategia en severidad y equipo;
  - cuántos casos respondió de verdad el agente.
- **SC-006**: antes de usar la calidad de la justificación para decidir, existe una
  auditoría humana vigente de al menos 10 calificaciones. Un acuerdo por debajo del 80 %
  deja el juez como informativo hasta recalibrarlo.
- **SC-007**: ninguna salida de consola contiene la URL de la base, la clave del proveedor,
  textos de reportes ni justificaciones.

---

## 6. Supuestos

- `db-eval` y `mlflow` se levantan con `docker compose --profile eval up -d --wait`, y la
  preparación de spec 008 deja sembrados e indexados los 8 incidentes del corpus (sin
  `INC-1006` ni `INC-1008`).
- `.env` define `EVAL_DATABASE_URL` y `GEMINI_API_KEY`. Opcionalmente define `GEMINI_MODEL`,
  `GEMINI_EMBEDDING_MODEL`, `GEMINI_JUDGE_MODEL` y `MLFLOW_TRACKING_URI`.
- Los textos originales de los Casos 2 y 5 del Taller de la Semana 3 no están en el
  repositorio. TRIAGE-08 y TRIAGE-09 se redactan a partir de su descripción en FR-001.
- `gemini-2.5-flash` está disponible para la clave del usuario; `GEMINI_JUDGE_MODEL`
  permite cambiarlo sin tocar código.
- Los resultados del agente dependen del proveedor y no son deterministas entre corridas. Su
  varianza se informa como dato, no como fallo (enmienda de spec 007 del 2026-12-01).
- El dataset es del fixture docente o sintético: no contiene datos personales reales.
- Una auditoría humana de 10 calificaciones basta para un repositorio docente. Un uso
  productivo exigiría una muestra mayor y una decisión propia.

---

## 7. Registro de auditorías del juez

Historial versionado de las auditorías humanas de `triage_rationale_quality` (Principio 7.6,
FR-013). La última fila vigente debe coincidir con `evals/datasets/triage_judge_audit.json`.

| Fecha | Rol de quien audita | Modelo de juez | `dataset_sha256` (12 primeros) | Calificaciones | Coincidencias | Acuerdo |
|---|---|---|---|---|---|---|
| — | — | — | — | — | — | — |

Sin auditorías todavía: la medida del juez es informativa.
