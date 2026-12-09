# Contrato: comando `python -m evals.run_triage_eval`

```text
uv run --env-file .env python -X utf8 -m evals.run_triage_eval [--skip-judge]
```

| Entorno | Uso |
|---|---|
| `EVAL_DATABASE_URL` | obligatoria; guarda de spec 008 (`postgresql://`, base `*_eval`, distinta de `DATABASE_URL`) |
| `GEMINI_API_KEY` | obligatoria para el agente y el juez |
| `MLFLOW_TRACKING_URI` | opcional; por defecto `http://localhost:5000` |
| `GEMINI_MODEL`, `GEMINI_EMBEDDING_MODEL` | opcionales; los valores por defecto son los del agente y el almacén |
| `GEMINI_JUDGE_MODEL` | opcional; por defecto `gemini-2.5-flash` |
| `MLFLOW_GENAI_EVAL_MAX_WORKERS` | se fija en `1` si no está definida |

## Orden de efectos (FR-010)

1. Carga y valida el dataset; si falla, no hay efectos externos.
2. Fija `MLFLOW_GENAI_EVAL_MAX_WORKERS=1` si no está definida.
3. `set_tracking_uri` y `set_experiment("incidentops-triage-evals")`.
4. `prepare_eval_environment()`: guarda de la URL, comprobación de `GEMINI_API_KEY`
   (`eval_gemini_key_missing`), sondeo, reinicio y siembra de `db-eval`.
5. Abre el almacén pgvector sobre `db-eval` y compone el agente con la clave ya validada.
6. Construye el juez, salvo `--skip-judge`, y lee la auditoría.
7. Corrida `triage_rules_baseline` y luego `triage_langgraph_agent`.
8. Cierra el almacén y el repositorio, también si hubo error.

## Salida

stdout, código `0`:

```text
Experimento 'incidentops-triage-evals': resumen comparativo
métrica                             triage_rules_baseline  triage_langgraph_agent
----------------------------------  ---------------------  ----------------------
domain_contract_and_strategy/mean   0.000                  0.900
severity_exact_match/mean           0.700                  0.900
team_exact_match/mean               0.900                  0.900
triage_rationale_quality/mean       0.800                  0.900   (informativa: sin auditoría humana vigente)

casos por estrategia: triage_rules_baseline baseline=10 · triage_langgraph_agent agente=9 respaldo=1
triage_rules_baseline: run_id=…
triage_langgraph_agent: run_id=…
```

Las cifras son ilustrativas. La consola nunca muestra URLs, claves, textos de reportes ni
justificaciones (RNF-005).

stderr y código `1`:

| Situación | Línea |
|---|---|
| Dataset, guarda, base o clave (las tres últimas, en la preparación) | `error [<código>] <campo>: <mensaje>` (`EvalSeedError`) |
| Cualquier otro fallo | `error [eval_run_failed]: fallo inesperado (<TipoDeExcepción>)` |

Avisos en stderr que no cambian el código de salida:

| Situación | Línea |
|---|---|
| El juez no se pudo construir | `aviso: juez desactivado (<Tipo>)` |
| El registro de auditoría es inválido | `aviso: auditoría del juez inválida (<campo>)` |
