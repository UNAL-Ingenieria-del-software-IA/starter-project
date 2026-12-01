# Contrato: `cli triage --format json`

**Spec**: [spec.md](../spec.md) · **Plan**: [plan.md](../plan.md) · **Fecha**: 2026-11-30

El CLI comparte `IncidentService.triage_incident` y `to_contract` con REST y MCP. El cuerpo
JSON crece de forma aditiva con `strategy` y `similar_incident_ids`; los demás campos no
cambian (FR-025, RNF-014).

## Comando

```bash
uv run python -X utf8 -m src.adapters.inbound.cli triage \
  --raw-text "La pasarela de pagos está caída, ningún cliente puede pagar" \
  --incident-id INC-3101 \
  --now 2026-11-30T09:00:00 \
  --format json
```

## Cuerpo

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
      "analysis": [
        "1. Radio de afectación: …",
        "2. Impacto funcional: …",
        "3. Riesgo de seguridad/disponibilidad: …",
        "4. Severidad: P0 por …",
        "5. Enrutamiento: payment-gateway → guardia Backend-Core.",
        "6. Lectura semántica: …"
      ],
      "strategy": "langgraph_agent",
      "similar_incident_ids": ["INC-2001"]
    }
  ]
}
```

- `strategy` ∈ `heuristic`, `langgraph_agent`, `heuristic_fallback`.
- `similar_incident_ids` siempre es una lista; máximo tres; `[]` sin agente o con respaldo.
- La nota «Lectura semántica:» solo aparece cuando decidió el agente; no lleva ids.
- `--incident-id` es una etiqueta local y no se publica.

## Modo tabla

`--format table` mantiene su presentación humana (ID, severidad, componente, equipo, grupo y
acción). No es contrato y no incorpora los campos nuevos; la paridad se verifica con
`--format json` (E34).

## Errores y códigos

| Situación | Salida | Código |
|---|---|---|
| Entrada válida | Cuerpo JSON por stdout | `0` |
| `raw_text` vacío, lote vacío o etiqueta vacía | `error [invalid_payload] …` por stderr | `1` |
| Opción desconocida | Error de uso | `2` |
| Fallo inesperado | `error [internal_error]: <tipo>` por stderr | `4` |

## Paridad

El mismo reporte con la misma composición produce el mismo cuerpo por
`POST /v1/triage`, `POST /api/v1/incidents/triage`, este comando y la herramienta MCP
`triage_incident` (E34). La creación (`cli create --format json`) **no** publica
`strategy` ni `similar_incident_ids`.
