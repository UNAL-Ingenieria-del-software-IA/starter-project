# Modelo de datos: Agentes LangGraph con respaldo determinista (H005)

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **Fecha**: 2026-11-30

Esta entrega no crea tablas ni migraciones. Los «datos» son los tipos de dominio, el
veredicto privado del adaptador y el estado efímero del grafo. Todo lo que se publica sigue
saliendo de `IncidentService`.

---

## 1. `TriageResult` (dominio, `src/domain/models.py`)

Resultado estructurado del clasificador; es el único vocabulario que el agente puede
expresar. Los campos nuevos van al final y con valor por defecto.

| Campo | Tipo | Defecto | Regla |
|---|---|---|---|
| `incident_id` | `str` | — | Rótulo `R1..Rn` en triaje; `INC-…` en creación. No se publica. |
| `severity` | `SeverityLevel` | — | `P0`, `P1`, `P2`, `P3`. |
| `component` | `str` | — | Nombre canónico de `COMPONENT_CATALOG`; nunca el alias. |
| `rationale` | `str` | — | Explicación interna; no se publica. |
| `consistency_ratio` | `float` | `1.0` | Compatibilidad H001; no se publica. |
| `recommended_team` | `Optional[TeamName]` | `None` | Equipo de `TEAM_BY_COMPONENT` (Art. 1.9). |
| `duplicate_group_key` | `Optional[str]` | `None` | Forma canónica del Art. 1.11. |
| `duplicate_type` | `DuplicateType` | `"none"` | Con agente y sin lote, siempre `none`. |
| `merge` | `bool` | `False` | Con agente y sin lote, siempre `False`. |
| `action` | `TriageAction` | `"manual_review"` | `decide_action(...)` del dominio. |
| `analysis` | `Tuple[str, ...]` | `()` | Lista numerada; última nota semántica si decidió el agente. |
| **`strategy`** | **`TriageStrategy`** | **`"heuristic"`** | `heuristic`, `langgraph_agent` o `heuristic_fallback`. |
| **`similar_incident_ids`** | **`Tuple[str, ...]`** | **`()`** | 0–3 ids del contexto entregado al modelo; `()` sin agente o con respaldo. |

`TriageStrategy = Literal["heuristic", "langgraph_agent", "heuristic_fallback"]`.

### Transiciones de `strategy`

```text
sin agente compuesto ───────────────────────────────→ heuristic
agente compuesto + veredicto válido ────────────────→ langgraph_agent
agente compuesto + excepción/plazo/inválido/clave
vacía ──────────────────────────────────────────────→ heuristic_fallback
```

- `heuristic` es la línea base; también es el valor por defecto para construcciones antiguas.
- `langgraph_agent` solo si el veredicto se validó y se proyectó.
- `heuristic_fallback` conserva **todos** los campos de la línea base y fuerza
  `similar_incident_ids=()`.

### Proyección pública

`to_contract(result)` añade, después de `analysis`:

```json
"strategy": "langgraph_agent",
"similar_incident_ids": ["INC-2001", "INC-1998"]
```

`creation_to_contract`, `summary_to_contract`, `sla_audit_to_contract` y
`similar_incidents_to_contract` **no** publican los campos nuevos.

---

## 2. `IncidentReport` (dominio, existente)

| Campo | Tipo | Regla |
|---|---|---|
| `incident_id` | `str` | Etiqueta del reporte; `R1..Rn` en triaje, `INC-…` en creación. |
| `raw_text` | `str` | Validado no vacío por el servicio antes de clasificar. |
| `created_at` | `Optional[datetime]` | Normalizado a Bogotá por el servicio. |

Es la entrada única de `TriageClassifierPort.classify_incident(report)`.

---

## 3. `TriageClassifierPort` (aplicación, `src/application/ports.py`)

| Método | Entrada | Salida | Contrato |
|---|---|---|---|
| `classify_incident` | `IncidentReport` | `TriageResult` | Nunca lanza por la parte de IA; el respaldo está dentro de la implementación con IA. |

Implementaciones:

| Implementación | Capa | `strategy` | Estado |
|---|---|---|---|
| `RuleBasedTriageClassifier` | dominio | `heuristic` | Sin estado; envuelve `classify_incident`. |
| `LangGraphTriageAgent` | `adapters/outbound` | `langgraph_agent` / `heuristic_fallback` | Grafo compilado una vez; sin estado por solicitud. |

---

## 4. Veredicto del modelo (privado, `_TriageVerdict`)

Modelo Pydantic v2 privado del adaptador (D-G6). No cruza el puerto ni se publica.

| Campo | Tipo | Validación |
|---|---|---|
| `severity` | `str` | Debe estar en `SEVERITY_ORDER`; si no, se descarta el veredicto completo. |
| `component` | `str` | Se normaliza con `normalize_component`; debe existir en `COMPONENT_CATALOG`. |
| `impact_kind` | `Literal["availability", "shared_performance", "none"]` | Cualquier otro valor descarta el veredicto. |
| `notes` | `List[str]` | Como máximo 3; alimentan la nota «Lectura semántica:», que se recorta a 160 caracteres y no incluye ids ni texto de otros incidentes. |

El veredicto **no declara ids**: `TriageResult.similar_incident_ids` se llena con el contexto
entregado al modelo (FR-020), en orden de similitud y con tope de tres.

Derivaciones posteriores (siempre en el dominio):

| Campo del resultado | Origen |
|---|---|
| `recommended_team` | `TEAM_BY_COMPONENT[component]` |
| `duplicate_group_key` | `group_key_for_impact(component, impact_kind)` |
| `action` | `decide_action(final_severity, component, extract_signals(raw_text))` |
| `severity` final | la más crítica entre la del veredicto y la de la línea base |
| `analysis` | `build_analysis(...)` + nota semántica final |

### Mapa `impact_kind → duplicate_group_key`

| `impact_kind` | Componente | Clave |
|---|---|---|
| `availability` | distinto de `unclassified` | `<prefijo>-availability` (p. ej. `payment-availability`) |
| `availability` | `unclassified` | `None` |
| `shared_performance` | cualquiera | `database-performance-investigation` |
| `none` | cualquiera | `None` |

---

## 5. Incidente de referencia (contexto)

Tipo de aplicación ya existente: `SimilarIncidentMatch`.

| Campo | Tipo | Uso en el agente |
|---|---|---|
| `incident_id` | `str` | Traza y posible `similar_incident_ids`. |
| `title` | `str` | Contexto para el modelo. |
| `component` | `str` | Contexto. |
| `status` | `IncidentStatus` | Abierto o resuelto; ambos son referencia. |
| `similarity_score` | `float` | Orden de similitud. |
| `snippet` | `str` | Extracto de ≤160 caracteres; nunca el `raw_text` completo. |

La recuperación usa `only_open=False`, `limit=3`, `min_similarity=0.45` y excluye el propio
reporte. Un fallo del almacén produce contexto vacío; no cambia la estrategia.

---

## 6. Estado del grafo (`TriageGraphState`, efímero)

`TypedDict(total=False)` local al adaptador. No se persiste ni se publica.

| Campo | Tipo | Nodo que lo produce |
|---|---|---|
| `report` | `IncidentReport` | entrada |
| `context` | `Tuple[SimilarIncidentMatch, ...]` | `retrieve_similar_incidents` |
| `context_error` | `Optional[str]` | `retrieve_similar_incidents` (tipo de excepción) |
| `verdict` | `Any` (veredicto crudo) | `classify_with_llm` |
| `result` | `Optional[TriageResult]` | `classify_with_llm` / `fallback_rules` |
| `error` | `Optional[str]` | `classify_with_llm` (tipo de excepción) |

### Nodos y aristas

```text
START
  └─ retrieve_similar_incidents        # nunca enruta al respaldo
       └─ classify_with_llm
            ├─ result != None ────────→ END            (strategy=langgraph_agent)
            └─ result == None ────────→ fallback_rules → END
                                                        (strategy=heuristic_fallback)
```

| Nodo | Efecto |
|---|---|
| `retrieve_similar_incidents` | Consulta el puerto semántico en un hilo ≤ 2 s; cualquier fallo deja `context=()` y un `context_error` con el tipo. |
| `classify_with_llm` | Una llamada al proveedor en un hilo ≤ 8 s; valida, deriva y construye `result`; ante cualquier problema deja `result=None`. |
| `fallback_rules` | Llama a `RuleBasedTriageClassifier` y devuelve su resultado con `strategy="heuristic_fallback"` y `similar_incident_ids=()`. |

---

## 7. Composición del servicio

`IncidentService.__init__(clock, repository, id_generator=None, duplicate_detector=None, *,
semantic_store=None, triage_classifier=None)`.

| Entorno | Repositorio | `semantic_store` | `triage_classifier` | `strategy` observado |
|---|---|---|---|---|
| Default `sqlite:///:memory:` | SQLite | — | `RuleBasedTriageClassifier` | `heuristic` |
| `sqlite:///<ruta>` | SQLite | — | `RuleBasedTriageClassifier` | `heuristic` |
| `postgresql://…` sin clave | PostgreSQL | — | `RuleBasedTriageClassifier` | `heuristic` |
| `postgresql://…` + clave | PostgreSQL | pgvector | `LangGraphTriageAgent` | `langgraph_agent` o `heuristic_fallback` |

- Sin `triage_classifier`, el servicio construye `RuleBasedTriageClassifier()` y conserva el
  comportamiento actual.
- Con la línea base, `triage_incident` sigue usando `classify_incident_batch` (correlación
  intra-lote intacta). Con otro clasificador, clasifica reporte por reporte y fuerza
  `duplicate_type="none"` y `merge=False`.
- El agente no guarda estado por solicitud y compila el grafo una sola vez en el constructor,
  así que una misma instancia es segura para llamadas concurrentes (RNF-015).
- `create_incident` clasifica siempre por el puerto; el incidente guardado toma severidad,
  componente, equipo y clave del resultado del clasificador.

---

## 8. Reglas de validación y compatibilidad

- **Entrada**: lote no vacío y `raw_text` no vacío **antes** de clasificar (E39); el agente y
  el almacén tienen 0 llamadas con entrada inválida.
- **Veredicto**: se descarta completo si falta un campo, sobra un valor desconocido o el tipo
  no encaja. No hay corrección parcial.
- **Alias**: `payments-gateway` se normaliza en texto, veredicto y filtro `component`; el
  valor publicado y almacenado es `payment-gateway`.
- **Compatibilidad**: los campos nuevos tienen defecto; toda construcción posicional previa
  sigue funcionando. La creación no cambia su cuerpo. `to_output_line()` no cambia.
- **Privacidad**: el estado del grafo y el veredicto no se registran; el log solo lleva
  identificador/rótulo, estrategia, conteo de contexto, duración y tipo de excepción.
