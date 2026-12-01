# Contrato: `LangGraphTriageAgent`

**Spec**: [spec.md](../spec.md) · **Plan**: [plan.md](../plan.md) · **Fecha**: 2026-11-30

Adaptador de salida que implementa `TriageClassifierPort` con un `StateGraph` de LangGraph
(FR-019). Vive en `src/adapters/outbound/langgraph_triage_agent.py`. El proveedor, el grafo y
Pydantic quedan confinados a esa capa (T4, RNF-012).

## Constructor

```python
LangGraphTriageAgent(
    semantic_search: IncidentSemanticSearchPort,
    fallback: TriageClassifierPort,
    verdict_provider: Optional[VerdictProvider] = None,
    *,
    api_key: str,
    model: str,
    llm_timeout_seconds: float = 8.0,
    context_timeout_seconds: float = 2.0,
    context_limit: int = 3,
    min_similarity: float = 0.45,
)
```

- `semantic_search`: puerto de contexto (nunca un adaptador concreto).
- `fallback`: `RuleBasedTriageClassifier`; obligatorio.
- `verdict_provider`: forma
  `Callable[[str, datetime, Sequence[SimilarIncidentMatch]], Any]`. En pruebas se inyecta un
  doble; por defecto se construye `ChatGoogleGenerativeAI(...).with_structured_output(...)`.
- El grafo se compila una vez en el constructor.

## Grafo

```text
START → retrieve_similar_incidents → classify_with_llm ─┬─ válido ───────────→ END
                                                         └─ fallo/plazo/inválido
                                                            → fallback_rules → END
```

### `retrieve_similar_incidents`

- Llama a `semantic_search.search_similar(report.raw_text, limit=context_limit,
  only_open=False, exclude_incident_id=report.incident_id,
  min_similarity=min_similarity)`.
- Se ejecuta en un hilo acotado a `context_timeout_seconds`.
- Cualquier excepción o vencimiento → `context=()`; se registra solo el tipo y se continúa.
- **Nunca** enruta al respaldo.

### `classify_with_llm`

- Una sola llamada al proveedor con `raw_text`, `created_at` y el contexto.
- El contexto se presenta como datos delimitados, separado de las instrucciones (RNF-013).
- Se ejecuta en un hilo acotado a `llm_timeout_seconds`.
- Valida el veredicto y deriva el resultado (ver abajo).
- Ante excepción, plazo, `api_key` vacía o veredicto inválido → `result=None` y arista
  condicional a `fallback_rules`.

### `fallback_rules`

- Llama a `fallback.classify_incident(report)`.
- Devuelve el resultado **sin modificar** salvo `strategy="heuristic_fallback"` y
  `similar_incident_ids=()`.
- No añade la nota «Lectura semántica:».

## Veredicto

Modelo Pydantic privado `_TriageVerdict`:

```python
class _TriageVerdict(BaseModel):
    severity: str
    component: str
    impact_kind: Literal["availability", "shared_performance", "none"]
    notes: list[str] = []
```

Validación y derivación (FR-022, FR-024):

1. `severity` ∈ `P0..P3`; `component` normalizado con `normalize_component` ∈
   `COMPONENT_CATALOG`; `impact_kind` en el enum; `notes` ≤ 3 cadenas.
2. Cualquier fallo descarta el veredicto completo.
3. `recommended_team = TEAM_BY_COMPONENT[component]`.
4. `duplicate_group_key = group_key_for_impact(component, impact_kind)`.
5. `action = decide_action(final_severity, component, extract_signals(raw_text))`.
6. `final_severity` = la más crítica entre el veredicto y la línea base (P0 > P1 > P2 > P3).
7. `analysis = build_analysis(...) + ["Lectura semántica: …"]` (≤160 caracteres, sin ids ni
   texto de otros incidentes; última nota).
8. `similar_incident_ids` = ids del contexto entregado al modelo, en orden de similitud, tope
   3; `()` si el contexto está vacío o falló.
9. `strategy = "langgraph_agent"`.

## Garantías

| Garantía | Norma |
|---|---|
| Nunca lanza por la parte de IA. | Art. 6.2, RNF-008 |
| No decide duplicados, SLA, estados ni fechas. | Art. 1.11, FR-025 |
| No rebaja una severidad crítica. | Art. 1.4, FR-022, E38 |
| Proyecta sobre el vocabulario cerrado del dominio. | Art. 6.3 |
| Seguro para concurrencia; sin estado por solicitud. | RNF-015 |
| Logs sin títulos, `raw_text`, snippets, veredicto ni claves. | Art. 6.6, RNF-010 |

## Errores internos

| Situación | Efecto |
|---|---|
| Almacén de contexto caído o lento | `context=()`, se sigue con el modelo; `strategy="langgraph_agent"` si el veredicto es válido (E33). |
| Proveedor caído, lento o veredicto inválido | `strategy="heuristic_fallback"`, resultado de la línea base (E28–E30). |
| `api_key` vacía sin proveedor inyectado | Respaldo, sin conexión de red (E32). |
| Contexto sin coincidencias | `similar_incident_ids=()`, resultado del agente (E26). |
