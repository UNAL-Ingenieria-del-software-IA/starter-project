# Plan de implementación: Suite offline de evaluaciones de duplicados (Semana 4)

**Rama**: `feat/spec-008-009-evals` | **Fecha**: 2026-12-08 |
**Spec**: [spec.md](spec.md)

## Resumen

Una suite nueva, `tests/test_week4_dedup_evals.py`, que recorre offline la cadena de
evaluación de duplicados (corpus → guarda → golden → scorers → juez → reporte), más dos
cambios mínimos en `evals/seed_corpus.py` decididos por el usuario: el alias
`load_seed_corpus` y `EvalSeedError(RuntimeError, ValueError)`.

## Contexto técnico

- **Lenguaje**: Python 3.10 (`uv`), `-X utf8` en Windows.
- **Dependencias**: ninguna nueva. `pytest`, `mlflow` 3.18 (`Feedback`, `make_judge`), dobles de
  `tests/doubles.py`.
- **Aislamiento**: fixture `autouse` con `monkeypatch` sobre `socket.socket.connect`,
  `psycopg.connect` y `urllib.request.urlopen`, y `delenv` de `GEMINI_API_KEY`,
  `GEMINI_JUDGE_MODEL`, `MLFLOW_TRACKING_URI`, `DATABASE_URL`, `EVAL_DATABASE_URL`.
- **Restricciones**: sin cambios en `src/`; `resolve_eval_database_url` se llama siempre con
  `environ` inyectado.

## Verificación constitucional

| Puerta | Estado |
|---|---|
| F1 (spec antes del código) | Cumple: spec.md y plan.md antes de la suite y del alias |
| Art. 3.4 (escenario ⇄ prueba) | Cumple: E1–E9 ⇄ `test_bdd_e1…e9` |
| Art. 3.2/T5 (stack con ADR) | Hereda D-G10 (`mlflow`), sin ampliarla |
| Fronteras hexagonales | No aplica: `evals/` y `tests/` están fuera de `src/` |

## Estructura

```text
specs/011-week4-dedup-evals-tests/{spec,plan}.md  # nuevos
evals/seed_corpus.py                              # alias + jerarquía de EvalSeedError
specs/008-eval-seed-corpus/spec.md                # nota de enmienda en §6.1
tests/test_week4_dedup_evals.py                   # nuevo
AGENTS.md                                         # comando y lista BDD
```

## Pasos

1. Spec y plan.
2. `EvalSeedError(RuntimeError, ValueError)` y `load_seed_corpus = load_eval_corpus`; enmienda
   en spec 008 §6.1.
3. Suite E1–E9 con la fixture offline.
4. `AGENTS.md`.
5. `uv run ruff check src/`, `uv run ruff check evals/ tests/`, la suite sola, `pytest -v`
   completo (regresión de specs 008–010), `-m src.sla_calculator` y `-m src.triage_rules`.
