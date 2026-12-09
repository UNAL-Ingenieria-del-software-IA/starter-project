# Especificación de funcionalidad: Suite offline de evaluaciones de duplicados (Semana 4)

**Rama de la funcionalidad**: `feat/spec-008-009-evals` (specs 008–011 viajan juntas, aún sin
fusionar)

**Creado**: 2026-12-08

**Estado**: Borrador para revisión. Se escribe **antes** de la suite (Constitución, F1). No
modifica ningún archivo de `src/`.

**Entrada**: petición del usuario del 2026-12-08 para crear `tests/test_week4_dedup_evals.py`,
con pruebas 100 % offline (sin Gemini, Docker ni servidor MLflow) sobre el corpus de
evaluación, el dataset golden, los scorers, el juez y el reporte Markdown.

**Respaldo**: `docs/constitution.md` (prevalece), `AGENTS.md`, spec 008 (corpus y guarda de
`EVAL_DATABASE_URL`), spec 009 (dataset, scorers y juez) y spec 010 (render del reporte).

**Autoridad**: subordinada a la Constitución.

---

## Resumen

Las piezas de la evaluación de duplicados ya tienen pruebas, pero repartidas en tres suites
(`test_spec_008…`, `test_spec_009…`, `test_spec_010…`) y mezcladas con escenarios `postgres` y
`eval` que necesitan infraestructura. La Semana 4 necesita **una** suite que un estudiante
pueda correr en frío, sin `.env`, sin Docker y sin red, y que recorra la cadena completa:

```text
sample_incidents.json ─► corpus (8) ─► siembra en dobles en memoria
dedup_golden.json (8 casos) ─► scorers deterministas ─► Feedback yes/no
juez LLM (construido, nunca invocado)
RunReport/CaseReport/FeedbackReport ─► render_experiment_markdown ─► Markdown
```

Es **infraestructura de pruebas**, no una capacidad del producto: no añade rutas, subcomandos,
herramientas MCP ni campos de contrato.

---

## Clarifications

### Session 2026-12-08

- Q: La petición nombra `load_seed_corpus()`, pero spec 008 define `load_eval_corpus()`.
  → A: Decisión del usuario: se añade el alias público `load_seed_corpus = load_eval_corpus`
  en `evals/seed_corpus.py` (misma función, no un envoltorio). Spec 008 §6.1 se enmienda.
- Q: La petición exige `ValueError`, pero `EvalSeedError` hereda de `RuntimeError`. → A:
  Decisión del usuario: `EvalSeedError` hereda de `(RuntimeError, ValueError)`. Los `except
  ValueError` existentes en `evals/` envuelven solo `create_repository`, que nunca lanza
  `EvalSeedError`, así que ningún flujo cambia. Spec 008 §6.1 se enmienda.
- Q: ¿`judge_model="gemini-2.5-flash"` debe dar `gemini:/gemini-3.5-flash-lite`? → A: No.
  Decisión del usuario: la prueba construye el juez con
  `judge_model="gemini-3.5-flash-lite"` y espera la URI `gemini:/gemini-3.5-flash-lite`. La
  precedencia de spec 009 FR-004 (argumento → `GEMINI_JUDGE_MODEL` → defecto) no cambia.
- Q: La petición sitúa `db-eval` en `:5433`, pero `docker-compose.yml` lo publica en `:5434`
  (`5433` es el puerto de `db`). → A: La guarda de spec 008 FR-002/FR-003 decide por el
  nombre de la base (sufijo `_eval`) y por la terna host/puerto/base frente a
  `DATABASE_URL`, nunca por el puerto aislado. La suite acepta las dos URL
  (`:5433/incidentops_eval` y `:5434/incidentops_eval`) y rechaza `incidentops` en cualquier
  puerto.

---

## 1. Alcance

### 1.1 Dentro del alcance

- `tests/test_week4_dedup_evals.py`, sin marcadores: corre en el `pytest -v` por defecto.
- Alias `load_seed_corpus` y jerarquía `EvalSeedError(RuntimeError, ValueError)` en
  `evals/seed_corpus.py`, con su nota de enmienda en spec 008.
- `AGENTS.md`: comando de la suite y mención en la lista de escenarios BDD.

### 1.2 Fuera del alcance

- Cambios en `src/`, en `dedup_golden.json`, en los scorers, en el juez o en el inspector.
- Escenarios contra PostgreSQL, Docker, Gemini o el servidor MLflow: siguen en las suites de
  specs 008–010 con sus marcadores `postgres`/`docker`/`eval`.
- Retirar o fusionar las suites existentes.

---

## 2. Historias de usuario

- **H1 — Corpus sin base de datos.** Como estudiante, quiero comprobar que el corpus canónico
  se carga y se siembra sobre dobles en memoria, para entender la siembra sin levantar
  `db-eval`.
- **H2 — Guarda de la URL de evaluación.** Como estudiante, quiero ver que la guarda acepta la
  base de evaluación y rechaza la operativa con `ValueError`, para no truncar la base real por
  error.
- **H3 — Dataset golden balanceado.** Como evaluador, quiero que el golden tenga 8 casos
  válidos, 2 por categoría, para que las métricas `*/mean` sean comparables entre corridas.
- **H4 — Scorers y juez sin red.** Como evaluador, quiero ver los `Feedback` `yes`/`no` de los
  scorers deterministas y confirmar que el juez se construye sin llamar a Gemini.
- **H5 — Reporte Markdown.** Como evaluador, quiero que el render del inspector produzca la
  tabla comparativa y el detalle caso por caso con cada `Feedback`.

---

## 3. Escenarios de aceptación (BDD)

Cada escenario `En` se automatiza 1:1 como `test_bdd_e<n>_…` en
`tests/test_week4_dedup_evals.py` (Constitución Art. 3.4).

**Precondición común (FR-002)**: la red está bloqueada (`socket.socket.connect`,
`psycopg.connect` y `urllib.request.urlopen` lanzan `AssertionError`) y el entorno no tiene
`GEMINI_API_KEY`, `GEMINI_JUDGE_MODEL`, `MLFLOW_TRACKING_URI`, `DATABASE_URL` ni
`EVAL_DATABASE_URL`.

### H1 — Corpus

- **E1 — Carga del corpus canónico.**
  > **Given** `data/sample_incidents.json` con `INC-1001`…`INC-1010`
  > **When** se llama `load_seed_corpus()`
  > **Then** devuelve exactamente 8 `CorpusIncident` en el orden de `CANONICAL_IDS`
  > **And** ninguno es `INC-1006` ni `INC-1008`
  > **And** todos tienen `status="OPEN"`, `raw_text` no vacío y `load_seed_corpus is load_eval_corpus`.

- **E2 — Siembra sobre dobles en memoria.**
  > **Given** un `InMemoryIncidentRepository` y un `InMemorySemanticSearch` vacíos
  > **When** se llama `seed_eval_corpus(repository, store)`
  > **Then** devuelve los 8 ids canónicos en orden
  > **And** el repositorio contiene los 8, iguales a los del corpus
  > **And** la tienda registró exactamente 8 llamadas a `index_incident`
  > **And** sin tienda (`semantic_store=None`) solo se guardan, y repetir la siembra no duplica nada.

### H2 — Guarda de `EVAL_DATABASE_URL`

- **E3 — Acepta la base de evaluación.**
  > **Given** `DATABASE_URL=postgresql://incidentops:incidentops@127.0.0.1:5433/incidentops`
  > **When** `resolve_eval_database_url(environ)` recibe
  > `EVAL_DATABASE_URL` = `…@127.0.0.1:5433/incidentops_eval` o `…@127.0.0.1:5434/incidentops_eval`
  > (con espacios alrededor)
  > **Then** devuelve la URL recortada, sin abrir conexiones.

- **E4 — Rechaza la base operativa y los valores vacíos.**
  > **Given** un entorno inyectado
  > **When** `EVAL_DATABASE_URL` apunta a `incidentops` (puerto 5433 o 5434), es `""`, es
  > `"   "`, falta, o es una URL `_eval` idéntica a `DATABASE_URL`
  > **Then** se lanza `ValueError` (instancia de `EvalSeedError`) con el código
  > `eval_database_name`, `eval_database_url_missing` o `eval_database_is_runtime`
  > **And** el mensaje no contiene la URL, el host ni la contraseña.

### H3 — Dataset golden

- **E5 — Ocho casos válidos y balanceados.**
  > **Given** `evals/datasets/dedup_golden.json`
  > **When** se lee
  > **Then** hay 8 casos con `case_id` e `incident_id` únicos y las llaves completas de
  > `inputs` (`incident_id`, `title`, `raw_text`, `duplicate_group_key`) y `expectations`
  > (`is_duplicate`, `duplicate_of`, `expected_agent_strategy`, `notes`)
  > **And** hay exactamente 4 categorías con 2 casos cada una
  > **And** los positivos (`Duplicado léxico`, `Duplicado parafraseado`) tienen `duplicate_of`
  > no vacío dentro de `CANONICAL_IDS`; los negativos (`Trampa falso positivo`,
  > `Incidente único`), `duplicate_of` vacío
  > **And** ningún `incident_id` de consulta está en `CANONICAL_IDS`
  > **And** `load_dedup_dataset()` lo acepta.

### H4 — Scorers y juez

- **E6 — `duplicate_decision_exact`.**
  > **Given** salidas iguales a las expectativas (positivo y negativo)
  > **Then** devuelve un `Feedback` con `value="yes"`
  > **Given** la decisión opuesta, o la decisión correcta con otros ids
  > **Then** devuelve un `Feedback` con `value="no"` y rationale no vacío.

- **E7 — `short_circuit_strategy`.**
  > **Given** la estrategia obtenida igual a la esperada (`langgraph_semantic_agent` o
  > `semantic_short_circuit`) **Then** `Feedback` `"yes"`
  > **Given** otra estrategia o `heuristic_fallback` **Then** `Feedback` `"no"`.

- **E8 — Juez construido sin red.**
  > **Given** la red bloqueada
  > **When** `build_dedup_rationale_judge(judge_model="gemini-3.5-flash-lite")`
  > **Then** `judge.model == "gemini:/gemini-3.5-flash-lite"`, `judge.name ==
  > "dedup_rationale_groundedness"`, `judge.aggregations == ["mean"]` y sus variables son
  > `{inputs, outputs, expectations}`.

### H5 — Reporte

- **E9 — Tabla comparativa y detalle con Feedback.**
  > **Given** dos `RunReport` (`dedup_heuristic_baseline`, `dedup_langgraph_agent`) cuyos
  > `FeedbackReport` se construyen con los `Feedback` reales de E6/E7
  > **When** `render_experiment_markdown("incidentops-dedup-evals", runs)`
  > **Then** empieza con `# Experimento \`incidentops-dedup-evals\``
  > **And** la tabla comparativa tiene la fila `| métrica | dedup_heuristic_baseline | dedup_langgraph_agent |`,
  > las métricas `*/mean` con 3 decimales, `—` donde una corrida no tiene la métrica y las filas `run_id` e `inicio (UTC)`
  > **And** hay una sección `##` por corrida y los casos `### INC-… (DEDUP-…)` salen ordenados por `incident_id`
  > **And** cada caso muestra la tabla `| name | value | rationale |` con `yes`/`no` y el rationale del scorer
  > **And** dos llamadas con la misma entrada dan el mismo texto.

---

## 4. Requisitos

### 4.1 Funcionales

- **FR-001**: `tests/test_week4_dedup_evals.py` DEBE automatizar E1–E9 como
  `test_bdd_e1…e9`, sin marcadores `postgres`, `docker` ni `eval`.
- **FR-002**: una fixture `autouse` DEBE bloquear la red (`socket.socket.connect`,
  `psycopg.connect`, `urllib.request.urlopen`) y limpiar las variables de entorno de la
  precondición común, de modo que una llamada externa accidental falle la prueba.
- **FR-003**: `evals/seed_corpus.py` DEBE exponer `load_seed_corpus` como alias de
  `load_eval_corpus` (`load_seed_corpus is load_eval_corpus`).
- **FR-004**: `EvalSeedError` DEBE heredar de `RuntimeError` y de `ValueError`, conservando su
  formato `[<código>] <campo>: <mensaje>` y sus atributos `code`, `field`, `message`.
- **FR-005**: la suite DEBE reutilizar los dobles de `tests/doubles.py`
  (`InMemoryIncidentRepository`, `InMemorySemanticSearch`) y las superficies públicas de
  `evals/`; no define dobles nuevos de repositorio ni de tienda.

### 4.2 No funcionales

- **RNF-001 (offline)**: la suite pasa con Docker y MLflow apagados, sin `.env` y sin red; no
  reporta ningún `SKIPPED`.
- **RNF-002 (rapidez)**: la suite completa tarda menos de 10 s en la máquina del curso
  (importar `mlflow` domina el tiempo).
- **RNF-003 (sin secretos)**: ninguna aserción imprime URLs con credenciales; las URL de
  prueba usan las credenciales de desarrollo de `docker-compose.yml`.

---

## 5. Gobernanza

- Sin desviaciones nuevas. La suite importa `mlflow` y `evals.run_dedup_eval`, ya cubiertos por
  D-G9/D-G10 (specs 008–009); hereda su estado: F4 (f) no se cumple para spec 011 hasta que el
  ADR de stack registre `mlflow`.
- Enmienda de spec 008 §6.1 (FR-003, FR-004 de este spec), por decisión del usuario.

## 6. Supuestos

- `data/sample_incidents.json` y `evals/datasets/dedup_golden.json` no cambian; si cambian,
  E1, E2 y E5 deben revisarse junto con spec 008 §4 y spec 009.
- La API de `mlflow` 3.18 (`make_judge`, `Feedback`) se mantiene: `make_judge` no abre red al
  construir el juez.
