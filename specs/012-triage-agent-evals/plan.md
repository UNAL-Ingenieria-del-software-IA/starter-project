# Plan de implementación: Evaluación MLflow del agente de triaje (Hito H006)

**Rama**: `012-triage-agent-evals` | **Fecha**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/012-triage-agent-evals/spec.md`, aclarada el 2026-12-09.

## Resumen

El hito H006 del roadmap («evaluación sistemática de agentes») se concreta para el triaje.
Se compara `RuleBasedTriageClassifier` con `LangGraphTriageAgent` sobre un dataset de 10
casos etiquetados, con dos corridas MLflow (`triage_rules_baseline` y
`triage_langgraph_agent`) en el experimento `incidentops-triage-evals` del servidor local
del perfil `eval`.

Se miden cuatro cosas:

- `severity_exact_match` y `team_exact_match`: exactitud;
- `domain_contract_and_strategy`: literales del dominio y que haya respondido el agente;
- `triage_rationale_quality`: el juez, sobre las notas de `analysis`.

Enfoque técnico, según [research.md](research.md):

- la predicción usa el clasificador directamente y la proyección pública `to_contract`
  (R2);
- la exclusión del incidente de origen reutiliza la del propio agente (R1);
- la línea base se reetiqueta a `heuristic_baseline` en la proyección, sin tocar el dominio
  (R3);
- el juez sigue el patrón de spec 009 con otro modelo por defecto (R7);
- la auditoría humana es un JSON versionado ligado al hash del dataset (R8);
- la suite es 100 % offline en `tests/test_week4_triage_evals.py`, con las fixtures de la
  Semana 4 (R9).

**`src/` no cambia.**

## Contexto técnico

**Lenguaje/versión**: Python 3.10 (CPython 3.10.0 en el venv), gestionado con `uv`; `-X utf8`
en Windows.

**Dependencias principales**: todas ya declaradas, sin altas nuevas (RNF-002):

- `mlflow>=3.14` (cliente) e imagen `v3.18.0`: `mlflow.genai.evaluate`, `@scorer`,
  `make_judge` y proveedor nativo `gemini:/`;
- `langgraph` y `langchain-google-genai`, vía el agente;
- `psycopg[binary]` y `pgvector`, vía el almacén y la siembra.

**Almacenamiento**: `db-eval` (PostgreSQL 16 + pgvector, perfil `eval`, `127.0.0.1:5434`,
base `incidentops_eval`), solo lectura durante las corridas. MLflow guarda en su volumen
SQLite. El dataset y la auditoría son archivos JSON versionados en `evals/datasets/`.

**Pruebas**: pytest (`<9.2`), con red bloqueada por una fixture `autouse`. Dobles de
`tests/doubles.py` y MLflow sustituido con `monkeypatch`. Un escenario `eval` para la
integración real.

**Plataforma objetivo**: máquina de desarrollo con Docker Compose v2 (Windows en este
equipo); servidor MLflow solo en el loopback.

**Tipo de proyecto**: paquete de evaluación de desarrollo (`evals/`), fuera de la topología
hexagonal, con un comando `python -m`.

**Objetivos de rendimiento**: no aplican al producto. Con un trabajador y 10 casos, una
corrida real tarda del orden de segundos a un par de minutos, según la cuota de Gemini. No
hay umbral bloqueante.

**Restricciones**:

- offline por defecto;
- sin secretos ni textos en consola;
- no tocar `src/` ni `db`;
- reproducibilidad de la línea base;
- no importar `evals.run_dedup_eval` (R10).

**Escala/alcance**: 10 casos, 2 corridas, 3 scorers deterministas, 1 juez, 21+ escenarios
BDD.

## Verificación constitucional

*Compuerta antes de la Fase 0 y de nuevo tras la Fase 1.* Norma: `.specify/memory/constitution.md`
4.1.0 y `docs/constitution.md`.

| Compuerta | Exigencia | Diseño | Resultado |
|---|---|---|---|
| I (1.1, 1.13) | Una sola fuente de verdad; las reglas son la línea base | Los literales salen de `get_args` del dominio (R5); las etiquetas TRIAGE-01…07 se observan contra las reglas (E1b) | ✅ |
| I (1.3) | El núcleo es determinista | La línea base es reproducible (E15); el no determinismo queda en el agente | ✅ |
| II (2.1) / 7.1 | Dirección de dependencias; composición solo en la raíz | La composición vive en `evals/`, la excepción que reconoce 7.1; `src/` no importa `evals/` | ✅ |
| III | Puertos mínimos, sin fugas del motor | Solo superficies públicas: `TriageClassifierPort`, `to_contract`, `IncidentSemanticSearchPort` | ✅ |
| IV (4.1, 4.2) | Ruff en verde; veto `TID251` a `mlflow` | `src/` intacto; los vetos no se tocan | ✅ |
| V (5.1–5.3) | BDD antes del código, 1 escenario ⇄ 1 prueba | Spec aclarada con E1–E21 → `test_bdd_*` en `tests/test_week4_triage_evals.py` | ✅ |
| V (5.5, 5.6) | Oráculos de dominio intactos; no debilitar pruebas | No hay cambio de dominio; la auditoría de triaje no cambia | ✅ |
| VI (6.5, 6.6) | Pruebas de IA offline; privacidad | `FakeVerdictProvider`; los logs y la consola no llevan textos | ✅ |
| VII (7.1–7.5) | `evals/`, perfil `eval`, evaluación dual, pruebas offline | Tres deterministas más el juez; `prepare_eval_environment`; red bloqueada | ✅ |
| VII (7.6) | Auditoría humana del juez | Registro JSON más estado informativo (R8) | ✅ |
| VII (7.7) / T5 | Egreso de datos y dependencias con ADR | D-G10 y D-G11 siguen abiertas (ADR de stack) | ⚠️ Desviación registrada |
| T2–T4 | Stack y confinamiento | `mlflow` solo en `evals/` y `tests/`; sin dependencias nuevas | ✅ |
| F1 | Spec → plan → tareas → implementación | Spec aclarada; este plan; tareas pendientes | ✅ |
| F4 (f) | ADR, spec y docs al día | ADR-008 aceptado; F4 (f) sigue sin cumplirse por D-G10/D-G11 | ⚠️ Igual que specs 008–011 |
| F4 (g) | Pruebas offline de `evals/` en verde y `src/` sin importar `evals`/`mlflow` | Lo comprueba E14 | ✅ |

**Resultado previo a la Fase 0**: PASA, con las desviaciones ya registradas D-G10 y D-G11.
No hay violación nueva que justificar.

**Resultado tras la Fase 1**: PASA. El diseño no añade dependencias, rutas, puertos ni
cambios de dominio. Ninguna fila cambió.

## Estructura del proyecto

### Documentación (esta funcionalidad)

```text
specs/012-triage-agent-evals/
├── spec.md                  # aclarada (/speckit.clarify)
├── plan.md                  # este archivo
├── research.md              # Fase 0: R1–R12
├── data-model.md            # Fase 1: caso, respuesta, calificación, corrida, auditoría
├── quickstart.md            # Fase 1: guía de validación
├── contracts/
│   ├── triage-golden-dataset.md
│   ├── predict-output.md
│   ├── judge-audit-record.md
│   └── run-triage-eval-cli.md
├── checklists/requirements.md
└── tasks.md                 # Fase 2 (/speckit.tasks; no lo crea este comando)
```

### Código fuente (raíz del repositorio)

```text
evals/
├── datasets/
│   ├── dedup_golden.json            # sin cambios (spec 009)
│   ├── triage_golden.json           # NUEVO: 10 casos (FR-001)
│   └── triage_judge_audit.json      # NO se entrega; lo crea la primera auditoría humana (R8)
├── scorers/
│   ├── __init__.py                  # MODIFICADO: reexporta también los scorers de triaje
│   ├── dedup_scorers.py             # sin cambios
│   └── triage_scorers.py            # NUEVO: 3 scorers + build_triage_rationale_judge
├── run_dedup_eval.py                # sin cambios
├── run_triage_eval.py               # NUEVO: dataset, predict_fn, corridas, auditoría, resumen, main
├── seed_corpus.py                   # sin cambios (se reutiliza)
└── inspect_eval.py                  # sin cambios

tests/
├── doubles.py                       # sin cambios (FakeVerdictProvider, RecordingSemanticSearch…)
└── test_week4_triage_evals.py       # NUEVO: E1–E21, offline salvo E21 (`eval`)

AGENTS.md                            # MODIFICADO: comando y desviación de spec 012
src/                                 # SIN CAMBIOS
```

**Decisión de estructura**: se replica la organización de spec 009 en `evals/` (dataset,
scorers y ejecutor) y la de spec 011 en `tests/` (suite de la Semana 4 con red bloqueada).
`evals/scorers/__init__.py` solo añade reexportaciones.

### Diseño de `evals/run_triage_eval.py`

| Pieza | Responsabilidad | Requisitos |
|---|---|---|
| `load_triage_dataset(path)` | Valida el esquema, la cobertura y las llaves exactas, y da la forma de MLflow | FR-001, FR-002 |
| `dataset_sha256(path)` | Hash del dataset para parámetros y auditoría | FR-013 |
| `RulesBaselineClassifier` | Delega en `RuleBasedTriageClassifier()` y marca la reetiqueta `heuristic_baseline` | FR-007, R3 |
| `ClassifierRuntime` (dataclass) + `use_classifier()` | Clasificador activo, etiqueta y `Counter` con candado | R6 |
| `predict_fn(incident_id, raw_text, source_incident_id)` | `IncidentReport` → `classify_incident` → `to_contract`, más reetiqueta, `rationale` y `source_incident_id` | FR-007–FR-009 |
| `open_eval_components()` | Guarda de URL, clave, almacén pgvector y agente | FR-010, R11 |
| `load_judge_audit(...)` → `AuditStatus` | Estados `none`, `stale`, `invalid` y `current` | FR-013 |
| `run_evaluation(*, skip_judge, dataset_path, prepare, open_components, judge_factory, audit_path)` | Orden de efectos y dos corridas con parámetros y conteos | FR-010, FR-012 |
| `format_summary(results, audit)` | Tabla, marca del juez, conteos e identificadores de corrida | FR-011 |
| `main(argv)` | `--skip-judge`, códigos 0/1 y errores sin secretos | FR-011 |

Las dependencias inyectables (`prepare`, `open_components`, `judge_factory`, `audit_path`)
son las que usan E14–E20 para correr sin infraestructura.

### Mapa de escenarios → pruebas (`tests/test_week4_triage_evals.py`)

| Escenarios | Qué se ejercita | Dobles |
|---|---|---|
| E1, E1b, E1c | `load_triage_dataset` sobre el archivo real y sobre copias alteradas en `tmp_path`; reglas sobre TRIAGE-01…07 | — |
| E2–E6 | Los tres scorers con dicts escritos a mano (`parametrize` para las tablas) | — |
| E7–E8 | `build_triage_rationale_judge` y `judge_template_variables` con la red bloqueada | — |
| E9–E13 | `predict_fn` con `use_classifier(...)` | `FakeVerdictProvider`, `RecordingSemanticSearch`, `FailingSemanticSearch`, `CountingIncidentRepository` |
| E14–E18 | `run_evaluation`/`main` con MLflow sustituido con `monkeypatch` y `prepare`/`open_components` falsos; E14 añade un barrido AST de `src/` (sin `evals`/`mlflow`) | sustituto de MLflow |
| E19–E20 | `format_summary` con registros de auditoría en `tmp_path` | — |
| E21 | Corrida real con `--skip-judge` (marcador `eval`, sin bloqueo de red) | — |

### Cambios a documentos

- `spec.md`: la ruta de la suite pasa a `tests/test_week4_triage_evals.py` (R9). Ya está
  aplicado en este comando.
- `AGENTS.md` (en implementación): comando `evals.run_triage_eval`, línea de pytest y la
  desviación de spec 012 (D-G10/D-G11), siguiendo el formato de spec 009.

## Secuencia de implementación (para `/speckit.tasks`)

1. **Dataset**: `triage_golden.json` con los textos de `data-model.md` §3 y la revisión
   humana de TRIAGE-08…10. Pruebas: E1, E1b, E1c.
2. **Scorers y juez**: `triage_scorers.py` y la reexportación. Pruebas: E2–E8.
3. **Predicción**: `RulesBaselineClassifier`, runtime y `predict_fn`. Pruebas: E9–E13.
4. **Corridas y resumen**: `open_eval_components`, auditoría, `run_evaluation`,
   `format_summary` y `main`. Pruebas: E14–E20.
5. **Integración**: E21 con `db-eval`, `mlflow` y la clave; `AGENTS.md`.
6. **Verificación F4**: `ruff check src/`, `pytest` completo, `_run_demo`, auditoría de
   triaje y `git status --porcelain src/` vacío.

Los pasos 2 y 3 son independientes entre sí; el 4 depende de ambos.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| `gemini-2.5-flash` no disponible para la clave | `GEMINI_JUDGE_MODEL` lo cambia; un fallo al construir el juez lo desactiva (FR-012) |
| La API `mlflow.genai` cambia entre versiones menores | La imagen y el cliente están fijados (ADR-008); el sustituto de MLflow cubre la forma de llamada |
| Cuota de Gemini agotada a mitad de la corrida | Un trabajador; los casos caen al respaldo y se cuentan como degradación (E12) |
| Fuga del caso por el contexto | La exclusión es nativa del agente (R1); E10 la vigila |
| TRIAGE-10 es inalcanzable por el catálogo | Se documenta como hallazgo, no como error (spec §2.8) |

## Seguimiento de complejidad

Sin violaciones nuevas de la Constitución que justificar. Una nota de diseño: `predict_fn`
lee un runtime de módulo (`use_classifier`), porque MLflow llama a `predict_fn(**inputs)`
sin contexto. Es el mismo patrón ya revisado en `run_dedup_eval.py`, con estado inmutable
salvo el contador con candado (R6).
