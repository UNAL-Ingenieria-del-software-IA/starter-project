# Plan de implementación: Inspector de evaluaciones MLflow

**Rama**: `feat/spec-008-009-evals` | **Fecha**: 2026-12-08 |
**Spec**: [spec.md](spec.md)

## Resumen

Un módulo de solo lectura, `evals/inspect_eval.py`, en tres capas: lectura de MLflow
(`load_experiment_report`), normalización pura (`select_latest_runs`, `latest_metrics`,
`case_from_trace`) y render puro (`render_experiment_markdown`). `main` une las tres, imprime
el Markdown y opcionalmente lo exporta.

## Contexto técnico

- **Lenguaje**: Python 3.10 (`uv`), `-X utf8` en Windows.
- **Dependencias**: `mlflow` 3.18.0 (ya declarado, D-G10) y biblioteca estándar.
- **APIs de MLflow**: `get_experiment_by_name`, `search_runs(output_format="list")`,
  `search_traces(locations=[…], run_id=…, return_type="list")`,
  `Trace.search_assessments(type=…)`, `TraceData.request/response`.
- **Pruebas**: pytest offline con `monkeypatch` sobre `mlflow` y `Feedback`/`Expectation`
  reales; E13 con marcador `eval`.
- **Restricciones**: sin cambios en `src/`; no importa `evals.run_dedup_eval` (evita psycopg
  y LangGraph); nunca imprime la URI de tracking ni mensajes de excepción.

## Verificación constitucional

| Puerta | Estado |
|---|---|
| F1 (spec antes del código) | Cumple: spec.md escrito antes de `evals/inspect_eval.py` |
| Art. 3.4 (escenario ⇄ prueba) | Cumple: E1–E13 ⇄ `test_bdd_e1…e13` |
| Art. 3.2/T5 (stack con ADR) | Desviación D-G10 ampliada |
| Egreso de datos | Desviación D-G12 (decisión del usuario) |
| Fronteras hexagonales | No aplica: `evals/` está fuera de `src/` y no lo importa |

## Estructura

```text
evals/inspect_eval.py                          # nuevo
tests/test_spec_010_mlflow_eval_inspector.py   # nuevo
specs/010-mlflow-eval-inspector/{spec,plan}.md # nuevos
AGENTS.md, .gitignore                          # comando, desviación, evals/reports/
```

## Pasos

1. Normalización y render puros + E1–E5.
2. `load_experiment_report` + E6–E7.
3. `main` + E8–E12; E13 `eval`.
4. `AGENTS.md` y `.gitignore`.
5. `uv run ruff check src/`, `uv run ruff check evals/ tests/`, `pytest -v` completo.
