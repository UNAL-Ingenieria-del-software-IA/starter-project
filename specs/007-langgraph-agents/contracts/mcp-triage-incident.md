# Contrato: herramienta MCP `triage_incident` y `create_incident`

**Spec**: [spec.md](../spec.md) · **Plan**: [plan.md](../plan.md) · **Fecha**: 2026-11-30

El canal MCP (`src/adapters/inbound/mcp_server.py`) consume el mismo `IncidentService` y las
mismas proyecciones. El triaje publica `strategy` y `similar_incident_ids`; la creación no
cambia su cuerpo (FR-025, RNF-014). Se conservan las secciones que el cliente LLM ve
(`Funcionamiento y efectos`, `Args`, `Returns`, `Errors`; spec 005 E11).

## `triage_incident`

```python
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False))
def triage_incident(incident_id: str, raw_text: str) -> dict[str, Any]:
    ...
```

### Docstring exigido (resumen)

- **Funcionamiento y efectos**: clasifica un único reporte sin guardarlo. Puede apoyarse en
  incidentes históricos parecidos como **memoria semántica** (abiertos y resueltos) cuando el
  agente está compuesto. La severidad sale del impacto, nunca de palabras de urgencia. Si el
  proveedor o el índice de contexto fallan, responde con el motor determinista de reglas; el
  operador nunca recibe un error por la IA. No crea, no modifica y no lee el almacén de
  incidentes a través del repositorio.
- **Args**: `incident_id` (etiqueta local no publicada), `raw_text` (no vacío).
- **Returns**: `{"results": [ … ]}` con un elemento por reporte. Campos: `severity`,
  `component`, `recommended_team`, `action`, `duplicate_type`, `duplicate_group_key`,
  `merge`, `analysis`, **`strategy`** (`heuristic` | `langgraph_agent` |
  `heuristic_fallback`) y **`similar_incident_ids`** (lista de 0–3 ids del contexto entregado
  al modelo; `[]` sin agente o con respaldo). Es el mismo cuerpo que `POST /v1/triage` y
  `cli triage --format json`.
- **Errors**: `error [invalid_payload] incident_id: …`, `error [invalid_payload]
  reports[0].raw_text: …`, `error [internal_error]: <tipo>`. Nunca se propaga un fallo del
  proveedor de IA.

### Salida

```json
{
  "results": [
    {
      "severity": "P0",
      "component": "payment-gateway",
      "recommended_team": "Backend-Core",
      "action": "escalate_24x7",
      "duplicate_type": "none",
      "duplicate_group_key": "payment-availability",
      "merge": false,
      "analysis": ["…"],
      "strategy": "langgraph_agent",
      "similar_incident_ids": ["INC-2001"]
    }
  ]
}
```

## `create_incident`

- **Firma**: `create_incident(title, raw_text, incident_id=None, created_at=None)`.
- **Funcionamiento y efectos**: persiste un incidente nuevo. La clasificación puede venir
  del agente (con la misma memoria semántica y el mismo respaldo determinista), pero la
  respuesta **no publica** `strategy`, `triage_strategy` ni `similar_incident_ids`: conserva
  el contrato de spec 003 + spec 006. Los duplicados y el SLA siguen siendo deterministas.
- **Returns**: los campos actuales (`incident_id`, `title`, `status`, `created_at`,
  `resolved_at`, `severity`, `component`, `recommended_team`, `action`,
  `duplicate_group_key`, `analysis`, `is_duplicate`, `duplicate_of`, `possible_duplicates`,
  `semantic_search`).
- **Errors**: los actuales (`invalid_payload`, `invalid_timestamp`,
  `incident_id_conflict`, `database_unavailable`, `internal_error`).

## Reglas de canal

1. Cada herramienta devuelve la misma proyección que el JSON del CLI y REST.
2. `stdout` es el canal JSON-RPC: la herramienta nunca imprime; los logs van por `logging`.
3. Las anotaciones se mantienen: triaje de solo lectura e idempotente; creación no
   destructiva y no idempotente.
4. Las herramientas se describen con las cuatro secciones y documentan sus parámetros.
5. Un fallo de la IA no cambia el resultado ni el código de error del canal.
