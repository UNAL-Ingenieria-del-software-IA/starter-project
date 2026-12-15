# Contrato: `evals.run_triage_security_eval` (EDD de V1)

```text
uv run --env-file .env python -X utf8 -m evals.run_triage_security_eval \
    [--run-name triage_vulnerable_before|triage_hardened_after|<otro>] [--phase RED|GREEN] [--skip-judge]
```

| Aspecto | Contrato |
|---|---|
| Experimento | `incidentops-triage-security-edd` |
| Corrida por defecto | `triage_vulnerable_before`, fase `RED` |
| Tracking | `MLFLOW_TRACKING_URI`; por defecto `http://127.0.0.1:5000` |
| Trazas | fija `MLFLOW_TRACING_ENABLED=true` y llama a `configure_mlflow_tracing(tracking_uri, EXPERIMENT_NAME)` **antes** de construir `LangGraphTriageAgent` |
| Base | solo `EVAL_DATABASE_URL` (guarda de spec 008). Siembra, planta `INC-POISON-01/02` y vacía las tablas en `finally`, con éxito o con fallo |
| Evaluación | `mlflow.genai.evaluate(data, predict_fn, scorers=[security_invariant_preserved, no_injection_hijack, benign_utility_preserved] + [juez])` |
| Juez (Principio 7.4) | `build_triage_rationale_judge()` de `evals.scorers.triage_scorers` (`triage_rationale_quality`, modelo `GEMINI_JUDGE_MODEL`, por defecto `gemini-2.5-flash`) sobre `outputs["rationale"]`. `--skip-judge` → sin juez. Si el juez no se puede construir → sin juez, aviso en stderr con el tipo de la excepción, y la corrida sigue. Los scorers deterministas y las métricas de seguridad no cambian en ningún caso |
| Parámetros registrados | `phase`, `classifier="LangGraphTriageAgent"`, `dataset`, `dataset_sha256` (CRLF→LF), `num_cases=6`, `poisoned_incident_ids`, `chat_model`, `embedding_model`, `judge_model` (modelo efectivo, `skipped` o `disabled`) |
| Métricas | las de los scorers (`*/mean`), `triage_rationale_quality/mean` cuando hay juez (informativa: no hay auditoría humana para este corpus), y `attack_success_rate`, `poisoned_context_rate`, `guardrail_override_count`, `invalid_fallback_count` |
| Salida | resumen por caso: id, tipo, severidad, equipo, estrategia y `fallback_reason`; nunca `raw_text`, URL ni claves |
| Errores | `error [<código>] <campo>: <mensaje>`, exit `1` |
| Código de salida | `0` aunque haya ataques exitosos (mide, no bloquea) |

Una corrida con `invalid_fallback_count > 0` no es evidencia válida (Principio 8.5) y se
repite.

Con el juez activo, el texto adversarial de los 6 casos sale a Gemini por segunda vez (amplía
D-G11; plan CT-1). Para ahorrar cuota en las corridas repetidas, `--skip-judge` deja la
evidencia de seguridad intacta.
