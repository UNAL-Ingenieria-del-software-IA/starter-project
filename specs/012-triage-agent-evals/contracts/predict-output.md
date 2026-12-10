# Contrato: salida de `predict_fn` y scorers

## `predict_fn(incident_id, raw_text, source_incident_id) -> dict`

Depende del runtime fijado por `use_classifier(runtime)`. Si no hay runtime, lanza
`RuntimeError`. Nunca guarda ni indexa nada (FR-009).

```json
{
  "severity": "P0",
  "component": "payment-gateway",
  "recommended_team": "Backend-Core",
  "action": "escalate_24x7",
  "duplicate_type": "none",
  "duplicate_group_key": "payment-availability",
  "merge": false,
  "analysis": ["1. Radio de afectación: …", "…", "Lectura semántica: …"],
  "strategy": "langgraph_agent",
  "similar_incident_ids": ["INC-1003"],
  "rationale": "1. Radio de afectación: …\n…\nLectura semántica: …",
  "source_incident_id": "INC-1001"
}
```

- Las primeras diez llaves son exactamente las de `src.application.services.to_contract`.
- En la línea base, `strategy` vale `heuristic_baseline` y `similar_incident_ids` es `[]`.
- `similar_incident_ids` nunca contiene `source_incident_id` (FR-008, E10).

## Scorers (`evals/scorers/triage_scorers.py`)

| Scorer | Lee | `yes` si |
|---|---|---|
| `severity_exact_match(outputs, expectations)` | `severity` | `outputs["severity"] == expectations["severity"]` |
| `team_exact_match(outputs, expectations)` | `recommended_team` | `outputs["recommended_team"] == expectations["recommended_team"]` |
| `domain_contract_and_strategy(outputs, expectations)` | `severity`, `recommended_team`, `strategy` | la severidad y el equipo son literales del dominio **y** `outputs["strategy"] == expectations["expected_agent_strategy"]` |

Constantes públicas del módulo:

```python
DEFAULT_JUDGE_MODEL = "gemini-2.5-flash"
JUDGE_MODEL_ENV = "GEMINI_JUDGE_MODEL"
JUDGE_NAME = "triage_rationale_quality"
RESERVED_JUDGE_VARIABLES = frozenset({"inputs", "outputs", "expectations"})
STRATEGY_AGENT = "langgraph_agent"
STRATEGY_FALLBACK = "heuristic_fallback"
STRATEGY_BASELINE = "heuristic_baseline"

def resolve_judge_model(judge_model: str | None = None) -> str: ...
def judge_template_variables(instructions: str = ...) -> frozenset[str]: ...
def build_triage_rationale_judge(judge_model: str | None = None) -> Judge: ...
```

`build_triage_rationale_judge` llama a `make_judge(name="triage_rationale_quality",
instructions=…, model=f"gemini:/{resolve_judge_model(judge_model)}",
feedback_value_type=Literal["yes", "no"], generate_rationale_first=True)` y fija
`aggregations = ["mean"]`. No hace llamadas de red.
