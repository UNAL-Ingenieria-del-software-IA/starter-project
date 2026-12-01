# Contrato: `TriageClassifierPort`

**Spec**: [spec.md](../spec.md) · **Plan**: [plan.md](../plan.md) · **Fecha**: 2026-11-30

Puerto secundario declarado en `src/application/ports.py` con `typing.Protocol` y
`@runtime_checkable` (Constitución Art. 3.1–3.2, ADR-007 §3, FR-015).

## Forma

```python
from datetime import datetime
from typing import Protocol, Tuple, runtime_checkable

from src.domain.models import IncidentReport, TriageResult


@runtime_checkable
class TriageClassifierPort(Protocol):
    def classify_incident(self, report: IncidentReport) -> TriageResult:
        """Clasificación de un reporte. Nunca lanza por la parte de IA (Art. VI.2)."""
        ...
```

## Reglas

1. **Un solo método.** No se añaden `classify_batch`, proveedor, modelo, prompt,
   credenciales, red ni SQL (Art. 3.3).
2. **Entrada completa.** `IncidentReport` lleva `incident_id`, `raw_text` y `created_at`;
   el instante viaja con el reporte, no como argumento suelto.
3. **Salida de dominio.** Devuelve `TriageResult`; los campos `strategy` y
   `similar_incident_ids` los fija la implementación concreta.
4. **Nunca lanza por la IA.** Una implementación con IA captura los fallos del proveedor, del
   contexto y de la validación, y devuelve el resultado de la línea base con
   `strategy="heuristic_fallback"` (Art. 6.2, FR-023).
5. **Sin estado compartido.** La implementación debe ser segura para solicitudes concurrentes
   (RNF-015).
6. **Conformidad estructural.** Los adaptadores no heredan del puerto; solo satisfacen su
   forma.

## Implementaciones conformes

| Implementación | Capa | Cómo satisface el puerto |
|---|---|---|
| `RuleBasedTriageClassifier` | `src/domain/triage_rules.py` | Envuelve `classify_incident(report)` y devuelve `strategy="heuristic"`. No importa `application`. |
| `LangGraphTriageAgent` | `src/adapters/outbound/langgraph_triage_agent.py` | Grafo LangGraph con contexto y respaldo; devuelve `langgraph_agent` o `heuristic_fallback`. |

## Pruebas de conformidad

| Prueba | Qué fija |
|---|---|
| `test_fr015_puerto_minimo` | El `Protocol` existe, es `runtime_checkable` y expone solo `classify_incident`. |
| `test_fr018_creacion_usa_clasificador` | `create_incident` invoca el puerto inyectado y guarda sus valores. |
| `test_rnf012_confinamiento` | Dominio y aplicación no importan `langgraph`, `langchain_*`, `pydantic` ni `pgvector`. |

## Fuera del contrato

- El veredicto crudo del modelo, la confianza, el proveedor y el prompt.
- La estrategia de recuperación de contexto (umbral, límite, `only_open`).
- Los detalles de composición (los decide la fábrica, D-G5).
