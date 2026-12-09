# Especificación de funcionalidad: Evaluación MLflow del detector de duplicados

**Rama de la funcionalidad**: `009-dedup-mlflow-evals`

**Creado**: 2026-12-08

**Estado**: Borrador para revisión. Se escribe **antes** de implementar (Constitución, F1).
No modifica ningún archivo de `src/`: añade módulos en `evals/` y su suite de pruebas.

**Entrada**: petición del usuario del 2026-12-08 para diseñar e implementar
`evals/scorers/dedup_scorers.py` (con `evals/scorers/__init__.py`) y
`evals/run_dedup_eval.py`, que comparan con MLflow 3 el detector determinista
(`HeuristicDuplicateDetector`) y el detector LangGraph (`LangGraphDuplicateDetector`) sobre
el dataset `evals/datasets/dedup_golden.json` y el corpus de `db-eval` (spec 008).

**Respaldo**: `docs/constitution.md` (prevalece), `AGENTS.md`, spec 006 (búsqueda
semántica), spec 007 Parte I (detector LangGraph) y spec 008 (corpus aislado en `db-eval`).

**Autoridad**: subordinada a la Constitución.

---

## Resumen

Spec 008 deja `db-eval` con ocho incidentes canónicos sembrados e indexados. Esta
funcionalidad **mide** sobre ese corpus cuánto aporta la vía semántica + LLM frente a la
señal exacta por clave, con dos corridas MLflow nombradas y comparables:

1. `dedup_heuristic_baseline` — `HeuristicDuplicateDetector` (solo `duplicate_group_key`).
2. `dedup_langgraph_agent` — `LangGraphDuplicateDetector` (clave + pgvector + verificador
   Gemini).

Cada corrida usa `mlflow.genai.evaluate` con scorers deterministas
(`duplicate_decision_exact`, `short_circuit_strategy`) y, opcionalmente, un juez LLM
(`dedup_rationale_groundedness`) creado con `make_judge`. Al final se imprime una tabla
comparativa de métricas.

Es **infraestructura de evaluación**, no una capacidad del producto: no añade rutas,
subcomandos, herramientas MCP ni campos de contrato.

---

## Clarifications

### Session 2026-12-08

- Q: ¿Cómo se obtiene `strategy` si `detect_open_duplicates` no la devuelve (solo va al log)?
  → A: Con envoltorios de registro en `evals/` que delegan en la tienda semántica y en el
  verificador, inyectados por los parámetros públicos del constructor de
  `LangGraphDuplicateDetector`. Derivación: `semantic_search == "unavailable"` →
  `heuristic_fallback`; verificador invocado → `langgraph_semantic_agent` (el
  `llm_verified` interno); si no → `semantic_short_circuit`. No se lee el log ni se toca
  `src/`.
- Q: ¿Por qué `langgraph_semantic_agent` y no `llm_verified`? → A: Es el vocabulario del
  dataset (`expected_agent_strategy`). El runner traduce; el código del detector no cambia.
- Q: ¿De dónde sale `outputs["rationale"]`, si el verificador solo devuelve
  `duplicate_ids`? → A: Plantilla determinista armada con la evidencia que vio el detector
  (señal por clave, candidatos con título/similitud/fragmento, ids confirmados y
  descartados). Decisión del usuario del 2026-12-08: no se cambia el prompt de producción ni
  se inyecta otro verificador. El juez mide si esa explicación es fiel a la evidencia.
- Q: ¿Qué es `is_duplicate`? → A: `outputs["duplicate_of"]` es la unión ordenada de
  `duplicate_of` (clave, spec 003) y los ids de `possible_duplicates` (semántica, spec
  006/007); `is_duplicate = bool(unión)`. Así DEDUP-03/04, con clave sintética propia, solo
  aciertan por la vía semántica.
- Q: ¿Las consultas se guardan o indexan? → A: No. `predict_fn` llama al detector
  directamente, no a `IncidentService.create_incident`. Si se guardaran, `INC-1006`
  (DEDUP-01) contaminaría a `INC-3101` (DEDUP-02), que comparte su clave.
- Q: ¿Hace falta `litellm` para el juez `gemini:/…`? → A: No. En MLflow 3.18.0 `gemini` es un
  proveedor nativo del AI Gateway (`GatewayAdapter`) y lee `GEMINI_API_KEY`. Decisión del
  usuario: no añadir dependencias; si el juez no puede construirse, se desactiva con aviso
  y corren solo los scorers deterministas.
- Q: ¿`short_circuit_strategy` corre en la línea base? → A: No. El detector heurístico no
  tiene estrategia de agente y daría `no` por construcción; la métrica solo tiene sentido en
  la corrida LangGraph.
- Q: ¿Paralelismo? → A: `mlflow.genai.evaluate` ejecuta `predict_fn` en varios hilos. Cada
  llamada construye su propio detector y sus propios envoltorios (sin estado compartido
  mutable), y el runner fija `MLFLOW_GENAI_EVAL_MAX_WORKERS=1` si no está definido, para
  respetar los límites de cuota de Gemini y que las corridas sean comparables.

---

## 1. Alcance

### 1.1 Dentro del alcance

- `evals/scorers/__init__.py` y `evals/scorers/dedup_scorers.py`.
- `evals/run_dedup_eval.py` y su comando `python -m evals.run_dedup_eval [--skip-judge]`.
- La suite `tests/test_spec_009_dedup_mlflow_evals.py`, offline por defecto, con un escenario
  `eval` para la integración real.
- Una entrada en `AGENTS.md` (desviación y comando).
- Acotar `test_fr001_paquete_fuera_de_src` de spec 008 a sus propios módulos
  (`evals/__init__.py`, `evals/seed_corpus.py`): su RNF-001 prohibía `mlflow` solo «en este
  corte», y spec 009 lo introduce a propósito. La regla de que `src/` no importa `evals` se
  mantiene.

### 1.2 Fuera del alcance

- Cambiar `src/`, el prompt del verificador, los umbrales o el contrato del detector.
- Evaluar el agente de triaje (spec 007 Parte II).
- Cambiar `evals/seed_corpus.py`, `evals/datasets/dedup_golden.json` o
  `data/sample_incidents.json`.
- Añadir dependencias a `pyproject.toml`.
- Umbrales de aceptación de calidad (p. ej. «exactitud ≥ 0.9»): este corte mide, no bloquea.

---

## 2. Arquitectura

```text
uv run --env-file .env python -X utf8 -m evals.run_dedup_eval [--skip-judge]
   │
   ├─ load_dedup_dataset()                      # 8 casos, inputs con 4 llaves exactas
   ├─ mlflow.set_tracking_uri / set_experiment("incidentops-dedup-evals")
   ├─ prepare_eval_environment()                # spec 008: guarda, reinicio, siembra
   ├─ create_repository(eval_dsn) + PgVectorIncidentSemanticStore(eval_dsn, …)
   │
   ├─ run "dedup_heuristic_baseline"
   │     log_params → genai.evaluate(predict_fn, [duplicate_decision_exact (+ juez)])
   │
   ├─ run "dedup_langgraph_agent"
   │     log_params → genai.evaluate(predict_fn, [duplicate_decision_exact,
   │                                              short_circuit_strategy (+ juez)])
   │
   └─ tabla comparativa en stdout; cierre de tienda y repositorio
```

`predict_fn(**inputs)` por caso:

```text
HeuristicDuplicateDetector(repo).detect_open_duplicates(...)            # línea base
LangGraphDuplicateDetector(repo, _RecordingSemanticSearch(store),
                           _RecordingVerifier(GeminiDuplicateVerifier)) # agente
   → DuplicateDetectionResult + lo registrado → outputs (dict)
```

Ambos detectores leen `db-eval` y nunca escriben: el corpus queda igual entre corridas.

---

## 3. Escenarios de usuario y pruebas

Correspondencia estricta (Art. 3.4): un escenario ⇄ una función `test_bdd_*` en
`tests/test_spec_009_dedup_mlflow_evals.py`. Las pruebas offline usan los dobles de
`tests/doubles.py` (`InMemoryIncidentRepository`, `RecordingSemanticSearch`) y un verificador
falso; no abren red, PostgreSQL ni servidor MLflow.

### 3.1 Historia 1 — Scorers deterministas (P1)

- **E1 — Decisión y ids exactos dan `yes`**
  > **Given** salidas con `is_duplicate=True` y `duplicate_of=["INC-1001"]`
  > **And** expectativas iguales
  > **When** se aplica `duplicate_decision_exact`
  > **Then** devuelve `Feedback` con `value="yes"` y un rationale que dice qué coincidió

- **E2 — Decisión errada da `no`**
  > **Given** salidas con `is_duplicate=False` y expectativas con `is_duplicate=True`
  > **When** se aplica `duplicate_decision_exact`
  > **Then** devuelve `no` y el rationale nombra la decisión esperada y la obtenida

- **E3 — Ids faltantes o sobrantes dan `no`**
  > **Given** la decisión correcta pero `duplicate_of` distinto del esperado
  > **When** se aplica `duplicate_decision_exact`
  > **Then** devuelve `no` y el rationale lista los ids que faltan y los que sobran

- **E4 — Caer al respaldo heurístico siempre da `no`**
  > **Given** salidas con `strategy="heuristic_fallback"`
  > **When** se aplica `short_circuit_strategy` con cualquier expectativa
  > **Then** devuelve `no`

- **E5 — La estrategia debe ser la esperada**
  > **Given** expectativas con `expected_agent_strategy="semantic_short_circuit"`
  > **When** las salidas traen `semantic_short_circuit` / `langgraph_semantic_agent`
  > **Then** devuelve `yes` / `no`
  > **And** con cualquier otra expectativa se exige `langgraph_semantic_agent`

### 3.2 Historia 2 — Juez LLM (P2)

- **E6 — El juez solo usa variables reservadas de MLflow**
  > **Given** las instrucciones del juez
  > **When** se extraen sus variables `{{ … }}`
  > **Then** son exactamente `inputs`, `outputs` y `expectations`

- **E7 — El modelo del juez se lee del entorno**
  > **Given** `GEMINI_JUDGE_MODEL` vacía / con un valor
  > **When** se construye el juez
  > **Then** usa `gemini:/gemini-3.5-flash-lite` / `gemini:/<valor>`
  > **And** se llama `dedup_rationale_groundedness`; no hace ninguna llamada de red al
  > construirse

### 3.3 Historia 3 — Dataset y `predict_fn` (P1)

- **E8 — El dataset encaja con la firma de `predict_fn`**
  > **Given** `evals/datasets/dedup_golden.json`
  > **When** se carga con `load_dedup_dataset()`
  > **Then** devuelve 8 elementos `{"inputs", "expectations"}`
  > **And** las llaves de cada `inputs` son exactamente los parámetros de `predict_fn`

- **E9 — Un dataset alterado se rechaza**
  > **Given** un caso con una llave de más o de menos en `inputs`, o sin `is_duplicate`
  > **When** se carga
  > **Then** falla con `eval_dataset_invalid`, nombrando el caso y el campo

- **E10 — Línea base: solo la clave**
  > **Given** el detector heurístico y un corpus con `INC-1001` (clave del pago)
  > **When** `predict_fn` recibe DEDUP-02 y DEDUP-04
  > **Then** DEDUP-02 da `duplicate_of=["INC-1001"]` y DEDUP-04 `[]`
  > **And** `strategy="heuristic_baseline"`

- **E11 — Agente: el LLM confirma un candidato semántico**
  > **Given** una búsqueda que devuelve `INC-1003` y un verificador que lo confirma
  > **When** `predict_fn` recibe DEDUP-03
  > **Then** `is_duplicate=True`, `duplicate_of=["INC-1003"]`,
  > `strategy="langgraph_semantic_agent"`
  > **And** el rationale cita el candidato, su similitud y que el verificador lo confirmó

- **E12 — Agente: sin candidatos se cortocircuita**
  > **Given** una búsqueda sin resultados
  > **When** `predict_fn` recibe DEDUP-07
  > **Then** `strategy="semantic_short_circuit"` y el verificador no se llama

- **E13 — Agente: la vía semántica falla y cae al respaldo**
  > **Given** una búsqueda que lanza una excepción
  > **When** `predict_fn` recibe DEDUP-01
  > **Then** `strategy="heuristic_fallback"`, `semantic_search="unavailable"` y
  > `duplicate_of` contiene solo la señal por clave

- **E14 — `predict_fn` no persiste ni indexa las consultas**
  > **Given** un repositorio y una búsqueda que cuentan sus escrituras
  > **When** se ejecuta `predict_fn` sobre los 8 casos
  > **Then** no hay `add_incident`, `save_incident` ni `index_incident`

### 3.4 Historia 4 — Corridas y resumen (P1)

- **E15 — Dos corridas nombradas con sus parámetros y scorers**
  > **Given** MLflow y el entorno sustituidos por dobles
  > **When** se ejecuta el runner con `--skip-judge`
  > **Then** se abren las corridas `dedup_heuristic_baseline` y `dedup_langgraph_agent`, en
  > ese orden, en el experimento `incidentops-dedup-evals`
  > **And** cada una registra parámetros y llama a `mlflow.genai.evaluate` con el dataset y
  > `predict_fn`; la base solo con `duplicate_decision_exact`, el agente además con
  > `short_circuit_strategy`; ninguna con juez

- **E16 — El resumen compara ambas corridas sin filtrar secretos**
  > **Given** métricas de las dos corridas
  > **When** termina el comando
  > **Then** stdout muestra una fila por métrica y una columna por corrida (`—` si falta)
  > **And** no contiene `EVAL_DATABASE_URL`, `GEMINI_API_KEY`, títulos ni `raw_text`

- **E17 — Un juez que no se puede construir no tumba la evaluación**
  > **Given** que construir el juez lanza una excepción
  > **When** se ejecuta el runner sin `--skip-judge`
  > **Then** stderr avisa con el tipo de excepción, el parámetro `judge_model` vale
  > `disabled` y las dos corridas se completan con los scorers deterministas

- **E18 — Los fallos del entorno terminan con código 1 sin secretos**
  > **Given** que `prepare_eval_environment` lanza `EvalSeedError`
  > **When** se ejecuta el comando
  > **Then** termina con `1`, imprime `error [<código>] <campo>: <mensaje>` en stderr y no
  > abre ninguna corrida

- **E19 — Corrida real (`eval`)**
  > **Given** `db-eval`, el servidor `mlflow` y `GEMINI_API_KEY`
  > **When** se ejecuta el runner con `--skip-judge`
  > **Then** termina con `0` y ambas corridas tienen `duplicate_decision_exact/mean`
  > **And** la corrida del agente tiene `short_circuit_strategy/mean`

### 3.5 Trazabilidad

| Escenario | Prueba | Requisitos | Infra |
|---|---|---|---|
| E1–E3 | `test_bdd_e1_…`, `test_bdd_e2_…`, `test_bdd_e3_…` | FR-002 | Offline |
| E4–E5 | `test_bdd_e4_…`, `test_bdd_e5_…` | FR-003 | Offline |
| E6–E7 | `test_bdd_e6_…`, `test_bdd_e7_…` | FR-004 | Offline |
| E8–E9 | `test_bdd_e8_…`, `test_bdd_e9_…` | FR-005 | Offline |
| E10–E14 | `test_bdd_e10_…` … `test_bdd_e14_…` | FR-006, FR-007 | Offline |
| E15–E18 | `test_bdd_e15_…` … `test_bdd_e18_…` | FR-008, FR-009 | Offline |
| E19 | `test_bdd_e19_corrida_real` | FR-008 | `eval` |

---

## 4. Requisitos

### 4.1 Contrato de los módulos

```python
# evals/scorers/dedup_scorers.py
DEFAULT_JUDGE_MODEL = "gemini-3.5-flash-lite"
JUDGE_MODEL_ENV = "GEMINI_JUDGE_MODEL"
JUDGE_NAME = "dedup_rationale_groundedness"
RESERVED_JUDGE_VARIABLES = frozenset({"inputs", "outputs", "expectations"})

@scorer
def duplicate_decision_exact(outputs: dict, expectations: dict) -> Feedback: ...
@scorer
def short_circuit_strategy(outputs: dict, expectations: dict) -> Feedback: ...
def build_dedup_rationale_judge(judge_model: str | None = None) -> Judge: ...

# evals/run_dedup_eval.py
EXPERIMENT_NAME = "incidentops-dedup-evals"
DEFAULT_TRACKING_URI = "http://localhost:5000"
BASELINE_RUN_NAME = "dedup_heuristic_baseline"
AGENT_RUN_NAME = "dedup_langgraph_agent"
DEFAULT_DATASET_PATH: Path   # evals/datasets/dedup_golden.json, resuelto desde el módulo

def load_dedup_dataset(path: Path = DEFAULT_DATASET_PATH) -> list[dict]: ...
def predict_fn(incident_id: str, title: str, raw_text: str,
               duplicate_group_key: str | None) -> dict: ...
def run_evaluation(*, skip_judge: bool = False) -> dict[str, dict[str, float]]: ...
def main(argv: list[str] | None = None) -> int: ...
```

### 4.2 Requisitos funcionales

- **FR-001**: Los módulos viven en `evals/` (fuera de `src/` y de sus guardas Ruff) y solo
  importan superficies públicas de `src/` y de `evals.seed_corpus`. `src/` no se modifica.
- **FR-002**: `duplicate_decision_exact` devuelve `Feedback(value="yes")` solo si
  `bool(outputs["is_duplicate"]) == bool(expectations["is_duplicate"])` **y**
  `set(outputs["duplicate_of"]) == set(expectations["duplicate_of"])`; si no, `"no"`. El
  `rationale` (español) indica la decisión esperada y obtenida, los ids, y lo que falta o
  sobra.
- **FR-003**: `short_circuit_strategy` solo lee `outputs["strategy"]` y
  `expectations["expected_agent_strategy"]` (sin trazas). `heuristic_fallback` → `"no"`.
  Esperado `semantic_short_circuit` → exige `semantic_short_circuit`; cualquier otro valor →
  exige `langgraph_semantic_agent`.
- **FR-004**: `build_dedup_rationale_judge(judge_model=None)` resuelve el modelo como
  `judge_model` → `GEMINI_JUDGE_MODEL` (recortada, no vacía) → `gemini-3.5-flash-lite`, y llama a
  `make_judge(name="dedup_rationale_groundedness", instructions=…,
  model=f"gemini:/{modelo}", feedback_value_type=Literal["yes", "no"],
  generate_rationale_first=True)`. Las instrucciones (español) usan **solo** las variables
  `{{ inputs }}`, `{{ outputs }}` y `{{ expectations }}` y exigen `yes` solo si el campo
  `rationale` de las salidas (a) es coherente con `is_duplicate` y `duplicate_of`; (b) cita
  síntomas presentes en las entradas o en los candidatos, sin inventar causas ni ids; (c)
  distingue los candidatos descartados (falsos positivos) de los duplicados reales,
  considerando las notas de las expectativas. El módulo comprueba al importarse que las
  variables de las instrucciones son ⊆ `RESERVED_JUDGE_VARIABLES`.
- **FR-005**: `load_dedup_dataset` lee el JSON y exige, por caso: `case_id` y `category`
  textuales; `inputs` con **exactamente** `{incident_id, title, raw_text,
  duplicate_group_key}` (los tres primeros texto no vacío, la clave texto o `null`);
  `expectations` con `is_duplicate` booleano, `duplicate_of` lista de textos y
  `expected_agent_strategy` ∈ {`langgraph_semantic_agent`, `semantic_short_circuit`}.
  Devuelve `[{"inputs": …, "expectations": {…, "case_id", "category"}}]`. Cualquier
  desviación → `EvalSeedError("eval_dataset_invalid", …)` nombrando caso y campo.
- **FR-006**: `predict_fn` tiene la firma exacta de las llaves de `inputs` (MLflow 3 llama
  `predict_fn(**inputs)`), delega en el detector configurado por el runner y devuelve:

  | Campo | Valor |
  |---|---|
  | `is_duplicate` | `bool(duplicate_of)` |
  | `duplicate_of` | unión ordenada de la señal por clave y `possible_duplicates` |
  | `key_duplicate_of` | señal por clave |
  | `possible_duplicates` | ids semánticos confirmados |
  | `semantic_search` | `enabled` / `disabled` / `unavailable` |
  | `strategy` | `heuristic_baseline` · `langgraph_semantic_agent` · `semantic_short_circuit` · `heuristic_fallback` |
  | `candidates` | `incident_id`, `title`, `similarity_score`, `snippet` de los candidatos semánticos (sin self ni señal por clave) |
  | `rationale` | texto determinista en español con la evidencia anterior |

  Cada llamada construye su detector y sus envoltorios (seguro con hilos). Sin detector
  configurado, `predict_fn` lanza `RuntimeError`.
- **FR-007**: `predict_fn` NO guarda ni indexa: no llama a `IncidentService`,
  `add_incident`, `save_incident` ni `index_incident`.
- **FR-008**: `run_evaluation` DEBE, en orden: cargar el dataset; fijar
  `MLFLOW_GENAI_EVAL_MAX_WORKERS=1` si no está definido; `set_tracking_uri`
  (`MLFLOW_TRACKING_URI` o `http://localhost:5000`) y `set_experiment`; llamar a
  `prepare_eval_environment()`; abrir repositorio y tienda sobre `EVAL_DATABASE_URL`;
  construir el juez salvo `skip_judge`; y ejecutar las dos corridas, cada una con
  `mlflow.start_run(run_name=…)`, `mlflow.log_params(…)` (`detector`, `dataset`,
  `num_cases`, `chat_model`, `embedding_model`, `retrieval_min_similarity`, `judge_model`) y
  `mlflow.genai.evaluate(data=…, predict_fn=predict_fn, scorers=…)`. Cierra tienda y
  repositorio en un `finally`. Devuelve `{run_name: {"run_id": …, **metrics}}`.
- **FR-009**: `main(argv)` acepta `--skip-judge`, imprime la tabla comparativa y los
  `run_id`, y devuelve `0`. `EvalSeedError` → `error [<código>] <campo>: <mensaje>` en stderr
  y `1`; cualquier otra excepción → `error [eval_run_failed]: fallo inesperado (<tipo>)` y
  `1`.
- **FR-010**: Si construir el juez falla, stderr recibe
  `aviso: juez desactivado (<tipo>)`, `judge_model="disabled"` y las corridas siguen.

### 4.3 Requisitos no funcionales

- **RNF-001 (sin dependencias nuevas)**: `mlflow` (ya declarado, D-G10) es la única
  biblioteca nueva que se importa. No se añade `litellm`: el proveedor `gemini` de MLflow
  3.18 es nativo.
- **RNF-002 (secretos)**: la consola nunca muestra URLs, claves, títulos ni `raw_text`; solo
  nombres de corrida, métricas y `run_id`.
- **RNF-003 (offline por defecto)**: la suite por defecto no abre red, PostgreSQL ni MLflow
  remoto; E19 se marca `eval` y se salta sin `EVAL_DATABASE_URL`, `GEMINI_API_KEY` o servidor
  MLflow accesible.
- **RNF-004 (aislamiento)**: solo `db-eval` se lee; `db` y `db-test` son inalcanzables
  (guarda de spec 008). Las corridas no escriben en `db-eval` más allá de la preparación.
- **RNF-005 (idioma)**: código, mensajes y rationale en español.

---

## 5. Gobernanza

| Id | Desviación | Norma |
|---|---|---|
| D-G10 (activada) | `mlflow` se importa por primera vez (en `evals/`), sin ADR de stack | Art. 3.2, T5 |
| D-G11 | Las trazas de MLflow guardan títulos y `raw_text` de las consultas y candidatos en el servidor local `mlflow`; el juez envía entradas, salidas y expectativas a Gemini | Egreso de datos (amplía D-G2/D-G4) |
| D-G9 (ampliada) | `run_dedup_eval.py` compone repositorio, tienda pgvector y detectores fuera de `src/main.py` | Art. 2.8, III.5 |

Hasta que el ADR de stack las cubra, F4 (f) no se cumple para esta especificación;
`AGENTS.md` las registra.

---

## 6. Criterios de éxito

- **SC-001**: E1–E18 pasan sin red, sin PostgreSQL y sin servidor MLflow.
- **SC-002**: `git status --porcelain src/` no cambia; `uv run ruff check src/` y `pytest`
  siguen verdes.
- **SC-003**: con `db-eval`, `mlflow` y una clave válida, el comando termina en `0`, deja dos
  corridas en `incidentops-dedup-evals` y la tabla muestra
  `duplicate_decision_exact/mean` para ambas.
- **SC-004**: ni stdout ni stderr contienen la URL, la clave, títulos ni `raw_text`.

---

## 7. Supuestos

- `db-eval` y `mlflow` se levantan con `docker compose --profile eval up -d --wait`.
- `.env` define `EVAL_DATABASE_URL`, `GEMINI_API_KEY` y, opcionalmente, `GEMINI_MODEL`,
  `GEMINI_EMBEDDING_MODEL`, `GEMINI_JUDGE_MODEL` y `MLFLOW_TRACKING_URI`.
- Los resultados del agente dependen de Gemini y no son deterministas entre corridas; los
  scorers sí lo son dadas las salidas.
