# Plan de implementación: Agentes LangGraph con respaldo determinista (H005)

**Rama**: `main` (el trabajo vive hoy en `main`; `specs/007-langgraph-agents` es el directorio de la feature)

**Fecha**: 2026-11-30 | **Spec**: [spec.md](spec.md) | **ADR**: [ADR-007](../../docs/adr/007-agente-triaje-langgraph-con-fallback.md)

**Entrada**: `specs/007-langgraph-agents/spec.md` (Parte I ya implementada; **esta entrega es la
Parte II**, E19–E39) y el encargo del 2026-11-30 para el hito H005.

**Autoridad**: subordinado a `.specify/memory/constitution.md` (4.0.0), a `docs/constitution.md`,
a ADR-005 y a ADR-007. Si este plan contradice la Constitución, prevalece la Constitución. Las
fronteras siguen la skill `hexagonal-architecture`.

## Resumen

H005 pone un **clasificador con IA detrás de un puerto** y deja el motor de reglas como línea
base y respaldo obligatorio. La Parte II añade:

1. `TriageClassifierPort` en `src/application/ports.py`.
2. `RuleBasedTriageClassifier` en `src/domain/triage_rules.py` (envoltura sin estado del
   pipeline actual, que satisface el puerto por tipado estructural).
3. `LangGraphTriageAgent` en `src/adapters/outbound/langgraph_triage_agent.py`, un grafo
   `StateGraph` con tres nodos: recuperar incidentes parecidos como contexto, razonar el
   veredicto con un LLM y caer a las reglas ante cualquier fallo.
4. Composición por entorno en `factory.create_incident_service()`: agente solo con
   `postgresql://…` y `GEMINI_API_KEY` no vacía; en otro caso, reglas.
5. Contrato de **triaje** aditivo: `strategy` y `similar_incident_ids`. El contrato de
   **creación no cambia**.
6. Ruta alias `POST /api/v1/incidents/triage` y alias de componente
   `payments-gateway → payment-gateway` (FR-027, FR-028).
7. Suite BDD 100 % offline `tests/test_spec_007_langgraph_triage.py` (E19–E39), con dobles
   en memoria del puerto semántico y del proveedor de veredicto.

La Parte I (verificación de duplicados) ya está implementada y probada en
`tests/test_spec_007_langgraph_duplicates.py`; este plan no la reabre.

## Ajustes al encargo inicial (trazabilidad)

El encargo del 2026-11-30 resume el hito, pero algunas variantes chocan con la Constitución,
con ADR-007 o con la spec 007 ya aceptada. El plan adopta la variante normativa y lo registra:

| Punto del encargo | Decisión del plan | Motivo |
|---|---|---|
| `TriageClassifierPort.classify(incident_id, raw_text)` | `classify_incident(report: IncidentReport) -> TriageResult` | Art. 3.2: el puerto «recibe un reporte y su instante». `IncidentReport` ya lleva `incident_id`, `raw_text` y `created_at`; ampliar el puerto a dos argumentos obligaría a un cambio de firma para el instante (FR-015). |
| `RuleBasedTriageClassifier` en `adapters/outbound` | En `src/domain/triage_rules.py` | Art. 1.13 y 3.2 + ADR-007 §3: el clasificador de reglas es dominio puro y satisface el puerto por tipado estructural. No usa IA ni E/S; ponerlo en outbound lo alejaría de su oráculo. |
| Nodos `reason_triage` / `fallback_rule_based` | `classify_with_llm` / `fallback_rules` | FR-019 y la spec 007 fijan los nombres; los roles son los mismos. |
| Publicar `strategy`/`similar_incident_ids` en la **creación** (`triage_strategy`) | La creación **no** publica esos campos | Clarifications 2026-11-30, FR-025 y E25/E34: el contrato de creación de Semana 2/3 no cambia. Publicarlo exige enmendar la spec 007 y reescribir E25/E34 antes de implementar (F1, Art. 5.6). |
| Agente con `GEMINI_API_KEY`, aunque el almacén sea SQLite | Agente solo con `postgresql://…` **y** clave | FR-026 y ADR-007 §3: el contexto requiere el índice vectorial. Con SQLite + clave se compone la línea base (`strategy="heuristic"`), E31. |
| `tests/test_spec_005_triage_agent.py`, 5 escenarios | `tests/test_spec_007_langgraph_triage.py`, E19–E39 (5 historias) | Trazabilidad de la spec 007 y `AGENTS.md`. «5» son las historias de usuario; cada una aporta varios escenarios. El número 005 ya está ocupado por el canal MCP. |
| `strategy: str` | `TriageStrategy = Literal[...]` | Art. 6.3: vocabulario cerrado. Es compatible con `str` en construcción y serialización. |

## Contexto técnico

**Lenguaje/Versión**: Python ≥ 3.10. El venv local usa CPython 3.10.0; la imagen usa
`python:3.12-slim`. Se mantiene `from __future__ import annotations` en los módulos nuevos.

**Dependencias principales** (ya en `pyproject.toml` y `uv.lock`, sin altas):

- `langgraph >= 1.2.24` (`StateGraph`, `START`, `END`, `add_conditional_edges`);
- `langchain-google-genai >= 4.4.3` (`ChatGoogleGenerativeAI.with_structured_output`);
- `pydantic >= 2.14.4` (solo esquema privado del veredicto, desviación D-G6);
- `pgvector >= 0.5.1` (contexto; adaptador ya existente);
- en desarrollo: `pytest>=9.1,<9.2`, `httpx`, `ruff`.

**Almacenamiento**: SQLite (por defecto) o PostgreSQL. El agente solo se compone con
PostgreSQL + `pgvector` + clave; el motor de reglas funciona con ambos y sin credenciales.
No hay cambios de esquema ni de SQL en esta entrega.

**Pruebas**: pytest con `TestClient` (FastAPI), `CliRunner` (Typer) y `call_tool` del SDK MCP.
Dobles: `InMemorySemanticSearch`/`FakeEmbeddings` (spec 006), un `FakeVerdictProvider`
determinista y un almacén que falla o tarda. Sin red, sin Docker y sin credenciales.

**Plataforma objetivo**: desarrollo en Windows (PowerShell, `-X utf8`) y runtime Linux en
contenedores. Servicio web + CLI + MCP sobre un núcleo hexagonal (un solo proyecto).

**Objetivos de rendimiento**:

- contexto ≤ 2 s (`context_timeout_seconds`);
- modelo ≤ 8 s (`llm_timeout_seconds`);
- total ≤ 10 s por reporte; p95 del tiempo añadido ≤ 3 s en operación normal (RNF-009);
- una sola llamada al modelo por reporte; sin caché (fuera de alcance).

**Restricciones**:

- `src/domain/` y `src/application/` no importan `langgraph`, `langchain_*`, `pydantic` ni
  `pgvector` (Art. 1.2, T4);
- ningún registro incluye títulos, `raw_text`, snippets, veredicto, clave de API ni
  `DATABASE_URL` (RNF-010, Art. 6.6);
- el agente nunca lanza por la parte de IA; el respaldo devuelve el resultado de reglas sin
  modificarlo (Art. 6.2, FR-023);
- el agente nunca decide duplicados, estado, fechas ni SLA (Art. 1.11, FR-025);
- el contrato de creación no cambia; el de triaje solo crece de forma aditiva.

**Escala y alcance**:

- 1 método de puerto, 1 módulo de adaptador nuevo, 1 función de fábrica nueva;
- cambios aditivos en `models.py`, `triage_rules.py`, `services.py`, `schemas.py`,
  `app.py`, `factory.py` y `mcp_server.py`;
- 21 escenarios BDD (E19–E39) + 6 pruebas de requisito;
- 0 tablas, 0 migraciones, 0 dependencias nuevas.

## Constitution Check

*GATE: debe pasar antes de la Fase 0 y se revisa después de la Fase 1.*

| # | Norma | Evaluación del diseño | Antes | Después de Fase 1 |
|---|---|---|---|---|
| G1 | 1.1 Fuente única | Severidades, equipos, componentes, claves y redacción del análisis se leen de `src/domain/`; el agente solo propone y se valida contra esos conjuntos. | ✅ | ✅ |
| G2 | 1.2 Pureza | `src/domain/` solo gana dataclasses, constantes y funciones puras; ningún import nuevo prohibido. | ✅ | ✅ |
| G3 | 1.3 Determinismo | La línea base sigue determinista. El no determinismo del agente queda confinado al adaptador y a la composición; nunca toca SLA, calendario, estados ni clave de duplicados. | ✅ | ✅ |
| G4 | 1.4 Severidad por impacto | El prompt pide impacto, no urgencia; las trampas léxicas siguen saliendo como «Nota léxica:» y el suelo de criticidad impide rebajar P0/P1 (FR-022, E22/E38). | ✅ | ✅ |
| G5 | 1.5 Pipeline invariante | `classify_incident_batch` y sus umbrales no se tocan; `RuleBasedTriageClassifier` solo envuelve `classify_incident`. | ✅ | ✅ |
| G6 | 1.9 Equipos | `TEAM_BY_COMPONENT` se publica desde el dominio; el agente no elige equipo. | ✅ | ✅ |
| G7 | 1.11 Duplicados | La clave se deriva en el dominio (`group_key_for_impact`); el agente no toca `duplicate_of`, `is_duplicate`, estados ni SLA. | ✅ | ✅ |
| G8 | 1.13 Línea base | El clasificador de reglas sigue disponible sin red y es el respaldo obligatorio; los oráculos no cambian. | ✅ | ✅ |
| G9 | 2.1 / 2.6 Dirección | `agent → application.ports + domain`; `application → domain`; los canales solo consumen `IncidentService`. | ✅ | ✅ |
| G10 | 2.3 Aplicación sin E/S | El puerto es un `Protocol` mínimo y el servicio no conoce proveedor, modelo, prompt ni red. | ✅ | ✅ |
| G11 | 2.7 Paridad de canales | Los tres canales comparten `IncidentService`, el mismo clasificador y `to_contract`; la paridad es por construcción (E34). | ✅ | ✅ |
| G12 | 3.2 Catálogo de puertos | El puerto recibe un reporte con su instante y devuelve `TriageResult`; el clasificador de reglas lo satisface estructuralmente. | ✅ | ✅ |
| G13 | 3.3 Puerto sin motor | No expone SQL, DSN, modelo ni prompt; los fallos de IA se quedan en el adaptador. | ✅ | ✅ |
| G14 | 3.4 / 3.6 Dobles | Los casos de uso se prueban con dobles en memoria, sin abrir base ni red. | ✅ | ✅ |
| G15 | 4.2 Ruff + AST | Los `ruff.toml` ya vetan `langgraph`/`langchain` en dominio y aplicación; se actualiza `test_arquitectura.py` para el nuevo adaptador y para el campo `similar_incident_ids`. | ⚠️ Test a ajustar | ✅ tras Fase A |
| G16 | 5.1–5.3 BDD | La spec está escrita antes del código; cada E19–E39 tendrá su `test_bdd_*` y la suite obligatoria. | ✅ | ✅ |
| G17 | 5.5 Oráculos | `_run_demo()` y la auditoría no cambian; se ejecutan en cada fase de dominio. | ✅ | ✅ |
| G18 | 5.6 No debilitar pruebas | `test_rnf001_dominio_intacto` se **adapta** a la spec 007 Parte II (prohíbe implementaciones semánticas, no el nombre del campo); no se relaja ninguna clasificación. | ⚠️ Requiere justificación | ✅ documentado en research §R2 |
| G19 | 6.1–6.3 IA tras puerto | El agente vive en outbound, implementa el puerto y proyecta el veredicto sobre el vocabulario cerrado; una salida inválida se descarta completa. | ✅ | ✅ |
| G20 | 6.4 Composición | Solo la fábrica/raíz decide el clasificador; sin proveedor, reglas. | ✅ (D-G5) | ✅ (D-G5) |
| G21 | 6.5 Pruebas offline | Toda la suite del agente usa dobles; `pytest` no llama a ningún proveedor. | ✅ | ✅ |
| G22 | 6.6 Privacidad | El log del agente lleva identificador/rótulo, estrategia, número de contexto, duración y tipo de excepción. | ✅ | ✅ |
| G23 | T2 / T4 / T5 | `pydantic` en outbound es D-G6; `langgraph`/`langchain` en outbound es T4; las dependencias siguen sin el ADR de stack (D-G7). | ❌ Gobernanza (D-G6/D-G7) | ❌ Gobernanza registrada |
| G24 | 2.5 / 2.8 / III.5 / F3 | El módulo MCP sigue en `mcp_server.py` (desviación heredada); la fábrica lee entorno (D-G5); la ruta alias no está en F3 (D-G8). | ❌ Gobernanza | ❌ Gobernanza registrada |
| G25 | F4(f) ADR/spec/docs | ADR-007 está «Propuesto»; D-G1–D-G8 siguen abiertas. | ❌ F4(f) sigue sin cumplirse, ahora solo por D-G1–D-G7 (ADR de stack). ADR-007 quedó `Aceptado` el 2026-11-30. | ❌ F4(f) no se cumple |
| G26 | ADR-005 | No se toca el predicado de activos, el índice parcial, el SLA ni los estados. | ✅ | ✅ |

**Resultado**: el **diseño** cumple los Principios I–VI y las restricciones T1–T7. G23–G25 son
incumplimientos **de gobernanza documental**, ya registrados en `AGENTS.md` y en la spec 007 y
aceptados por decisión del usuario (D-G1–D-G8). No bloquean la planificación; sí impiden
declarar F4(f). La implementación no agrava ninguna desviación: las dos nuevas (Pydantic en un
segundo adaptador y la ruta alias) están cubiertas por D-G6 y D-G8.

## Estructura del proyecto

### Documentación (esta feature)

```text
specs/007-langgraph-agents/
├── spec.md                         # /speckit.specify + clarify (Partes I y II)
├── plan.md                         # este archivo
├── research.md                     # Fase 0 (R1–R12)
├── data-model.md                   # Fase 1: resultado, veredicto, estado del grafo
├── quickstart.md                   # Fase 1: validación offline y manual
├── contracts/
│   ├── triage-classifier-port.md   # Protocol y conformidad
│   ├── langgraph-triage-agent.md   # grafo, estado, veredicto, respaldo
│   ├── http-triage.openapi.yaml    # /v1/triage y su alias
│   ├── cli-triage.md               # cuerpo JSON de `cli triage --format json`
│   └── mcp-triage-incident.md      # herramienta MCP y docstring
├── checklists/requirements.md      # ya existe
└── tasks.md                        # /speckit.tasks (no lo crea este comando)
```

### Código fuente (raíz del repositorio)

```text
src/
├── domain/
│   ├── models.py                   # + TriageStrategy; TriageResult.strategy / similar_incident_ids
│   └── triage_rules.py             # + COMPONENT_CATALOG, TEAM_BY_COMPONENT, COMPONENT_ALIASES,
│                                   #   normalize_component, group_key_for_impact, build_analysis,
│                                   #   RuleBasedTriageClassifier
├── application/
│   ├── ports.py                    # + TriageClassifierPort
│   └── services.py                 # + triage_classifier; triage_incident/create_incident por el puerto;
│                                   #   to_contract publica strategy y similar_incident_ids;
│                                   #   normaliza el filtro de componente
├── adapters/
│   ├── inbound/
│   │   ├── api/schemas.py          # TriageResultOut + strategy / similar_incident_ids
│   │   ├── api/app.py              # + POST /api/v1/incidents/triage (alias exacto)
│   │   ├── cli.py                  # sin lógica nueva: hereda de to_contract; JSON con los campos
│   │   └── mcp_server.py           # docstrings de triage_incident/create_incident actualizados
│   └── outbound/
│       ├── langgraph_triage_agent.py   # NUEVO: LangGraphTriageAgent + _TriageVerdict
│       └── factory.py                  # + create_triage_classifier; lo inyecta en el servicio
├── main.py                         # sin cambio de firma; delega en la fábrica
tests/
├── test_spec_007_langgraph_triage.py   # NUEVO: E19–E39 + requisitos sin escenario
├── test_arquitectura.py                # + agente en pydantic_allowed; ajuste de RNF-001
└── doubles.py                          # + FakeVerdictProvider y almacén contador si hace falta
```

**Decisión de estructura**: un solo proyecto con la topología hexagonal vigente. El único
módulo de `src/` nuevo es el adaptador de salida con IA. No se crean paquetes de canal
(la desviación de `mcp_server.py` sigue igual) ni se toca la persistencia.

## Fases de implementación (insumo de `/speckit.tasks`)

| Fase | Contenido | Verificación de salida |
|---|---|---|
| **A — Dominio aditivo** | `TriageStrategy`; campos de `TriageResult`; `COMPONENT_CATALOG`, `TEAM_BY_COMPONENT` derivados de la tabla de rutas, `COMPONENT_ALIASES`, `normalize_component`, `group_key_for_impact`, `build_analysis` (con `correlation_notes` keyword-only para conservar la salida); `RuleBasedTriageClassifier`; `_build_result` delega en `build_analysis`. Ajuste justificado de `test_rnf001_dominio_intacto`. | `ruff`, `pytest` de dominio, `-m src.sla_calculator`, `-m src.triage_rules` con salida idéntica. |
| **B — Aplicación** | `TriageClassifierPort`; `IncidentService.__init__(..., triage_classifier=None)`; `triage_incident` usa `classify_incident_batch` con la línea base y reporte por reporte con otro clasificador; `create_incident` clasifica por el puerto; `to_contract` añade los dos campos; filtro de componente normalizado. | Pruebas de servicio y proyección; creación byte a byte igual. |
| **C — Adaptador y composición** | `langgraph_triage_agent.py` (estado, tres nodos, aristas condicionales, validación, suelo de criticidad, prompt con reporte y contexto delimitados (RNF-013), timeout, log, sin estado por solicitud (RNF-015)); `factory.create_triage_classifier`; `create_incident_service` lo inyecta; `main.build_service` conserva su firma. | Import perezoso comprobado; E31/E32/E17/E18 con subproceso. |
| **D — Canales** | `TriageResultOut` con los campos; ruta alias; docstrings MCP; sin cambios en creación ni en la tabla humana del CLI. | Paridad REST/CLI/MCP (E34) y contrato de creación intacto (E25). |
| **E — BDD offline** | `tests/test_spec_007_langgraph_triage.py`: E19–E39 + `test_fr015_puerto_minimo`, `test_fr018_creacion_usa_clasificador`, `test_fr027_ruta_alias`, `test_fr028_alias_componente` y `test_rnf015_concurrencia`. `tests/test_arquitectura.py`: `test_rnf012_confinamiento`, `pydantic_allowed` y el ajuste de RNF-001. Revisión de RNF-011 junto a la verificación final. | `pytest -k langgraph_triage` en verde y sin red. |
| **F — Documentación** | `AGENTS.md` (mapa, comandos, desviaciones D-G1–D-G8 y F4(f)), `docs/ROADMAP.MD` ya actualizado; nota de la ruta alias y del clasificador. | Revisión documental y verificación completa (F4 a–e). |

Orden: A → B → C → D → E → F. A y B comparten contrato; C depende de A/B. D y E pueden
prepararse en paralelo tras C. La Fase F no cambia comportamiento.

## Verificación

```bash
uv run ruff check src/
uv run python -X utf8 -m pytest -v
uv run python -X utf8 -m pytest -v -k langgraph_triage
uv run python -X utf8 -m src.sla_calculator
uv run python -X utf8 -m src.triage_rules
uv run python -X utf8 -m src.adapters.inbound.cli triage --raw-text "La pasarela de pagos está caída" --format json
```

- La suite completa incluye la Parte I (`test_spec_007_langgraph_duplicates.py`), que no debe
  cambiar.
- No hay cambio de esquema, pero se ejecuta `pytest -m postgres` cuando haya base de pruebas
  para descartar regresiones de la Parte I (Constitución 3.6).
- `pytest` no debe abrir red: se comprueba con dobles y con un subproceso que verifica que
  SQLite/sin clave no importa `langgraph`, `langchain_*` ni `pgvector` (RNF-012).

## Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| El modelo rebaja una severidad crítica | Suelo de criticidad P0 > P1 > P2 > P3 (FR-022, E38). |
| Una excepción o lentitud del proveedor deja el reporte sin clasificar | Timeout en hilo + nodo `fallback_rules`; el canal nunca ve el error (E28/E29). |
| El contexto agota el presupuesto de latencia | Hilo acotado a 2 s; si falla o vence, contexto vacío y se sigue con el modelo (E33). |
| El agente inventa un componente, severidad o id | Validación contra `COMPONENT_CATALOG`, `SEVERITY_ORDER` y el contexto recuperado; el veredicto inválido se descarta completo (E30). |
| El alias `payments-gateway` se publica o se almacena | Normalización en dominio; el alias solo se acepta como entrada (E20). |
| El lote pierde la correlación intra-lote con el agente | Decisión explícita (FR-017): con agente, cada reporte se clasifica por separado y `duplicate_type="none"`, `merge=false`; la línea base conserva la correlación (E35/E36). |
| Cambios aditivos rompen pruebas de Semana 2/3 | Solo se añaden claves al contrato de triaje y campos con valor por defecto; la creación no cambia. Se ajusta únicamente la aserción de RNF-001 que prohíbe la palabra «similar». |
| El adaptador importa `langgraph` en procesos SQLite | Import perezoso en la fábrica y en el verificador por defecto; prueba en subproceso (E31). |
| Logs filtran texto de incidentes | Solo identificador/rótulo, estrategia, conteos, duración y tipo de excepción. |

## Seguimiento de complejidad

| Violación | Por qué se necesita | Alternativa más simple descartada |
|---|---|---|
| `pydantic` en `src/adapters/outbound/` (D-G6) | `with_structured_output` exige un esquema; es privado del adaptador y no cruza el puerto. | Dict/JSON a mano: más frágil ante el SDK y sin validación de tipos. |
| `langgraph`/`langchain` sin ADR de stack (D-G7) | Dependencias ya adoptadas por la Parte I; la Parte II las reutiliza. | Reescribir la Parte I: fuera de alcance. |
| Fábrica leyendo el entorno (D-G5) | Ya ocurre en la Parte I; la Parte II solo añade una rama. | Mover la composición a `main.py`: cambio mayor que debe hacer el ADR de stack. |
| Ruta alias `POST /api/v1/incidents/triage` (D-G8) | Pedida por el usuario para clientes que ya usan el prefijo `/api/v1`. | Una sola ruta: rompe a esos clientes. |
| `build_analysis` con `correlation_notes` keyword-only (además de la firma de FR-016) | Conserva la salida actual del lote sin duplicar la redacción en el adaptador. | Duplicar la redacción en el agente: viola Art. 1.1. |
| Publicar la estrategia solo en triaje | Evita romper los contratos de creación de Semana 2/3 (FR-025, E25/E34). | Publicarla en creación: exige enmendar la spec antes (F1, Art. 5.6). |
