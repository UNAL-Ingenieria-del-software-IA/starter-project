# Contrato: límites de entrada en CLI y MCP (bloque B, Principio 8.4)

Los topes de `src/adapters/inbound/input_limits.py` se aplican en cada adaptador **antes**
de llamar a `IncidentService`. Producen el mismo `ValidationError` que spec 003.

| Entrada | Tope | CLI | MCP |
|---|---|---|---|
| `--raw-text` / `raw_text` (`triage`, `create`) | 4 000 | exit `1`; stderr `error [invalid_payload] raw_text: El campo supera los 4000 caracteres.` | `ToolError("error [invalid_payload] raw_text: El campo supera los 4000 caracteres.")` |
| `--title` / `title` (`create`) | 200 | ídem con `title` | ídem |
| `--incident-id` / `incident_id` (`triage`, `create`) y `INCIDENT_ID` / `incident_id` (`sla`, `evaluate_incident_sla`) | 64 | ídem con `incident_id` | ídem |

- No se llama al servicio cuando se excede un tope: el doble del servicio registra cero
  llamadas.
- En el límite exacto (4 000, 200, 64) la entrada se acepta y sigue su validación normal.
  Por ejemplo, un `incident_id` de 37 a 64 caracteres sigue fallando por la expresión
  `INC-[A-Za-z0-9-]{1,32}` de spec 003.
- `INCIDENTOPS_API_KEY` no afecta a ninguno de los dos canales.
- La herramienta MCP `search_similar_incidents` aplica el tope de `raw_text` a `query`.
