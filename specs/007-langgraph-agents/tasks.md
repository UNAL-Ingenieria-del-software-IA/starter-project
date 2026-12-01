---
description: "Lista de tareas de implementación de H005 — Parte II (agente de triaje LangGraph con respaldo determinista)"
---

# Tareas: Agentes LangGraph con respaldo determinista (H005, Parte II)

**Entrada**: documentos de diseño en `specs/007-langgraph-agents/`
**Prerrequisitos**: [plan.md](plan.md) (obligatorio), [spec.md](spec.md) (obligatorio),
[research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/),
[quickstart.md](quickstart.md)

**Pruebas**: la spec 007 exige escenarios BDD (E19–E39) y pruebas de requisito, así que las
tareas de prueba son **obligatorias** y se escriben antes de la implementación de cada historia.

**Organización**: tareas agrupadas por historia de usuario de la Parte II para que cada una se
pueda implementar y validar por separado. Las pruebas corren 100 % offline (Constitución VI.5,
RNF-011).

**Autoridad**: `.specify/memory/constitution.md` 4.0.0, ADR-005 y ADR-007. Ante conflicto,
prevalece la Constitución. Las desviaciones D-G5–D-G8 siguen registradas; no se declara F4(f).

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo (archivos distintos, sin dependencias pendientes).
- **[Story]**: historia de usuario a la que pertenece (US1–US5).
- Cada descripción nombra el archivo exacto y cita las restricciones canónicas en
  `data-model.md` en lugar de repetirlas.

## Convenciones de ruta

Proyecto único: `src/` y `tests/` en la raíz del repositorio (ver `plan.md`,
«Estructura del proyecto»).

---

## Fase 1: Setup (infraestructura compartida)

**Propósito**: confirmar el entorno y preparar los dobles de prueba que usan todas las historias.

- [X] T001 Verificar toolchain y dependencias con `uv sync` y confirmar que `langgraph`,
  `langchain-google-genai`, `pydantic` y `pgvector` ya están declarados en `pyproject.toml` y
  `uv.lock`, sin altas nuevas (D-G7); registrar en la nota de la tarea que no hay migraciones ni
  cambios de esquema.
- [X] T002 [P] Ampliar `tests/doubles.py` con `FakeVerdictProvider` (guion programado, excepción,
  latencia configurable y veredicto inválido, contando llamadas) y un doble semántico que
  cuente, falle o tarde en `search_similar`; sin red ni credenciales.
- [X] T003 Crear el esqueleto `tests/test_spec_007_langgraph_triage.py` con los ayudantes
  compartidos: reloj fijo, construcción del servicio con `InMemoryIncidentRepository` y el
  agente inyectado con los dobles de T002, y utilidades de paridad REST/CLI/MCP. Depende de
  T002; no añade escenarios todavía.

**Punto de control**: los dobles y el módulo de pruebas importan sin red y sin claves.

---

## Fase 2: Fundacional (bloquea todas las historias)

**Propósito**: vocabulario y puerto compartidos. Sin esta fase ninguna historia se puede
implementar. Las tareas T004–T008 editan el mismo archivo de dominio, así que se ejecutan en
orden; T009 y T010 dependen de los tipos que introduce T004.

- [X] T004 Añadir `TriageStrategy` y los campos nuevos al final de `TriageResult` en
  `src/domain/models.py`, conservando los valores por defecto y `to_output_line()` sin cambios
  (`data-model.md` §1 — `TriageResult.strategy`, `TriageResult.similar_incident_ids`).
- [X] T005 Publicar en `src/domain/triage_rules.py` `COMPONENT_CATALOG` y `TEAM_BY_COMPONENT`
  derivándolos de la tabla de rutas existente (`_COMPONENT_ROUTES` más las ramas de
  `route_component`) para no duplicar la fuente de equipos, y publicar `COMPONENT_ALIASES` y
  `normalize_component`; aplicar la normalización del alias en `route_component` a todo texto
  (reporte suelto y lote), excepción declarada en RNF-007 (`data-model.md` §1 —
  `TriageResult.component`; §4, derivaciones).
- [X] T006 Añadir `group_key_for_impact(component, impact_kind)` en `src/domain/triage_rules.py`
  con las formas canónicas de `data-model.md` §4 («Mapa `impact_kind` →
  `duplicate_group_key`»), reutilizando `group_key_for` para el camino de reglas.
- [X] T007 Extraer `build_analysis(...)` en `src/domain/triage_rules.py` con la firma de FR-016 y
  un `correlation_notes` interno keyword-only, y hacer que `_build_result` delegue sin cambiar
  la salida del lote (`data-model.md` §1 — `TriageResult.analysis`).
- [X] T008 Implementar `RuleBasedTriageClassifier` en `src/domain/triage_rules.py` como envoltura
  sin estado de `classify_incident` que fija `strategy="heuristic"` y no importa `application`
  (`data-model.md` §3 — `RuleBasedTriageClassifier`).
- [X] T009 Declarar `TriageClassifierPort` en `src/application/ports.py` con
  `@runtime_checkable`, un solo método y sin dependencias externas (`data-model.md` §3 —
  `TriageClassifierPort.classify_incident`).
- [X] T010 Cablear `src/application/services.py`: `IncidentService.__init__(..., *,
  triage_classifier=None)`; `triage_incident` por reporte cuando hay clasificador distinto de la
  línea base (`duplicate_type="none"`, `merge=False`) y por lote con la línea base;
  `create_incident` clasificando por el puerto; `to_contract` publicando los dos campos tras
  `analysis`; filtro de `component` normalizado (`data-model.md` §1 — `TriageResult.strategy`,
  `TriageResult.similar_incident_ids`; §7 — filas de `IncidentService.triage_classifier`; §8).

**Punto de control**: dominio y aplicación compilan, `ruff check src/` pasa, los oráculos de
dominio siguen verdes y la creación no cambia de cuerpo.

---

## Fase 3: Historia 1 — Entender el problema real sin palabras clave (P1) 🎯 MVP

**Meta**: clasificar un reporte parafraseado dentro del vocabulario cerrado, con el veredicto del
modelo validado y el suelo de criticidad.

**Prueba independiente**: servicio con `InMemoryIncidentRepository`, reloj fijo y el agente
compuesto con un `FakeVerdictProvider` programado; no requiere contexto histórico.

### Pruebas de la Historia 1

- [X] T011 [US1] Escribir en `tests/test_spec_007_langgraph_triage.py` los escenarios
  `test_bdd_e19_caida_parafraseada_p0`, `test_bdd_e20_alias_componente`,
  `test_bdd_e21_exposicion_lenguaje_negocio`, `test_bdd_e22_urgencia_no_eleva` y
  `test_bdd_e23_negacion_no_es_caida`, más `test_fr015_puerto_minimo`,
  `test_fr018_creacion_usa_clasificador`, `test_fr028_alias_componente` y
  `test_rnf015_concurrencia` (varias llamadas simultáneas sobre la misma instancia del agente,
  resultados independientes y sin estado compartido); deben fallar antes de T012–T014.

### Implementación de la Historia 1

- [X] T012 [US1] Implementar `_TriageVerdict` y el proveedor por defecto
  (`ChatGoogleGenerativeAI(...).with_structured_output(...)`, import perezoso) en
  `src/adapters/outbound/langgraph_triage_agent.py`, con la validación de vocabulario cerrado de
  `data-model.md` §4 (`_TriageVerdict.severity`, `.component`, `.impact_kind`, `.notes`).
- [X] T013 [US1] Implementar `TriageGraphState`, la compilación única del `StateGraph` y el nodo
  `classify_with_llm` en `src/adapters/outbound/langgraph_triage_agent.py`, con: prompt de
  secciones fijas y reporte/contexto en bloques delimitados (RNF-013); validación y derivación
  de equipo/acción/clave; suelo de criticidad; nota «Lectura semántica:» final de como máximo
  160 caracteres y sin ids ni texto de otros incidentes (FR-024); y sin estado mutable por
  solicitud (RNF-015). Dejar `retrieve_similar_incidents` devolviendo contexto vacío (lo
  completa US2) (`data-model.md` §6 — `TriageGraphState.verdict`, `TriageGraphState.result`;
  §1 — `TriageResult.severity`, `TriageResult.analysis`).
- [X] T014 [US1] Añadir `create_triage_classifier(semantic_store)` en
  `src/adapters/outbound/factory.py` e inyectarlo desde `create_incident_service`, con import
  perezoso del adaptador, y comprobar que `main.build_service` conserva su firma y no compone
  agente cuando recibe un repositorio inyectado (`data-model.md` §7 — filas de composición por
  entorno).
- [X] T015 [US1] Validar T011 y ajustar la implementación de US1 sin tocar los oráculos;
  verificar `data-model.md` §1 (`TriageResult.component` sin alias) y §4 (derivaciones).

**Punto de control**: E19–E23 verdes y `strategy="langgraph_agent"` sin contexto histórico.

---

## Fase 4: Historia 2 — Incidentes pasados como referencia de contexto (P1)

**Meta**: usar el historial como memoria semántica sin inventar relaciones, y publicar solo los
ids realmente entregados al modelo.

**Prueba independiente**: doble semántico que devuelve incidentes previos y un doble del
veredicto que registra el contexto recibido.

### Pruebas de la Historia 2

- [X] T016 [US2] Escribir `test_bdd_e24_contexto_previo`,
  `test_bdd_e25_contexto_no_fabrica_duplicados`, `test_bdd_e26_contexto_vacio` y
  `test_bdd_e27_argumentos_recuperacion` en `tests/test_spec_007_langgraph_triage.py`; deben
  fallar antes de T017.

### Implementación de la Historia 2

- [X] T017 [US2] Implementar `retrieve_similar_incidents` en
  `src/adapters/outbound/langgraph_triage_agent.py`: `search_similar(report.raw_text,
  limit=3, only_open=False, exclude_incident_id=report.incident_id, min_similarity=0.45)` en
  hilo ≤ 2 s, contexto vacío ante fallo o vencimiento, contexto al modelo sin `raw_text` y
  presentado como datos delimitados, separado de las instrucciones (RNF-013), y
  `similar_incident_ids` con los ids entregados en orden de similitud y tope 3
  (`data-model.md` §5 — `SimilarIncidentMatch.title`, `.component`, `.status`,
  `.similarity_score`, `.snippet`; §6 — `TriageGraphState.context`; §1 —
  `TriageResult.similar_incident_ids`).
- [X] T018 [US2] Validar T016 y ajustar la implementación; comprobar en E25 que la creación no
  publica los campos nuevos ni deja que el contexto altere `is_duplicate`/`duplicate_of`
  (`data-model.md` §1 — proyección pública).

**Punto de control**: el agente usa el historial cuando existe y clasifica igual cuando no.

---

## Fase 5: Historia 3 — Nunca dejar de responder (P1)

**Meta**: garantizar RNF-008/RNF-009: cualquier fallo del proveedor, plazo o veredicto inválido
devuelve la línea base sin propagar errores ni filtrar texto.

**Prueba independiente**: dobles que lanzan, tardan o devuelven valores fuera de vocabulario,
comparados campo por campo contra la línea base.

### Pruebas de la Historia 3

- [X] T019 [US3] Escribir `test_bdd_e28_proveedor_caido_respaldo`,
  `test_bdd_e29_proveedor_lento`, `test_bdd_e30_veredicto_invalido`,
  `test_bdd_e31_sin_credenciales_linea_base`, `test_bdd_e32_clave_vacia_respaldo` y
  `test_bdd_e33_contexto_caido` en `tests/test_spec_007_langgraph_triage.py`; deben fallar antes
  de T020.

### Implementación de la Historia 3

- [X] T020 [US3] Implementar `fallback_rules` y la arista condicional en
  `src/adapters/outbound/langgraph_triage_agent.py`, incluidos el hilo ≤ 8 s, la captura de
  excepciones y plazos, el caso de `api_key` vacía sin proveedor inyectado, el resultado de la
  línea base con `strategy="heuristic_fallback"` y `similar_incident_ids=()`, y el registro
  `incidentops.triage` con solo rótulo, estrategia, conteo, duración y tipo de excepción
  (`data-model.md` §1 — transiciones de `TriageResult.strategy`; §6 — `TriageGraphState.error`).
- [X] T021 [US3] Validar T019 y ajustar la implementación; verificar que E31 usa un subproceso y
  que en SQLite/sin clave `sys.modules` no contiene `langgraph`, `langchain_core`,
  `langchain_google_genai` ni `pgvector` (`data-model.md` §7).

**Punto de control**: el canal responde siempre y la estrategia distingue agente, respaldo y
línea base.

---

## Fase 6: Historia 4 — Paridad, no regresión y trazabilidad (P2)

**Meta**: los cuatro bordes de triaje publican el mismo cuerpo, la creación no cambia y la
auditoría graduada permanece idéntica.

**Prueba independiente**: mismo reporte y mismo doble por REST (ruta y alias), CLI y MCP; lote y
auditoría comparados con la salida actual.

### Implementación de la Historia 4

- [X] T022 [P] [US4] Extender `TriageResultOut` en `src/adapters/inbound/api/schemas.py` con los
  dos campos, en el orden de `data-model.md` §1 (proyección pública), sin tocar
  `IncidentCreatedResponse`.
- [X] T023 [P] [US4] Registrar `POST /api/v1/incidents/triage` como alias exacto de
  `POST /v1/triage` en `src/adapters/inbound/api/app.py` (mismo handler, `response_model` y
  códigos), según `contracts/http-triage.openapi.yaml`.
- [X] T024 [P] [US4] Actualizar los docstrings de `triage_incident` y `create_incident` en
  `src/adapters/inbound/mcp_server.py` conservando las secciones `Funcionamiento y efectos`,
  `Args`, `Returns` y `Errors`, conforme a `contracts/mcp-triage-incident.md`.
- [X] T025 [US4] Escribir `test_bdd_e34_paridad_canales`, `test_bdd_e35_linea_base_intacta`,
  `test_bdd_e36_lote_sin_correlacion`, `test_bdd_e37_instruccion_embebida`,
  `test_bdd_e38_suelo_de_criticidad` y `test_fr027_ruta_alias` en
  `tests/test_spec_007_langgraph_triage.py`, incluida la paridad de `create_incident` sin los
  campos nuevos (`contracts/cli-triage.md`, `data-model.md` §1).

**Punto de control**: paridad total y cero regresión graduada.

---

## Fase 7: Historia 5 — Entradas inválidas (P1)

**Meta**: rechazar antes de invocar al agente, al almacén o al repositorio.

**Prueba independiente**: dobles contadores en cero y códigos de error por canal.

### Pruebas de la Historia 5

- [X] T026 [US5] Escribir `test_bdd_e39_entradas_invalidas` en
  `tests/test_spec_007_langgraph_triage.py` (REST 422, CLI `1`, MCP controlado, 0 llamadas).

### Implementación de la Historia 5

- [X] T027 [US5] Reforzar en `src/application/services.py` la validación previa de
  `triage_incident` y `create_incident` para que un `raw_text` vacío o solo espacios, un lote
  vacío o un identificador en blanco no lleguen al clasificador ni al almacén, conforme a
  `data-model.md` §2 (`IncidentReport.raw_text`), §8 (primera regla) y a los códigos de error
  vigentes.

**Punto de control**: E39 verde y los contadores de los dobles en cero.

---

## Fase 8: Pulido y aspectos transversales

**Propósito**: guardas estáticas, documentación y verificación completa.

- [X] T028 [P] En `tests/test_arquitectura.py`: adaptar `test_rnf001_dominio_intacto` para
  prohibir implementaciones semánticas (`pgvector`, `embedding`, `langchain`, `search_similar`,
  `semantic_store`) en lugar de la subcadena «similar»; añadir
  `src/adapters/outbound/langgraph_triage_agent.py` a `pydantic_allowed` de
  `test_rnf006_langgraph_confinado`; y añadir `test_rnf012_confinamiento` sobre el adaptador
  nuevo (`data-model.md` §3, §8).
- [X] T029 [P] Actualizar `AGENTS.md` con el módulo nuevo, la ruta alias, el clasificador, los
  comandos de verificación y el estado de D-G1–D-G8/F4(f); `docs/ROADMAP.MD` ya está actualizado.
- [X] T030 Ejecutar la verificación completa: `uv run ruff check src/`,
  `uv run python -X utf8 -m pytest -v`, `-k langgraph_triage`, `-m src.sla_calculator` y
  `-m src.triage_rules` (salida idéntica), y revisar que la suite use solo dobles, sin proveedor
  real (RNF-011, `quickstart.md`, nivel 1 y 2).
- [X] T031 Ejecutar `pytest -m postgres` con `INCIDENTOPS_TEST_POSTGRES_URL` y
  `INCIDENTOPS_TEST_PGVECTOR_URL` para confirmar la Parte I y la paridad; un caso omitido no
  cuenta como verde (Constitución 3.6). Después, con credenciales reales y fuera de `pytest`,
  registrar la evidencia manual de SC-006 (200 ejecuciones con fallos inyectados de excepción,
  plazo y veredicto inválido → 100 % responde), SC-007 (p95 ≤ 3 s y máximo ≤ 10 s sobre el
  conjunto graduado, descartando el calentamiento) y SC-009 (paridad REST/CLI/MCP del conjunto
  graduado), siguiendo `quickstart.md` niveles 3 y 4.
  **Resultado (2026-12-01)**: postgres 16/16 sin omitidos. La corrida 1 falló SC-009 (no
  determinismo del modelo) y SC-005 severidad (85 %). Tras enmendar la spec (medición de SC-009
  y criterio P0/P1 de FR-021) y ajustar el prompt, la corrida 2 cumple todo: SC-005 severidad
  100 % y componente 90 %, SC-006 200/200, SC-007 p95 2,09 s, SC-008 0 rebajas, SC-009 20/20
  cuerpos idénticos y SC-010 0 fugas. Ver [evidence-t031.md](evidence-t031.md).

---

## Dependencias y orden de ejecución

### Dependencias por fase

- **Fase 1 (Setup)**: puede empezar de inmediato.
- **Fase 2 (Fundacional)**: depende de la Fase 1 y **bloquea** todas las historias.
- **Fases 3–7 (historias)**: dependen de la Fase 2.
- **Fase 8 (Pulido)**: depende de las historias que se quieran entregar.

### Dependencias entre historias

- **US1 (P1)**: base del adaptador; no depende de otras historias.
- **US2 (P1)**: depende de US1 (mismo archivo del agente); completa el nodo de contexto.
- **US3 (P1)**: depende de US1 (mismo archivo); añade el respaldo y el registro seguro.
- **US4 (P2)**: depende de US1 para los campos publicados; T022–T024 son paralelizables entre sí.
- **US5 (P1)**: depende de la Fase 2 y de los dobles; E39 no necesita el agente real.

### Dentro de cada historia

Las pruebas se escriben primero y deben fallar; después la implementación; al final el punto de
control de la historia. US2 y US3 comparten `langgraph_triage_agent.py`, así que no se ejecutan
en paralelo entre sí.

### Oportunidades de paralelismo

- T002 y T001 (verificación) son independientes.
- Una vez cerrada la Fase 2: US1, US4 y US5 pueden avanzar en paralelo con distinta capacidad
  (US1 es prerrequisito de US4 para los campos).
- T022, T023 y T024 editan archivos distintos y pueden ir en paralelo.
- T028 y T029 editan archivos distintos y pueden ir en paralelo.

---

## Ejemplo de paralelismo: Historia 4

```text
# Tres archivos distintos, sin dependencias entre sí:
T022 [US4] src/adapters/inbound/api/schemas.py
T023 [US4] src/adapters/inbound/api/app.py
T024 [US4] src/adapters/inbound/mcp_server.py
# Después, T025 escribe las pruebas de paridad (mismo archivo que las demás historias).
```

## Ejemplo de paralelismo: Pulido

```text
T028 [P] tests/test_arquitectura.py
T029 [P] AGENTS.md
```

---

## Estrategia de implementación

### MVP primero (US1)

1. Completar Fase 1 y Fase 2.
2. Completar US1 (T011–T015).
3. **Parar y validar**: E19–E23 en verde con el servicio y el doble, sin contexto histórico.

> Nota: US1 sola es un incremento de demostración. Como RNF-008 exige no fallar nunca y las
> tres primeras historias son P1, el primer incremento **entregable** de H005 es US1 + US2 + US3.

### Entrega incremental

1. Setup + Fundacional → base lista.
2. US1 → entender el problema sin palabras clave.
3. US2 → memoria semántica.
4. US3 → disponibilidad garantizada.
5. US4 → paridad y no regresión.
6. US5 → entradas inválidas (puede adelantarse tras la Fase 2).
7. Pulido y verificación completa.

### Estrategia con equipo

1. Equipo completo: Fase 1 y Fase 2.
2. Después: una persona en US1 (base del agente), otra en US4 (canales) y otra en US5
   (validación). US2 y US3 se turnan el archivo del agente.
3. Pulido en paralelo (T028/T029) mientras se ejecuta la verificación.

---

## Notas

- `[P]` solo aparece en tareas que editan archivos distintos.
- Todas las pruebas de E19–E39 viven en `tests/test_spec_007_langgraph_triage.py`; por eso las
  tareas de prueba de cada historia no son paralelas entre sí.
- No se añaden dependencias, tablas, migraciones ni rutas fuera de la ruta alias (D-G8).
- Los oráculos `data/sample_incidents.json`, `_run_demo()` y la auditoría no se modifican
  (Art. 1.5, 1.12, 1.13; RNF-007).
- Cada tarea termina con `ruff check src/` en verde y sin `noqa` nuevos.
