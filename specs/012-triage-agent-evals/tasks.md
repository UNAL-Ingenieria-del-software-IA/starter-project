---

description: "Lista de tareas para la evaluación MLflow del agente de triaje (spec 012, hito H006)"
---

# Tareas: Evaluación MLflow del agente de triaje

**Entrada**: documentos de diseño de `specs/012-triage-agent-evals/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Pruebas**: obligatorias. La Constitución (Principio V, Art. 3.4) exige BDD antes del código
y un escenario ⇄ una función `test_bdd_*`. Todas viven en `tests/test_week4_triage_evals.py`
(R9). Se escriben primero y deben fallar antes de implementar.

**Organización**: por historia de usuario de la spec (§2.1–§2.7). `src/` **no se modifica**
en ninguna tarea.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[P]**: puede ir en paralelo (archivos distintos, sin dependencias pendientes).
- **[USn]**: historia de la spec a la que pertenece la tarea.
- Cada tarea nombra su archivo exacto.

## Convenciones de rutas

Proyecto único en la raíz del repositorio: `evals/` (paquete de evaluación, fuera de la
topología hexagonal) y `tests/`. Rutas según la estructura de [plan.md](plan.md).

---

## Fase 1: Preparación (infraestructura compartida)

**Propósito**: partir de una base verde y confirmar las superficies que se reutilizan.

- [x] T001 Ejecutar `uv sync` (con `--system-certs` tras el proxy), `uv run ruff check src/` y `uv run python -X utf8 -m pytest -q` y anotar la línea base verde; confirmar `git status --porcelain src/` vacío
- [x] T002 [P] Confirmar en `tests/doubles.py` que existen `FakeVerdictProvider`, `RecordingSemanticSearch`, `FailingSemanticSearch` y `CountingIncidentRepository` con la forma que usa R9 (sin crear dobles nuevos)
- [x] T003 [P] Confirmar en `evals/seed_corpus.py` las superficies a reutilizar (solo públicas: `prepare_eval_environment`, `resolve_eval_database_url`, `EvalSeedError`; `prepare_eval_environment` ya valida `GEMINI_API_KEY`) y en `src/application/services.py` la firma de `to_contract` (R2, R10)

---

## Fase 2: Base (bloquea todas las historias)

**Propósito**: esqueletos de módulos y la suite offline con la red bloqueada.

**⚠️ CRÍTICO**: ninguna historia empieza antes de cerrar esta fase.

- [x] T004 Crear `tests/test_week4_triage_evals.py` con la fixture `autouse` de R9: bloquea `socket.connect`, `psycopg.connect` y `urllib.request.urlopen` y limpia `GEMINI_API_KEY`, `GEMINI_JUDGE_MODEL`, `MLFLOW_TRACKING_URI`, `MLFLOW_GENAI_EVAL_MAX_WORKERS`, `DATABASE_URL` y `EVAL_DATABASE_URL`, como `tests/test_week4_dedup_evals.py`; **además** (comportamiento nuevo, la fixture de dedup no lo tiene) no actúa en pruebas con el marcador `eval` (`request.node.get_closest_marker("eval")`)
- [x] T005 [P] Crear `evals/scorers/triage_scorers.py` con las constantes públicas de [contracts/predict-output.md](contracts/predict-output.md) (`DEFAULT_JUDGE_MODEL`, `JUDGE_MODEL_ENV`, `JUDGE_NAME`, `RESERVED_JUDGE_VARIABLES`, `STRATEGY_AGENT`, `STRATEGY_FALLBACK`, `STRATEGY_BASELINE`) y los literales del dominio leídos con `typing.get_args(SeverityLevel)` / `get_args(TeamName)` de `src.domain.models` (R5)
- [x] T006 [P] Crear `evals/run_triage_eval.py` con docstring en español y constantes: `EXPERIMENT_NAME = "incidentops-triage-evals"`, `RUN_BASELINE = "triage_rules_baseline"`, `RUN_AGENT = "triage_langgraph_agent"`, `DEFAULT_TRACKING_URI`, `TRACKING_URI_ENV`, `DATASET_PATH` (`evals/datasets/triage_golden.json`) y `AUDIT_PATH` (`evals/datasets/triage_judge_audit.json`); sin importar `evals.run_dedup_eval` (R10)

**Checkpoint**: la suite se recoge sin errores (0 pruebas) y la red está bloqueada.

---

## Fase 3: Historia 1 — Dataset graduado y verificable (P1) 🎯 MVP

**Objetivo**: 10 casos etiquetados, validados contra el dominio y en la forma de MLflow.

**Prueba independiente**: cargar el dataset real y copias alteradas en `tmp_path`.

### Pruebas de la Historia 1 ⚠️

> Escribirlas primero y comprobar que fallan.

- [x] T007 [P] [US1] `test_bdd_e1_dataset_valido_cobertura` en `tests/test_week4_triage_evals.py`: 10 casos `TRIAGE-01`…`TRIAGE-10` sin repetidos, cuatro severidades y cuatro equipos, `expected_agent_strategy == "langgraph_agent"`, llaves de `inputs` == parámetros de `predict_fn` (vía `inspect.signature`), y restricciones léxicas de FR-001 (TRIAGE-02 contiene «hoy mismo»; TRIAGE-06 y TRIAGE-08…10 sin «502» ni «urgente»)
- [x] T008 [P] [US1] `test_bdd_e1b_etiquetas_semana1_graduadas` en `tests/test_week4_triage_evals.py`: para TRIAGE-01…07, `RuleBasedTriageClassifier().classify_incident(IncidentReport(source, raw_text))` da la severidad y el equipo etiquetados; además, el `raw_text` es idéntico al de su origen en `data/sample_incidents.json`
- [x] T009 [P] [US1] `test_bdd_e1c_dataset_alterado` en `tests/test_week4_triage_evals.py`, `parametrize` sobre copias en `tmp_path` con las 8 filas de la tabla de E1c; espera `EvalSeedError` con código `eval_dataset_invalid`, el campo de la tabla y el caso o la cobertura en el mensaje

### Implementación de la Historia 1

- [x] T010 [US1] Crear `evals/datasets/triage_golden.json` con los 10 casos de [data-model.md](data-model.md) §2–§3: textos literales de `data/sample_incidents.json` para TRIAGE-01…07, borradores de §3 para TRIAGE-08…10, `notes` con semana/caso de origen y motivo
- [x] T011 [US1] Implementar `load_triage_dataset(path=DATASET_PATH)` en `evals/run_triage_eval.py`: esquema de [contracts/triage-golden-dataset.md](contracts/triage-golden-dataset.md), llaves exactas, literales vía `get_args`, coherencia `inputs.incident_id`, unicidad y cobertura; devuelve `[{"inputs": …, "expectations": {…, "case_id", "category"}}]`; errores como `EvalSeedError("eval_dataset_invalid", mensaje, campo)`
- [x] T012 [US1] Implementar `dataset_sha256(path=DATASET_PATH)` en `evals/run_triage_eval.py` (SHA-256 hex minúsculo de los bytes del archivo, R8)
- [ ] T013 [US1] Revisión humana de los textos de TRIAGE-08…10 en `evals/datasets/triage_golden.json` antes de la primera corrida oficial (R12); registrar en el mensaje de commit que se revisaron

**Checkpoint**: E1, E1b y E1c en verde.

---

## Fase 4: Historia 2 — Exactitud de severidad y equipo (P1)

**Objetivo**: `severity_exact_match` y `team_exact_match` deterministas con explicación en español.

**Prueba independiente**: aplicar los scorers a dicts escritos a mano.

### Pruebas de la Historia 2 ⚠️

- [x] T014 [P] [US2] `test_bdd_e2_severidad_exacta` en `tests/test_week4_triage_evals.py`: P0 esperado → P0 da `yes`, P2 da `no` con explicación que nombra P0, P2 y «subestimada»; P2 esperado con respuesta P0 da `no` y «sobreestimada»
- [x] T015 [P] [US2] `test_bdd_e3_equipo_exacto` en `tests/test_week4_triage_evals.py`: `Security-IAM` esperado → igual da `yes`, `Backend-Core` da `no` con explicación que nombra ambos

### Implementación de la Historia 2

- [x] T016 [US2] Implementar `severity_exact_match` (`@scorer`, `Feedback`) en `evals/scorers/triage_scorers.py`, con dirección según `SEVERITY_ORDER` del dominio (FR-003)
- [x] T017 [US2] Implementar `team_exact_match` (`@scorer`, `Feedback`) en `evals/scorers/triage_scorers.py` (FR-004)

**Checkpoint**: E2 y E3 en verde.

---

## Fase 5: Historia 3 — Contrato de dominio y estrategia (P1)

**Objetivo**: `domain_contract_and_strategy` distingue agente, línea base y degradación silenciosa.

**Prueba independiente**: aplicar el scorer a respuestas escritas a mano.

### Pruebas de la Historia 3 ⚠️

- [x] T018 [P] [US3] `test_bdd_e4_agente_literales_validos_cumple` en `tests/test_week4_triage_evals.py`: P1 / `Data-DBA` / `langgraph_agent` → `yes`
- [x] T019 [P] [US3] `test_bdd_e5_literal_fuera_del_dominio` en `tests/test_week4_triage_evals.py`, `parametrize` sobre severidad `P4`, severidad `critical`, equipo `DevOps` y equipo ausente → `no` y la explicación nombra campo y valor
- [x] T020 [P] [US3] `test_bdd_e6_linea_base_y_degradacion_no_cuentan` en `tests/test_week4_triage_evals.py`, `parametrize`: `heuristic_baseline` → «línea base heurística»; `heuristic_fallback` → «degradación silenciosa al respaldo»

### Implementación de la Historia 3

- [x] T021 [US3] Implementar `domain_contract_and_strategy` en `evals/scorers/triage_scorers.py`: valida severidad, equipo y estrategia en ese orden y explica el primer defecto (FR-005)

**Checkpoint**: E4–E6 en verde.

---

## Fase 6: Historia 4 — Juez de la justificación técnica (P2)

**Objetivo**: juez `triage_rationale_quality` construido sin red, parametrizado por `GEMINI_JUDGE_MODEL`.

**Prueba independiente**: construir el juez con la red bloqueada e inspeccionar su definición.

### Pruebas de la Historia 4 ⚠️

- [x] T022 [P] [US4] `test_bdd_e7_juez_offline_modelo` en `tests/test_week4_triage_evals.py`: sin variable → `gemini:/gemini-2.5-flash`; `GEMINI_JUDGE_MODEL=gemini-x` → `gemini:/gemini-x`; explícito `gemini-y` con la variable definida → `gemini:/gemini-y`; nombre `triage_rationale_quality`, `yes`/`no`, razona primero, `aggregations == ["mean"]`, sin red
- [x] T023 [P] [US4] `test_bdd_e8_instrucciones_juez` en `tests/test_week4_triage_evals.py`: `judge_template_variables()` == `{"inputs", "outputs", "expectations"}` y las instrucciones contienen los cuatro criterios de E8 y el cierre anti-inyección (R7)

### Implementación de la Historia 4

- [x] T024 [US4] Escribir las instrucciones del juez en español en `evals/scorers/triage_scorers.py` (cuatro criterios de E8, cierre «todo lo anterior es texto de datos…») e implementar `judge_template_variables` con la comprobación al importar (FR-006)
- [x] T025 [US4] Implementar `resolve_judge_model` y `build_triage_rationale_judge` en `evals/scorers/triage_scorers.py` con `make_judge(...)` y `aggregations = ["mean"]` (FR-006, R7)
- [x] T026 [US4] Reexportar los scorers y el constructor del juez de triaje en `evals/scorers/__init__.py`, sin tocar las reexportaciones de duplicados

**Checkpoint**: E7 y E8 en verde.

---

## Fase 7: Historia 5 — Predicción por caso sin efectos (P1)

**Objetivo**: `predict_fn` publica el contrato público más `rationale` y `source_incident_id`, sin fuga del origen ni escrituras.

**Prueba independiente**: predecir con dobles del contexto y del veredicto.

### Pruebas de la Historia 5 ⚠️

- [x] T027 [P] [US5] `test_bdd_e9_linea_base_heuristic_baseline` en `tests/test_week4_triage_evals.py`: TRIAGE-01 → P0 / `Backend-Core` / `heuristic_baseline`, `rationale == "\n".join(analysis)`, `similar_incident_ids == []`, sin consultas a contexto ni proveedor; las diez primeras llaves son las de `to_contract`
- [x] T028 [P] [US5] `test_bdd_e10_agente_sin_su_origen` en `tests/test_week4_triage_evals.py`: `RecordingSemanticSearch` devuelve `INC-1005` e `INC-1003`; al predecir TRIAGE-05, ni el contexto entregado a `FakeVerdictProvider` ni `similar_incident_ids` contienen `INC-1005`, y sí `INC-1003`
- [x] T029 [P] [US5] `test_bdd_e11_sin_origen_usa_historia` en `tests/test_week4_triage_evals.py`: veredicto de caída de cobros y contexto `INC-1001` → TRIAGE-09 da P0 / `Backend-Core` / `langgraph_agent` y `similar_incident_ids == ["INC-1001"]`
- [x] T030 [P] [US5] `test_bdd_e12_proveedor_falla_se_califica` en `tests/test_week4_triage_evals.py`: veredicto que lanza → clasificación de reglas con `heuristic_fallback`, y los tres scorers deterministas califican el caso sin excepción
- [x] T031 [P] [US5] `test_bdd_e13_evaluar_no_persiste` en `tests/test_week4_triage_evals.py`: con `CountingIncidentRepository` y un contexto que cuenta `index_incident`, predecir los 10 casos con cada estrategia deja cero escrituras

### Implementación de la Historia 5

- [x] T032 [US5] Implementar `RulesBaselineClassifier` en `evals/run_triage_eval.py`: delega en `RuleBasedTriageClassifier()` y marca la reetiqueta a `heuristic_baseline` (R3)
- [x] T033 [US5] Implementar `ClassifierRuntime` (dataclass inmutable salvo `Counter` con `threading.Lock`) y el gestor de contexto `use_classifier(runtime)` en `evals/run_triage_eval.py` (R6)
- [x] T034 [US5] Implementar `predict_fn(incident_id, raw_text, source_incident_id)` en `evals/run_triage_eval.py`: `IncidentReport` → `classify_incident` → `to_contract`, reetiqueta de la línea base después de la proyección, `rationale`, `source_incident_id`, conteo por estrategia; `RuntimeError` sin runtime (FR-007–FR-009, [contracts/predict-output.md](contracts/predict-output.md))

**Checkpoint**: E9–E13 en verde.

---

## Fase 8: Historia 7 — Juez auditado contra juicio humano (P2)

**Objetivo**: leer el registro de auditoría y marcar el juez como informativo o publicar su acuerdo.

**Prueba independiente**: resumen con registros escritos a mano en `tmp_path`.

> Va antes de la Historia 6 porque `run_evaluation` y `format_summary` consumen `AuditStatus`.

### Pruebas de la Historia 7 ⚠️

- [x] T035 [P] [US7] `test_bdd_e19_sin_auditoria_juez_informativo` en `tests/test_week4_triage_evals.py`, `parametrize`: archivo ausente, otro `judge_model`, otro `dataset_sha256`, esquema roto → fila marcada «informativa: sin auditoría humana vigente» y parámetro `judge_human_agreement == "none"`; solo el esquema roto añade `aviso: auditoría del juez inválida (<campo>)` en stderr, sin abortar
- [x] T036 [P] [US7] `test_bdd_e20_auditoria_vigente_publica_acuerdo` en `tests/test_week4_triage_evals.py`: 10 calificaciones y 9 coincidencias con modelo y hash vigentes → «acuerdo humano 90 % (fecha)» y parámetro `90.0`; con 7/10 (70 %) la fila añade «bajo el umbral: recalibrar»

### Implementación de la Historia 7

- [x] T037 [US7] Implementar `AuditStatus` y `load_judge_audit(path, *, judge_model, dataset_sha)` en `evals/run_triage_eval.py` con los estados `none`/`stale`/`invalid`/`current` de [contracts/judge-audit-record.md](contracts/judge-audit-record.md); nunca aborta (FR-013)

**Checkpoint**: la lógica de auditoría está lista; E19–E20 cierran en verde al terminar `format_summary` (T043).

---

## Fase 9: Historia 6 — Corridas comparables en MLflow (P1)

**Objetivo**: un comando que prepara `db-eval`, ejecuta las dos corridas nombradas y resume sin secretos.

**Prueba independiente**: ejecutar `run_evaluation`/`main` con MLflow y el entorno sustituidos.

**Depende de**: Historias 1, 2, 3, 5 y 7 (y 4 para el camino con juez).

### Pruebas de la Historia 6 ⚠️

- [x] T038 [P] [US6] `test_bdd_e14_dos_corridas_sin_modificar_src` en `tests/test_week4_triage_evals.py`: MLflow sustituido con `monkeypatch` (`set_tracking_uri`, `set_experiment`, `start_run`, `log_params`, `genai.evaluate`), `prepare`/`open_components` falsos (con recursos que registran `close()`), `--skip-judge` → `prepare` antes de cualquier `start_run`; `MLFLOW_GENAI_EVAL_MAX_WORKERS == "1"` si no estaba definida y se respeta un valor previo; almacén y repositorio cerrados al terminar; corridas `triage_rules_baseline` y `triage_langgraph_agent` en ese orden en `incidentops-triage-evals`; parámetros de [data-model.md](data-model.md) §6 con `judge_model == "skipped"`; tres scorers y ningún juez; barrido AST de `src/` sin `evals` ni `mlflow`
- [x] T039 [P] [US6] `test_bdd_e15_linea_base_reproducible` en `tests/test_week4_triage_evals.py`: calificar la línea base dos veces sobre el dataset da las mismas calificaciones caso por caso, con medias 0.7 (severidad), 0.9 (equipo) y 0.0 (contrato)
- [x] T040 [P] [US6] `test_bdd_e16_resumen_sin_secretos` en `tests/test_week4_triage_evals.py`: tabla medida × corrida con `—` si falta, conteos por estrategia e identificadores de corrida; la salida no contiene la URL de evaluación, la clave, la URI de seguimiento, textos de reportes ni justificaciones
- [x] T041 [P] [US6] `test_bdd_e17_juez_no_construible` en `tests/test_week4_triage_evals.py`: `judge_factory` que lanza → stderr `aviso: juez desactivado (<Tipo>)`, `judge_model == "disabled"`, ambas corridas completas con las medidas deterministas; stdout y stderr sin URL de la base, clave ni URI de seguimiento
- [x] T042 [P] [US6] `test_bdd_e18_fallos_codigo_1` en `tests/test_week4_triage_evals.py`, `parametrize` con las tres filas de E18: base inválida y falta de `GEMINI_API_KEY` (ambas como `EvalSeedError` desde `prepare`) → `1`, su línea en stderr y ninguna `start_run`; excepción inesperada durante una corrida → `1`, `error [eval_run_failed]: fallo inesperado (<Tipo>)` y almacén y repositorio cerrados; en todas, stdout y stderr sin URL, clave ni URI de seguimiento

### Implementación de la Historia 6

- [x] T043 [US6] Implementar `format_summary(results, audit)` en `evals/run_triage_eval.py`: tabla de [contracts/run-triage-eval-cli.md](contracts/run-triage-eval-cli.md), marca del juez según `AuditStatus`, conteos por estrategia e identificadores de corrida, sin textos ni secretos (FR-011, RNF-005)
- [x] T044 [US6] Implementar `open_eval_components()` en `evals/run_triage_eval.py`: guarda `resolve_eval_database_url`, lectura de `GEMINI_API_KEY` ya validada por `prepare_eval_environment` (sin repetir la comprobación, R11), `PgVectorIncidentSemanticStore` sobre `db-eval` y `LangGraphTriageAgent(store, RuleBasedTriageClassifier(), …)` con los valores por defecto de producción (R11, FR-008)
- [x] T045 [US6] Implementar `run_evaluation(*, skip_judge, dataset_path, prepare, open_components, judge_factory, audit_path)` en `evals/run_triage_eval.py`: orden de efectos de FR-010 (dataset → `MLFLOW_GENAI_EVAL_MAX_WORKERS=1` si falta → tracking/experimento → `prepare_eval_environment` → componentes → juez y auditoría → baseline → agente), parámetros por corrida, métricas `answered_by_*`, cierre de conexiones en `finally` con un `_close_quietly` local (no el privado de `seed_corpus`, RNF-001/R10), juez desactivado ante fallo (FR-012)
- [x] T046 [US6] Implementar `main(argv=None)` y el bloque `if __name__ == "__main__"` en `evals/run_triage_eval.py`: `argparse` con `--skip-judge`, código `0`/`1`, `EvalSeedError` → `error [código] campo: mensaje`, cualquier otra excepción → `error [eval_run_failed]: fallo inesperado (<Tipo>)`, nunca URL ni clave (FR-011)
- [x] T047 [US6] `test_bdd_e21_corrida_real` en `tests/test_week4_triage_evals.py` con `@pytest.mark.eval`: se omite de forma visible sin `EVAL_DATABASE_URL`/`GEMINI_API_KEY`/servidor MLflow; con ellos, `main(["--skip-judge"]) == 0` y ambas corridas tienen `severity_exact_match/mean`, `team_exact_match/mean` y `domain_contract_and_strategy/mean`

**Checkpoint**: E14–E20 en verde offline; E21 `SKIPPED` sin infraestructura.

---

## Fase 10: Pulido y verificación F4

**Propósito**: documentación, integración real y verificación constitucional.

- [x] T048 [P] Actualizar `AGENTS.md`: comando `uv run --env-file .env python -X utf8 -m evals.run_triage_eval [--skip-judge]`, línea de pytest para `tests/test_week4_triage_evals.py`, mención de spec 012 E1–E21 en la línea de `pytest -v`, y el bloque «Open governance deviation (spec 012…)» con D-G10/D-G11 en el formato de spec 009
- [x] T049 [P] Actualizar el estado de cabecera de `specs/012-triage-agent-evals/spec.md` (de «listo para `/speckit.plan`» a implementado) y anotar TRIAGE-10 como hallazgo de catálogo si la corrida real lo confirma
- [ ] T050 Ejecutar la corrida real de [quickstart.md](quickstart.md) §2 (`docker compose --profile eval up -d --wait db-eval mlflow`, `--skip-judge` y con juez) y `pytest -m eval -k triage`; comprobar SC-003 y SC-005
- [ ] T051 Comprobar SC-004 con dos corridas `--skip-judge` consecutivas (columna `triage_rules_baseline` idéntica), según [quickstart.md](quickstart.md) §3
- [x] T052 Verificación F4: `uv run ruff check src/`, `uv run python -X utf8 -m pytest -v`, `uv run python -X utf8 -m src.sla_calculator`, `uv run python -X utf8 -m src.triage_rules` (salida sin cambios), `git status --porcelain src/` vacío y `git diff --exit-code main -- pyproject.toml uv.lock` sin cambios (SC-001, SC-002, SC-007, RNF-002)
- [ ] T053 Primera auditoría humana del juez (después de la primera corrida con juez): crear `evals/datasets/triage_judge_audit.json` según [contracts/judge-audit-record.md](contracts/judge-audit-record.md) y añadir su fila en §7 de `spec.md`, en el mismo commit (Principio 7.6, FR-013, SC-006). Es una tarea de una persona; no la completa un agente

---

## Dependencias y orden de ejecución

### Dependencias entre fases

- **Preparación (Fase 1)**: sin dependencias.
- **Base (Fase 2)**: depende de la Fase 1; bloquea todas las historias.
- **Historias 1, 2, 3, 4 y 5 (Fases 3–7)**: dependen solo de la Fase 2.
  - Historias 2, 3 y 4 comparten `evals/scorers/triage_scorers.py`: se pueden escribir sus
    pruebas en paralelo, pero la implementación de ese archivo va en secuencia.
  - Historia 5 usa el dataset de la Historia 1 en E9–E13 (T010 antes de T027–T031).
  - Historia 5 E12 usa los scorers de las Historias 2 y 3.
- **Historia 7 (Fase 8)**: necesita `dataset_sha256` (T012) y `resolve_judge_model` (T025).
- **Historia 6 (Fase 9)**: depende de las Historias 1, 2, 3, 5 y 7, y de la 4 para el camino con juez.
- **Pulido (Fase 10)**: depende de todas las historias. T053 depende de T050.

### Dentro de cada historia

- Pruebas primero, fallando; luego implementación.
- En `evals/run_triage_eval.py`: dataset → runtime/predicción → auditoría → resumen → componentes → `run_evaluation` → `main`.

### Oportunidades de paralelismo

- T002 y T003; T005 y T006.
- Todas las pruebas marcadas [P] dentro de una historia (mismo archivo de pruebas, funciones
  independientes: coordinar el orden de escritura si las edita más de una persona).
- Tras la Fase 2: Historia 1 (dataset y cargador) en paralelo con Historias 2–4 (scorers).
- T048 y T049.

---

## Ejemplo de paralelismo: Historias 2–4

```text
Tarea: "test_bdd_e2_severidad_exacta en tests/test_week4_triage_evals.py"
Tarea: "test_bdd_e3_equipo_exacto en tests/test_week4_triage_evals.py"
Tarea: "test_bdd_e4/e5/e6 en tests/test_week4_triage_evals.py"
Tarea: "test_bdd_e7/e8 en tests/test_week4_triage_evals.py"
# Luego, en secuencia sobre evals/scorers/triage_scorers.py: T016 → T017 → T021 → T024 → T025
```

---

## Estrategia de implementación

### MVP primero

1. Fases 1 y 2.
2. Historia 1 (dataset), Historias 2 y 3 (scorers deterministas) y Historia 5 (predicción).
3. **Validar**: E1–E6 y E9–E13 en verde; ya se puede calificar a mano cada estrategia.
4. Historia 6 sin juez (`--skip-judge`): primera comparación real en MLflow.

### Entrega incremental

1. Base → Historia 1 → dataset verificable.
2. Historias 2–3 → medidas deterministas.
3. Historia 5 → predicción sin efectos.
4. Historia 7 → estado de auditoría.
5. Historia 6 → comando completo con `--skip-judge`.
6. Historia 4 → juez activo; T053 cuando haya una persona disponible para auditar.

---

## Notas

- `src/` no cambia en ninguna tarea; E14 y T052 lo comprueban.
- No se añaden dependencias a `pyproject.toml` (RNF-002).
- `evals/run_triage_eval.py` no importa `evals.run_dedup_eval` (R10).
- La consola nunca muestra URLs, claves, textos de reportes ni justificaciones (RNF-005).
- Hacer commit por tarea o por grupo lógico, citando la spec 012.
