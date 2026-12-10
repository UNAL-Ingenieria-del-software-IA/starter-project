# Guía de validación: Evaluación MLflow del agente de triaje (H006)

Comandos desde la raíz del repositorio. Contratos en [contracts/](contracts/); entidades en
[data-model.md](data-model.md).

## 1. Verificación offline (obligatoria, sin red ni Docker)

```bash
uv run ruff check src/
uv run python -X utf8 -m pytest -v tests/test_week4_triage_evals.py
```

Esperado: E1–E20 en verde y E21 `SKIPPED` (marcador `eval`). La fixture `autouse` bloquea la
red, así que cualquier llamada accidental a Gemini, PostgreSQL o MLflow hace fallar la
prueba.

Verificación completa (F4 a–c y g):

```bash
uv run python -X utf8 -m pytest -v
uv run python -X utf8 -m src.sla_calculator
uv run python -X utf8 -m src.triage_rules
git status --porcelain src/
```

Esperado: todo en verde, la auditoría de triaje sin cambios en su salida y `src/` sin
cambios.

## 2. Corrida real (perfil `eval`)

Prerrequisitos en `.env`: `EVAL_DATABASE_URL` (base `incidentops_eval` en `127.0.0.1:5434`)
y `GEMINI_API_KEY`. Opcionalmente `GEMINI_JUDGE_MODEL`.

```bash
docker compose --profile eval up -d --wait db-eval mlflow
uv run --env-file .env python -X utf8 -m evals.run_triage_eval --skip-judge
```

Esperado:

- código `0`;
- la tabla de [contracts/run-triage-eval-cli.md](contracts/run-triage-eval-cli.md) con
  `severity_exact_match/mean`, `team_exact_match/mean` y
  `domain_contract_and_strategy/mean` en ambas corridas;
- la línea base con severidad 0.700, equipo 0.900 y contrato 0.000 (SC-004, R12);
- en `http://localhost:5000`, el experimento `incidentops-triage-evals` con
  `triage_rules_baseline` y `triage_langgraph_agent`.

Con juez:

```bash
uv run --env-file .env python -X utf8 -m evals.run_triage_eval
```

Esperado: aparece la fila `triage_rationale_quality/mean`, marcada «informativa: sin
auditoría humana vigente» hasta que exista el registro de
[contracts/judge-audit-record.md](contracts/judge-audit-record.md).

Prueba de integración:

```bash
uv run --env-file .env python -X utf8 -m pytest -v -m eval -k triage
```

## 3. Reproducibilidad de la línea base (SC-004)

Ejecuta dos veces `--skip-judge` y compara la columna `triage_rules_baseline`: debe ser
idéntica.

## 4. Casos negativos rápidos

| Acción | Esperado |
|---|---|
| Ejecutar con `EVAL_DATABASE_URL` igual a la base operativa | `1` y `error [eval_database_url_…] …`, sin corridas |
| Ejecutar sin `GEMINI_API_KEY` | `1` y `error [eval_gemini_key_missing] GEMINI_API_KEY: falta la variable.` |
| Ejecutar con `mlflow` apagado | `1` y `error [eval_run_failed]: fallo inesperado (<Tipo>)` |

## 5. Primera auditoría humana

Sigue [contracts/judge-audit-record.md](contracts/judge-audit-record.md) §«Cómo se audita»
y vuelve a correr con juez. La fila del juez debe mostrar el acuerdo y la fecha.
