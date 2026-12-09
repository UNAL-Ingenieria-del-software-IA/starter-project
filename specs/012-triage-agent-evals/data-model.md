# Modelo de datos (Fase 1): Evaluación MLflow del agente de triaje

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **Contratos**: [contracts/](contracts/)

Todas las entidades son datos de evaluación en `evals/`. Ninguna entra en `src/` ni en una
tabla.

---

## 1. Caso etiquetado (`evals/datasets/triage_golden.json`)

Es una lista JSON de exactamente 10 objetos. Su esquema formal está en
[contracts/triage-golden-dataset.md](contracts/triage-golden-dataset.md).

| Campo | Tipo | Regla |
|---|---|---|
| `case_id` | texto | `TRIAGE-01`…`TRIAGE-10`, único |
| `category` | texto | no vacío: `canonical`, `lexical_trap`, `business_language_security`, `paraphrase_no_signal`, `recurrence_history` o `catalog_edge` |
| `inputs.incident_id` | texto | `source_incident_id` si existe; si no, el `case_id` (R1) |
| `inputs.raw_text` | texto | no vacío; restricciones léxicas de §3 |
| `inputs.source_incident_id` | texto o `null` | uno de `INC-1001`…`INC-1010` o `null` |
| `expectations.severity` | texto | ∈ `get_args(SeverityLevel)` |
| `expectations.recommended_team` | texto | ∈ `get_args(TeamName)` |
| `expectations.expected_agent_strategy` | texto | exactamente `langgraph_agent` |
| `expectations.notes` | texto | origen (semana y caso) y por qué está en el dataset |

**Reglas de conjunto** (FR-002):

- hay 10 casos, sin `case_id` repetidos;
- aparecen las cuatro severidades y los cuatro equipos;
- llaves exactas en `inputs` y en `expectations`, sin faltantes ni sobrantes.

Al cargarse, cada caso se transforma en `{"inputs": inputs, "expectations": {...,
"case_id", "category"}}`, la forma que espera `mlflow.genai.evaluate`.

**Invariante del dominio** (E1b): para TRIAGE-01…07,
`RuleBasedTriageClassifier().classify_incident(IncidentReport(source, raw_text))` produce
exactamente la severidad y el equipo etiquetados. Se verificó el 2026-12-09.

## 2. Valores esperados por caso

| Caso | `inputs.incident_id` | `source_incident_id` | `category` | Severidad | Equipo |
|---|---|---|---|---|---|
| TRIAGE-01 | `INC-1001` | `INC-1001` | `canonical` | P0 | Backend-Core |
| TRIAGE-02 | `INC-1002` | `INC-1002` | `lexical_trap` | P2 | Security-IAM |
| TRIAGE-03 | `INC-1003` | `INC-1003` | `canonical` | P2 | Backend-Core |
| TRIAGE-04 | `INC-1004` | `INC-1004` | `canonical` | P3 | Backend-Core |
| TRIAGE-05 | `INC-1005` | `INC-1005` | `canonical` | P1 | Data-DBA |
| TRIAGE-06 | `INC-1007` | `INC-1007` | `business_language_security` | P0 | Security-IAM |
| TRIAGE-07 | `INC-1010` | `INC-1010` | `canonical` | P3 | Platform-SRE |
| TRIAGE-08 | `TRIAGE-08` | `null` | `paraphrase_no_signal` | P0 | Backend-Core |
| TRIAGE-09 | `TRIAGE-09` | `null` | `recurrence_history` | P0 | Backend-Core |
| TRIAGE-10 | `TRIAGE-10` | `null` | `catalog_edge` | P1 | Platform-SRE |

Cobertura: P0 ×4, P1 ×2, P2 ×2, P3 ×2. Backend-Core ×5, Security-IAM ×2, Data-DBA ×1,
Platform-SRE ×2.

## 3. Textos

- **TRIAGE-01…07**: el texto literal del `raw_text` de su origen en
  `data/sample_incidents.json`. TRIAGE-02 contiene «hoy mismo». TRIAGE-06 (`INC-1007`) no
  contiene «urgente» ni «502».
- **TRIAGE-08…10**: borradores para revisión humana (R12). No contienen «502» ni
  «urgente».

| Caso | Borrador |
|---|---|
| TRIAGE-08 | Desde hace 20 minutos ningún usuario logra finalizar compras con tarjeta en el checkout: el paso de facturación se queda cargando y termina en "no pudimos procesar tu pago". Pasa en todas las tiendas. |
| TRIAGE-09 | Sigue fallando el cobro en el carrito de la tienda retail: los clientes llegan al checkout y el pago con tarjeta se rechaza con el mismo síntoma de esta mañana. Nadie ha podido pagar en la última media hora. |
| TRIAGE-10 | El controlador Ingress de Kubernetes en producción presenta timeouts frecuentes: cerca del 35 % de las peticiones hacia los microservicios internos expiran desde el último despliegue. |

## 4. Respuesta de triaje (salida de `predict_fn`)

Es el contrato público de triaje (`to_contract`) más dos campos de evaluación. Ver
[contracts/predict-output.md](contracts/predict-output.md).

| Campo | Origen |
|---|---|
| `severity`, `component`, `recommended_team`, `action`, `duplicate_type`, `duplicate_group_key`, `merge`, `analysis`, `similar_incident_ids` | `to_contract(result)`, sin cambios |
| `strategy` | `to_contract(result)`; en la línea base se reetiqueta a `heuristic_baseline` (R3) |
| `rationale` | `"\n".join(analysis)` (R4) |
| `source_incident_id` | copia de `inputs.source_incident_id` |

Estrategias posibles: `heuristic_baseline` (línea base), `langgraph_agent` (respondió el
agente) y `heuristic_fallback` (respaldo dentro del agente).

## 5. Calificación (`mlflow.entities.Feedback`)

| Medida | `value` | `rationale` (español) |
|---|---|---|
| `severity_exact_match` | `yes`/`no` | esperada y obtenida; si difieren, `subestimada` o `sobreestimada` según `SEVERITY_ORDER` |
| `team_exact_match` | `yes`/`no` | esperado y obtenido |
| `domain_contract_and_strategy` | `yes`/`no` | primer defecto: literal inválido (campo y valor), «línea base heurística» o «degradación silenciosa al respaldo» |
| `triage_rationale_quality` | `yes`/`no` | razonamiento del juez, generado antes del veredicto |

## 6. Corrida

| Parámetro MLflow | Línea base | Agente |
|---|---|---|
| `classifier` | `RuleBasedTriageClassifier` | `LangGraphTriageAgent` |
| `dataset` | `triage_golden.json` | igual |
| `dataset_sha256` | hash del dataset (R8) | igual |
| `num_cases` | `10` | `10` |
| `chat_model` | `none` | `GEMINI_MODEL` o el valor por defecto del agente |
| `embedding_model` | `none` | `GEMINI_EMBEDDING_MODEL` o el valor por defecto del almacén |
| `context_min_similarity` | `none` | `0.45` |
| `context_limit` | `none` | `3` |
| `judge_model` | modelo, `skipped` o `disabled` | igual |
| `judge_human_agreement` | porcentaje o `none` | igual |

Métricas: `<medida>/mean` para cada scorer, más `answered_by_agent`,
`answered_by_fallback` y `answered_by_baseline` (R6).

## 7. Registro de auditoría humana (`evals/datasets/triage_judge_audit.json`)

Es opcional; el repositorio se entrega sin él (R8). Esquema en
[contracts/judge-audit-record.md](contracts/judge-audit-record.md).

| Campo | Tipo | Regla |
|---|---|---|
| `audited_at` | fecha ISO `YYYY-MM-DD` | — |
| `auditor_role` | texto | rol, nunca un nombre |
| `judge_model` | texto | modelo auditado, sin el prefijo `gemini:/` |
| `dataset_sha256` | texto | 64 caracteres hexadecimales |
| `ratings` | entero | ≥ 10 |
| `agreements` | entero | 0 ≤ `agreements` ≤ `ratings` |

**Estados**:

| Estado | Cuándo | Efecto |
|---|---|---|
| `none` | falta el archivo | juez informativo |
| `stale` | el modelo o el hash no coinciden con los vigentes | juez informativo |
| `invalid` | el esquema no se cumple | aviso en stderr y juez informativo; nunca aborta |
| `current` | modelo y hash vigentes | publica `agreements / ratings` en porcentaje y la fecha. Si queda por debajo del 80 %, la fila añade «bajo el umbral: recalibrar» (SC-006) |
