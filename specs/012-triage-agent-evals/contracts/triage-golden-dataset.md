# Contrato: dataset `evals/datasets/triage_golden.json`

Lo consume `load_triage_dataset(path)` en `evals/run_triage_eval.py`. Cualquier desviación
lanza `EvalSeedError("eval_dataset_invalid", <mensaje>, <campo>)`, y el comando la imprime
como `error [eval_dataset_invalid] <campo>: <mensaje>` (FR-002, E1c).

## Esquema (JSON Schema 2020-12, normativo)

```json
{
  "type": "array",
  "minItems": 10,
  "maxItems": 10,
  "items": {
    "type": "object",
    "additionalProperties": false,
    "required": ["case_id", "category", "inputs", "expectations"],
    "properties": {
      "case_id": {"type": "string", "pattern": "^TRIAGE-(0[1-9]|10)$"},
      "category": {"type": "string", "minLength": 1},
      "inputs": {
        "type": "object",
        "additionalProperties": false,
        "required": ["incident_id", "raw_text", "source_incident_id"],
        "properties": {
          "incident_id": {"type": "string", "minLength": 1},
          "raw_text": {"type": "string", "minLength": 1},
          "source_incident_id": {"type": ["string", "null"], "pattern": "^INC-10(0[1-9]|10)$"}
        }
      },
      "expectations": {
        "type": "object",
        "additionalProperties": false,
        "required": ["severity", "recommended_team", "expected_agent_strategy", "notes"],
        "properties": {
          "severity": {"enum": ["P0", "P1", "P2", "P3"]},
          "recommended_team": {"enum": ["Backend-Core", "Platform-SRE", "Data-DBA", "Security-IAM"]},
          "expected_agent_strategy": {"const": "langgraph_agent"},
          "notes": {"type": "string", "minLength": 1}
        }
      }
    }
  }
}
```

Los `enum` del esquema documentan los literales vigentes. La validación real los lee del
dominio con `get_args(SeverityLevel)` y `get_args(TeamName)`, no de este archivo.

## Reglas que el esquema no expresa

| Regla | Campo informado en el error |
|---|---|
| `case_id` únicos | `case_id` |
| `inputs.incident_id == source_incident_id` cuando hay origen; si no, `== case_id` | `inputs.incident_id` |
| Aparecen P0, P1, P2 y P3 | `expectations.severity` (cobertura) |
| Aparecen los cuatro equipos | `expectations.recommended_team` (cobertura) |

## Forma devuelta por el cargador

```json
[{"inputs": {"incident_id": "…", "raw_text": "…", "source_incident_id": "…"},
  "expectations": {"severity": "…", "recommended_team": "…",
                   "expected_agent_strategy": "langgraph_agent", "notes": "…",
                   "case_id": "TRIAGE-NN", "category": "…"}}]
```

MLflow llama a `predict_fn(**inputs)`, así que las llaves de `inputs` son exactamente los
parámetros de `predict_fn`.
