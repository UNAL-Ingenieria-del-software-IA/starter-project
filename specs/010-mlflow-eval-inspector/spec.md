# Especificación de funcionalidad: Inspector de evaluaciones MLflow

**Rama de la funcionalidad**: `feat/spec-008-009-evals` (decisión del usuario del
2026-12-08: spec 010 viaja en la misma rama que specs 008 y 009, aún sin fusionar)

**Creado**: 2026-12-08

**Estado**: Borrador para revisión. Se escribe **antes** de implementar (Constitución, F1).
No modifica ningún archivo de `src/`: añade un módulo en `evals/` y su suite de pruebas.

**Entrada**: petición del usuario del 2026-12-08 para crear `evals/inspect_eval.py`, que lee
con `mlflow.get_experiment_by_name()`, `mlflow.search_runs()` y
`mlflow.search_traces(locations=[experiment.experiment_id], run_id=..., return_type="list")`
las corridas que deja spec 009 y reconstruye la comparación de métricas y el detalle caso por
caso, con exportación opcional a Markdown y una función de render pura
(`render_experiment_markdown`) probada offline.

**Respaldo**: `docs/constitution.md` (prevalece), `AGENTS.md`, spec 008 (formato de error de `EvalSeedError`) y
spec 009 (experimento `incidentops-dedup-evals`, corridas, scorers y juez).

**Autoridad**: subordinada a la Constitución.

---

## Resumen

`python -m evals.run_dedup_eval` imprime al terminar solo una tabla de métricas. Para saber
*por qué* un caso falló hay que abrir la UI de MLflow. Este corte añade un comando de **solo
lectura**:

```text
uv run --env-file .env python -X utf8 -m evals.inspect_eval \
    [--experiment incidentops-dedup-evals] [--run-name NOMBRE] \
    [--tracking-uri URI] [--output reporte.md]
```

que toma la corrida más reciente de cada `run_name`, imprime la tabla comparativa de
métricas `*/mean` y luego, por corrida, el detalle de cada caso ordenado por `incident_id`:
salida estructurada, rationale generado por el sistema, expectativas y cada `Feedback`
(`name`, `value` y `rationale` del scorer o del juez).

Es **infraestructura de evaluación**, no una capacidad del producto: no añade rutas,
subcomandos, herramientas MCP ni campos de contrato.

---

## Clarifications

### Session 2026-12-08

- Q: El detalle contiene títulos, fragmentos de `raw_text` y candidatos; spec 009 RNF-002
  prohíbe mostrarlos en consola. ¿Se redactan? → A: No. Decisión del usuario: consola y
  Markdown muestran el detalle completo. Es una desviación nueva (**D-G12**). La URL de
  tracking y las claves siguen sin mostrarse nunca.
- Q: ¿Dónde se implementa? → A: En la rama actual `feat/spec-008-009-evals`.
- Q: ¿`search_runs` devuelve un `DataFrame`? → A: Se pide `output_format="list"`: objetos
  `Run`, sin manipular pandas (ADR-001/002 lo excluyen del código del proyecto).
- Q: ¿Qué es «la corrida más reciente»? → A: La de mayor `info.start_time` entre las que
  comparten `tags.mlflow.runName`. Las corridas se presentan en orden alfabético de
  `run_name` para que el reporte sea estable.
- Q: ¿Qué métricas entran en la tabla? → A: Solo las que terminan en `/mean` (las
  agregaciones de `mlflow.genai.evaluate`); el resto se ignora.
- Q: ¿Qué pasa si `--run-name` trae comillas simples? → A: Se rechaza
  (`eval_run_name_invalid`): el valor va dentro del `filter_string` de MLflow y no se
  interpola texto que pueda alterar el filtro.
- Q: ¿Qué trazas trae `search_traces(run_id=…)`? → A: Visto en el servidor real: además de
  una traza por caso, el autolog de Gemini deja trazas sueltas de embeddings (sin
  evaluaciones), y en la corrida `dedup_langgraph_agent` hecha antes del commit `7e81908`
  las evaluaciones quedaron colgadas de la traza `Models.generate_content` del juez, sin span
  `predict_fn`. El inspector ignora las primeras (las cuenta) y marca las segundas como «sin
  `predict_fn`» en lugar de mostrar la respuesta de Gemini como salida del detector.
- Q: ¿Se importa `evals.run_dedup_eval` para reutilizar sus constantes? → A: No: arrastraría
  psycopg y LangGraph a un comando que solo lee MLflow. `inspect_eval.py` redefine
  `EXPERIMENT_NAME`, `DEFAULT_TRACKING_URI` y `TRACKING_URI_ENV`, y una prueba exige que
  coincidan.

---

## 1. Alcance

### 1.1 Dentro del alcance

- `evals/inspect_eval.py` y su comando `python -m evals.inspect_eval`.
- La suite `tests/test_spec_010_mlflow_eval_inspector.py`, offline por defecto, con un
  escenario `eval` contra el servidor MLflow real.
- `AGENTS.md` (comando y desviación) y `.gitignore` (`evals/reports/`, ruta sugerida para
  reportes exportados, que contienen texto de incidentes).

### 1.2 Fuera del alcance

- Cambiar `src/`, `evals/run_dedup_eval.py`, los scorers, el dataset o el corpus.
- Escribir en MLflow (etiquetas, métricas, evaluaciones nuevas): el comando solo lee.
- Comparar más de una corrida con el mismo `run_name` (historial).
- Añadir dependencias a `pyproject.toml`.

---

## 2. Arquitectura

```text
main(argv)
   ├─ mlflow.set_tracking_uri(--tracking-uri | MLFLOW_TRACKING_URI | http://localhost:5000)
   ├─ load_experiment_report(experiment, run_name)            # I/O MLflow, solo lectura
   │     ├─ mlflow.get_experiment_by_name(experiment)
   │     ├─ mlflow.search_runs([id], filter_string, order_by=[start_time DESC], "list")
   │     ├─ select_latest_runs(runs)                          # pura
   │     └─ por corrida: mlflow.search_traces(locations=[id], run_id=…, return_type="list")
   │            └─ case_from_trace(trace)                     # pura
   ├─ render_experiment_markdown(experiment_name, runs)       # pura
   └─ stdout (y --output, UTF-8)
```

Capas del módulo:

| Capa | Funciones | Red |
|---|---|---|
| Normalización | `select_latest_runs`, `latest_metrics`, `case_from_trace` | No |
| Render | `render_experiment_markdown` | No |
| Lectura | `load_experiment_report` | Servidor MLflow |
| Comando | `main` | Servidor MLflow |

---

## 3. Escenarios de usuario y pruebas

Correspondencia estricta (Art. 3.4): un escenario ⇄ una función `test_bdd_*` en
`tests/test_spec_010_mlflow_eval_inspector.py`. Las pruebas offline construyen `Run` y `Trace`
falsos (con `Feedback`/`Expectation` reales de `mlflow.entities`) y sustituyen las funciones
de `mlflow` con `monkeypatch`; no abren red ni servidor MLflow.

### 3.1 Historia 1 — Reporte Markdown puro (P1)

**E1 — Tabla comparativa**
- Given dos `RunReport` con métricas `*/mean` distintas (una falta en la línea base)
- When `render_experiment_markdown("incidentops-dedup-evals", runs)`
- Then hay una tabla `| métrica | <run_a> | <run_b> |` con una fila por métrica `*/mean`
  (orden alfabético, tres decimales, `—` si falta) y filas `run_id` e `inicio (UTC)`.

**E2 — Detalle por caso**
- Given una corrida con casos `INC-3102` y `INC-1006` (en ese orden)
- When se renderiza
- Then los casos aparecen como `### INC-1006 (<case_id>)` y luego `INC-3102`, cada uno con
  «Salida estructurada» (JSON sin `rationale`), «Rationale del sistema», «Expectativas»
  (JSON) y una tabla «Feedback» `| name | value | rationale |`.

**E3 — Celdas seguras y errores de scorer**
- Given un `Feedback` cuyo rationale contiene `|` y saltos de línea, y otro con error
- When se renderiza
- Then el `|` sale escapado (`\|`), los saltos como `<br>` y el feedback con error muestra
  `error: <código>` sin el mensaje.

**E4 — Determinismo y caso vacío**
- Given las mismas entradas dos veces, y luego una lista vacía de corridas
- When se renderiza
- Then la salida es idéntica byte a byte, y sin corridas dice
  `_No hay corridas que mostrar._`

### 3.2 Historia 2 — Lectura de MLflow (P1)

**E5 — Normalización de una traza**
- Given una traza con `request`/`response` JSON, expectativas `is_duplicate`, `duplicate_of`,
  `case_id` y feedbacks `short_circuit_strategy` y `duplicate_decision_exact`
- When `case_from_trace(trace)`
- Then `incident_id`/`case_id` salen de entradas/expectativas, los feedbacks quedan ordenados
  por nombre y un `response` que no es JSON se conserva como texto en `outputs["raw"]`.
- And si la traza tiene spans, entradas y salidas salen del span `predict_fn` aunque no sea
  la raíz; si ningún span se llama así, `prediction_found=False`, entradas y salidas quedan
  vacías (no se muestra la respuesta de Gemini como salida) y el reporte lo dice.

**E6 — Corrida más reciente por nombre**
- Given tres corridas: dos `dedup_langgraph_agent` (vieja y nueva) y una
  `dedup_heuristic_baseline`, con métricas `/mean` y otras
- When `load_experiment_report("incidentops-dedup-evals")`
- Then quedan dos corridas en orden alfabético, la del agente es la nueva, solo hay métricas
  `/mean` y `search_traces` se llamó con `locations=[experiment_id]`, el `run_id` de cada
  corrida y `return_type="list"`; una traza sin expectativas ni feedback (autolog de un
  embedding) no es un caso y se cuenta en «trazas sin evaluación ignoradas».

**E7 — Filtro `--run-name`**
- Given `run_name="dedup_langgraph_agent"`
- When se carga el reporte
- Then `search_runs` recibe `filter_string="tags.mlflow.runName = 'dedup_langgraph_agent'"`;
  si no hay corridas → `InspectEvalError("eval_runs_not_found", …, "run_name")`; un nombre con
  `'` → `eval_run_name_invalid` sin llamar a MLflow.

### 3.3 Historia 3 — Comando (P1)

**E8 — Experimento inexistente**
- Given `get_experiment_by_name` devuelve `None`
- When `main(["--experiment", "no-existe"])`
- Then exit `1` y stderr `error [eval_experiment_not_found] experiment: …`.

**E9 — Salida en consola y archivo**
- Given un experimento con una corrida y `--output <tmp>/sub/reporte.md`
- When `main(...)`
- Then exit `0`, stdout es el Markdown, el archivo existe (UTF-8, carpeta creada) con el
  mismo contenido y stderr anuncia la ruta.

**E10 — La URI de tracking no se imprime**
- Given `--tracking-uri http://usuario:s3cr3t@mlflow.local:5000` (y luego solo
  `MLFLOW_TRACKING_URI`)
- When `main(...)`
- Then `mlflow.set_tracking_uri` recibe esa URI, y ni stdout ni stderr contienen la URI ni
  la contraseña.

**E11 — Fallo inesperado**
- Given `search_runs` lanza `RuntimeError("detalle con secreto")`
- When `main([])`
- Then exit `1` y stderr `error [eval_inspect_failed]: fallo inesperado (RuntimeError)`,
  sin el mensaje.

**E12 — Constantes alineadas con spec 009**
- Given `evals.inspect_eval` y `evals.run_dedup_eval`
- When se comparan `EXPERIMENT_NAME`, `DEFAULT_TRACKING_URI` y `TRACKING_URI_ENV`
- Then coinciden, y `--experiment` usa `incidentops-dedup-evals` por defecto.

**E13 — Inspección real** (`eval`)
- Given un servidor MLflow accesible con corridas de spec 009
- When `main([])`
- Then exit `0` y stdout contiene `duplicate_decision_exact/mean`. Se salta sin servidor o
  sin el experimento.

### 3.4 Trazabilidad

| Escenarios | Pruebas | Requisito | Infra |
|---|---|---|---|
| E1–E4 | `test_bdd_e1_…` … `test_bdd_e4_…` | FR-004, FR-005 | Offline |
| E5 | `test_bdd_e5_…` | FR-003 | Offline |
| E6–E7 | `test_bdd_e6_…`, `test_bdd_e7_…` | FR-002 | Offline |
| E8–E12 | `test_bdd_e8_…` … `test_bdd_e12_…` | FR-001, FR-006, FR-007 | Offline |
| E13 | `test_bdd_e13_inspeccion_real` | FR-002 | `eval` |

---

## 4. Requisitos

### 4.1 Contrato del módulo

```python
# evals/inspect_eval.py
EXPERIMENT_NAME = "incidentops-dedup-evals"
DEFAULT_TRACKING_URI = "http://localhost:5000"
TRACKING_URI_ENV = "MLFLOW_TRACKING_URI"

class InspectEvalError(RuntimeError): code, message, field   # str → "[code] field: message"
def resolve_tracking_uri(explicit=None) -> str

@dataclass(frozen=True) class FeedbackReport: name, value, rationale, error
@dataclass(frozen=True) class CaseReport: incident_id, case_id, inputs, outputs, expectations, feedbacks, prediction_found
@dataclass(frozen=True) class RunReport: run_name, run_id, start_time_ms, metrics, cases, ignored_traces
@dataclass(frozen=True) class ExperimentReport: experiment_name, experiment_id, runs

def select_latest_runs(runs) -> list            # una por run_name, orden alfabético
def latest_metrics(metrics) -> dict[str, float] # solo */mean
def is_evaluation_trace(trace) -> bool
def case_from_trace(trace) -> CaseReport
def load_experiment_report(experiment_name, run_name=None) -> ExperimentReport
def render_experiment_markdown(experiment_name, runs) -> str
def main(argv=None) -> int
```

### 4.2 Requisitos funcionales

- **FR-001**: `main(argv)` acepta `--experiment` (por defecto `EXPERIMENT_NAME`),
  `--run-name` (opcional), `--tracking-uri` (por defecto `MLFLOW_TRACKING_URI` y, si está
  vacía, `DEFAULT_TRACKING_URI`) y `--output` (ruta opcional). Fija la URI con
  `mlflow.set_tracking_uri` antes de leer.
- **FR-002**: `load_experiment_report` llama a `mlflow.get_experiment_by_name`
  (`None` → `eval_experiment_not_found`); a `mlflow.search_runs(experiment_ids=[id],
  filter_string=…, order_by=["attributes.start_time DESC"], output_format="list")`, con
  `filter_string` vacío o `tags.mlflow.runName = '<nombre>'`; elige la corrida más reciente
  de cada `run_name` distinto (sin corridas → `eval_runs_not_found`); y, por corrida,
  `mlflow.search_traces(locations=[experiment.experiment_id], run_id=run_id,
  return_type="list")`. Un `--run-name` vacío o con `'` → `eval_run_name_invalid`.
- **FR-003**: Solo las trazas con expectativas o feedback son casos (`is_evaluation_trace`);
  las demás se cuentan en `RunReport.ignored_traces`. `case_from_trace` toma entradas y
  salidas del span `predict_fn` (en cualquier nivel); sin spans, de `trace.data.request` y
  `trace.data.response`; con spans pero sin `predict_fn`, vacías y `prediction_found=False`.
  El texto que no es JSON queda como `{"raw": texto}`; las expectativas como `{name: value}` de
  `search_assessments(type="expectation")` y los feedbacks de
  `search_assessments(type="feedback")` ordenados por nombre. `incident_id` sale de las
  entradas (si falta, de `case_id`, y si no, del `trace_id`).
- **FR-004**: `render_experiment_markdown` es pura (no lee reloj, entorno, red ni disco) y
  produce: título, tabla comparativa `*/mean` (tres decimales, `—` si falta) con filas
  `run_id` e `inicio (UTC)`, y por corrida `## <run_name>` y casos `### <incident_id>
  (<case_id>)` ordenados por `incident_id`, con salida estructurada (JSON sin `rationale`),
  rationale del sistema, expectativas (JSON) y tabla de feedbacks.
- **FR-005**: En las celdas de la tabla de feedbacks `|` se escapa como `\|` y los saltos de
  línea se vuelven `<br>`. Un feedback con error muestra `error: <código>`; nunca el mensaje
  del error.
- **FR-006**: stdout recibe el Markdown completo; con `--output` el mismo texto se escribe en
  UTF-8 (creando la carpeta padre) y stderr dice `reporte escrito en <ruta>`. Exit `0`.
- **FR-007**: `InspectEvalError` (propio del módulo, mismo formato que `EvalSeedError`, que
  no se importa porque `evals.seed_corpus` arrastra psycopg y `src/`) → `error [<código>] <campo>: <mensaje>` en stderr y exit `1`;
  cualquier otra excepción → `error [eval_inspect_failed]: fallo inesperado (<tipo>)` y
  exit `1`.

### 4.3 Requisitos no funcionales

- **RNF-001 (sin dependencias nuevas)**: solo `mlflow` (ya declarado) y la biblioteca
  estándar; no importa `src/` ni `evals.run_dedup_eval`.
- **RNF-002 (secretos)**: la consola y el reporte nunca muestran la URI de tracking, claves
  ni mensajes de excepción. Sí muestran títulos, `raw_text` y candidatos (D-G12).
- **RNF-003 (solo lectura)**: no llama a ninguna API de MLflow que escriba.
- **RNF-004 (offline por defecto)**: E1–E12 no abren red; E13 se marca `eval`.
- **RNF-005 (idioma)**: código, mensajes y reporte en español.

---

## 5. Gobernanza

| Id | Desviación | Norma |
|---|---|---|
| D-G10 (ampliada) | `inspect_eval.py` importa `mlflow` sin ADR de stack | Art. 3.2, T5 |
| D-G12 | La consola y el reporte Markdown muestran títulos, `raw_text`, fragmentos de candidatos y rationales del juez leídos del servidor MLflow (decisión del usuario del 2026-12-08); contradice el criterio de spec 009 RNF-002 para este comando | Egreso de datos (amplía D-G11) |

Hasta que el ADR de stack las cubra, F4 (f) no se cumple para esta especificación;
`AGENTS.md` las registra.

---

## 6. Criterios de éxito

- **SC-001**: E1–E12 pasan sin red ni servidor MLflow.
- **SC-002**: `git status --porcelain src/` no cambia; `uv run ruff check src/` y `pytest`
  siguen verdes.
- **SC-003**: con corridas de spec 009 en el servidor, el comando termina en `0`, muestra
  `duplicate_decision_exact/mean` para ambas corridas y ocho casos por corrida ordenados por
  `incident_id`.
- **SC-004**: ni stdout ni stderr contienen la URI de tracking ni claves.

---

## 7. Supuestos

- El servidor `mlflow` se levanta con `docker compose --profile eval up -d --wait` y ya tiene
  corridas de `python -m evals.run_dedup_eval`.
- Las trazas de `mlflow.genai.evaluate` guardan las entradas de `predict_fn` en el span raíz
  y las expectativas y feedbacks como evaluaciones de la traza (MLflow 3.18).
