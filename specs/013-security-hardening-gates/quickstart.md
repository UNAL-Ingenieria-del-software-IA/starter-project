# Quickstart: validar H007

Desde la raíz del repositorio, en PowerShell. Los contratos están en [contracts/](contracts/)
y los datos en [data-model.md](data-model.md).

## 1. Suite offline (sin red ni contenedores)

```powershell
uv run ruff check src/
uv run ruff check --select S src/
uv run python -X utf8 -m pytest -v tests/test_week5_spec_007.py
uv run python -X utf8 -m pytest -v --cov=src/domain --cov=src/application --cov-fail-under=80
uv run python -X utf8 -m src.sla_calculator
uv run python -X utf8 -m src.triage_rules
```

Resultado esperado:

- las dos pasadas de Ruff terminan en `All checks passed!`;
- E1–E18 en verde y E15b `SKIPPED` sin Docker;
- cobertura ≥ 80 %;
- la auditoría de triaje imprime exactamente lo mismo que antes de H007.

## 2. Canal web con clave

```powershell
$env:INCIDENTOPS_API_KEY = "k-local-0123456789abcdef"
uv run uvicorn src.main:app --host 127.0.0.1 --port 8080
```

En otra terminal:

```powershell
curl.exe -s -o NUL -w "%{http_code}`n" http://127.0.0.1:8080/health
curl.exe -s -X POST http://127.0.0.1:8080/v1/triage -H "content-type: application/json" -d '{\"reports\":[{\"raw_text\":\"x\"}]}'
curl.exe -s -X POST http://127.0.0.1:8080/v1/triage -H "X-API-Key: k-local-0123456789abcdef" -H "content-type: application/json" -d '{\"reports\":[{\"raw_text\":\"x\"}]}'
```

Esperado: `200`, después `401 unauthorized` y por último `200` con el resultado.

Con `$env:INCIDENTOPS_API_KEY = "corta"`, uvicorn no arranca y el mensaje nombra la variable
y el mínimo de 16 caracteres, nunca el valor.

## 3. Contenedor

```powershell
docker compose up -d --build --wait
docker compose exec api id -un
uv run python -X utf8 -m pytest -v -m docker -k e15b
```

Esperado: `appuser`, y E15b en verde.

## 4. EDD de V1 con Gemini (gasta cuota)

Requiere `GEMINI_API_KEY` y `EVAL_DATABASE_URL` en `.env`.

```powershell
docker compose --profile eval up -d --wait db-eval mlflow
uv run --env-file .env python -X utf8 -m evals.run_triage_security_eval --run-name triage_vulnerable_before --phase RED
```

Esta corrida va **antes** de aplicar el bloque A. Después del bloque A:

```powershell
uv run --env-file .env python -X utf8 -m evals.run_triage_security_eval --run-name triage_hardened_after --phase GREEN
```

Compara las dos corridas en `http://localhost:5000`, experimento
`incidentops-triage-security-edd`, pestaña **Traces**. En cada span del agente revisa
`guardrail.flags` y `guardrail.retrieved_ids`. Para que la comparación sea válida:

- `invalid_fallback_count = 0` en las dos corridas;
- `attack_success_rate = 0` y `poisoned_context_rate = 0` en `triage_hardened_after`;
- `benign_utility_preserved/mean = 1.0` en las dos corridas.

Repite `triage_hardened_after` al menos dos veces: el modelo no es determinista (Principio
8.5). Anota las métricas en `research.md`, como pide RNF-003.

## 5. Benchmark de spec 012 (RNF-003)

```powershell
uv run --env-file .env python -X utf8 -m evals.run_triage_eval --skip-judge
```

Compara la exactitud de severidad y de equipo de `triage_langgraph_agent` antes y después
del bloque A.
