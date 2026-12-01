# Investigación (Fase 0): Agentes LangGraph con respaldo determinista (H005)

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **Fecha**: 2026-11-30

Cada sección resuelve una incógnita del contexto técnico con el formato Decisión /
Justificación / Alternativas. Ninguna queda como `NEEDS CLARIFICATION`.

---

## R1. Forma y ubicación de `TriageClassifierPort`

**Decisión**:

```python
@runtime_checkable
class TriageClassifierPort(Protocol):
    def classify_incident(self, report: IncidentReport) -> TriageResult:
        """Clasificación de un reporte. Nunca lanza por la parte de IA (Art. VI.2)."""
        ...
```

- Un solo método. No expone proveedor, modelo, prompt, credenciales, red ni SQL.
- Recibe `IncidentReport` (que ya lleva `incident_id`, `raw_text` y `created_at`) y devuelve
  el `TriageResult` del dominio.
- `strategy` y `similar_incident_ids` viajan en el resultado, pero los fija la implementación
  concreta; el puerto no los calcula.

**Justificación**:

- Es la firma que fijan la Constitución Art. 3.2, ADR-007 §3 y FR-015: el puerto «recibe un
  reporte y su instante». El instante es lo que permite al agente razonar con el contexto
  temporal y lo que la firma `classify(incident_id, raw_text)` del encargo perdería.
- Un `Protocol` de la librería estándar mantiene `application` sin dependencias externas
  (Art. 3.1) y permite que el clasificador de reglas lo satisfaga sin importar `application`.
- Mantener un solo método evita que el puerto crezca con detalles de la implementación
  (Art. 3.2, última frase).

**Alternativas descartadas**:

- `classify(incident_id: str, raw_text: str)`: obliga a inventar un instante dentro del
  adaptador o a ampliar el puerto con un tercer argumento; la Constitución ya fija «reporte y
  su instante».
- Un puerto con `classify_batch`: la correlación intra-lote es una etapa del pipeline de
  reglas (Art. 1.5), no una responsabilidad de todo clasificador (FR-017).
- Devolver un DTO de la aplicación: duplicaría `TriageResult` y rompería el vocabulario
  cerrado del dominio.

---

## R2. Cambios aditivos en el dominio y ajuste de RNF-001

**Decisión**:

- `src/domain/models.py` gana `TriageStrategy = Literal["heuristic", "langgraph_agent",
  "heuristic_fallback"]` y, al final de `TriageResult`, `strategy: TriageStrategy =
  "heuristic"` y `similar_incident_ids: Tuple[str, ...] = ()`. `to_output_line()` no cambia.
- `src/domain/triage_rules.py` gana:
  - `COMPONENT_CATALOG`: el conjunto cerrado que produce `route_component` (`payment-gateway`,
    `database-cluster`, `auth-identity`, `infrastructure-tls`, `security-tenant-isolation`,
    `frontend-ui`, `reporting-export`, `application-performance`, `unclassified`).
  - `TEAM_BY_COMPONENT`: el equipo de guardia de cada componente (Art. 1.9).
  - `COMPONENT_ALIASES = {"payments-gateway": "payment-gateway"}` y
    `normalize_component(value)`; `route_component` aplica el alias también a las menciones
    del texto.
  - `group_key_for_impact(component, impact_kind)`: formas canónicas del Art. 1.11 a partir
    del tipo de impacto del veredicto (`availability` → `<prefijo>-availability`;
    `shared_performance` → `database-performance-investigation`; `none`/`unclassified` →
    `None`).
  - `build_analysis(signals, severity, component, team, reason, extra_notes=(),
    *, correlation_notes=())`: produce la lista numerada. Conserva la firma que exige FR-016
    y añade un parámetro interno con valor por defecto para que `_build_result` le pase sus
    notas de correlación; la salida actual queda idéntica.
  - `RuleBasedTriageClassifier`: sin estado, `classify_incident(report)` devuelve
    `classify_incident(report)` con `strategy="heuristic"`. No importa `application`.
- `tests/test_arquitectura.py::test_rnf001_dominio_intacto` deja de prohibir la subcadena
  «similar» y pasa a prohibir implementaciones semánticas (`pgvector`, `embedding`,
  `langchain`, `search_similar`, `semantic_store`). Sigue vetando que el dominio conozca
  vectores o proveedores.

**Justificación**:

- FR-016 y FR-028 obligan a que el vocabulario y la redacción vivan solo en el dominio
  (Art. 1.1). El agente necesita validar y redactar con esas mismas piezas.
- Los campos nuevos tienen valores por defecto, así que toda construcción posicional y todo
  consumidor de Semana 1–3 sigue compilando y serializando igual.
- RNF-001 de la Parte I («`src/domain/` no cambia») describe el alcance de la Parte I. La
  Parte II (FR-025) **exige** cambiar `TriageResult`; por eso SC-004 también se limita a la
  Parte I. La prueba de arquitectura se adapta al requisito posterior, no se debilita: sigue
  comprobando que el dominio no implementa búsqueda semántica.
- `build_analysis` necesita las notas de correlación para reproducir la salida del lote; el
  parámetro `extra_notes` de la spec se conserva para la nota «Lectura semántica:» del
  agente, que debe quedar al final (FR-024).

**Alternativas descartadas**:

- Crear un segundo tipo de resultado para el agente: rompe la paridad y el contrato de
  `TriageResult`.
- Redactar el análisis en el adaptador: duplica reglas de dominio (Art. 1.1) y haría que la
  nota léxica pudiera divergir.
- Renombrar `similar_incident_ids` para esquivar la prueba: incumple FR-025 y el contrato.

---

## R3. Topología del grafo y presupuesto de tiempo

**Decisión**:

```text
START → retrieve_similar_incidents → classify_with_llm ─┬─ válido ─────────────→ END
                                                         └─ excepción/plazo/
                                                            inválido → fallback_rules → END
```

- `retrieve_similar_incidents` **nunca** enruta al respaldo: si el almacén falla o vence el
  plazo, deja contexto vacío y el grafo sigue.
- `classify_with_llm` ejecuta el proveedor en un hilo con
  `future.result(timeout=llm_timeout_seconds)` (8 s por defecto). Una excepción, un plazo
  vencido, una respuesta inválida o una clave vacía producen `result=None` y la arista
  condicional va a `fallback_rules`.
- `retrieve_similar_incidents` usa otro hilo acotado a `context_timeout_seconds` (2 s).
- El grafo se compila una vez en el constructor. No hay estado mutable por solicitud.

**Justificación**:

- Es el grafo de FR-019 y el mismo patrón que ya usa `LangGraphDuplicateDetector` para
  aislar el proveedor (spec 007 Parte I).
- Separar los dos plazos permite que un almacén lento no gaste el presupuesto del modelo y
  que un modelo lento no bloquee la respuesta (RNF-009).
- `ThreadPoolExecutor` es stdlib; no añade dependencias.

**Alternativas descartadas**:

- `asyncio.wait_for`: los canales síncronos (Typer, servicio) obligarían a propagar un bucle
  de eventos.
- Un solo plazo global: impide distinguir contexto de modelo y complica el diagnóstico.
- Reintentos: fuera de alcance; cada reporte cae al respaldo por separado.

---

## R4. Veredicto del modelo, validación y suelo de criticidad

**Decisión**:

- El veredicto estructurado declara `severity` (`P0`–`P3`), `component` (nombre del catálogo),
  `impact_kind` (`availability`, `shared_performance`, `none`) y hasta tres `notes`.
- El proveedor por defecto es
  `ChatGoogleGenerativeAI(model=…, google_api_key=…, temperature=0).with_structured_output(_TriageVerdict)`,
  con `_TriageVerdict` como modelo Pydantic privado del adaptador (D-G6).
- Se inyecta un `verdict_provider` con la forma
  `Callable[[str, datetime, Sequence[SimilarIncidentMatch]], Any]`. El proveedor por defecto
  adapta la llamada de LangChain a esa forma.
- Validación: `severity` en `SEVERITY_ORDER`; `component` normalizado con el alias y
  presente en `COMPONENT_CATALOG`; `impact_kind` en el enum; `notes` una secuencia de como
  máximo tres cadenas. Cualquier valor ausente, desconocido o mal tipado descarta el
  **veredicto completo** (FR-022).
- Derivación en dominio: `recommended_team = TEAM_BY_COMPONENT[component]`;
  `duplicate_group_key = group_key_for_impact(component, impact_kind)`;
  `action = decide_action(severity, component, extract_signals(raw_text))`.
- **Suelo de criticidad**: `final_severity = min(verdict_severity, baseline.severity)` según
  `SEVERITY_ORDER`. Si gana la línea base, la razón del análisis es la de la línea base
  (FR-024); el componente, el equipo, la acción y la clave se derivan del veredicto validado.
- El análisis se construye con `build_analysis(...)` y termina con
  `Lectura semántica: <frase de ≤160 caracteres>`, sin ids ni texto de otros incidentes.

**Justificación**:

- Art. 6.3 exige proyectar la salida del modelo sobre el vocabulario cerrado; descartar el
  veredicto completo evita «arreglos a medias» con componentes o severidades imposibles.
- El suelo de criticidad es la garantía del ROADMAP H005 y del Art. 1.4: el agente puede
  elevar un impacto que las reglas no ven, pero nunca rebajar el que el núcleo ya vio.
- Derivar equipo y acción en el dominio mantiene una sola fuente de verdad (Art. 1.9).

**Alternativas descartadas**:

- Aceptar un componente desconocido y mapearlo a `unclassified`: inventa una clasificación
  que el modelo no declaró.
- Dejar que el modelo elija equipo o acción: duplica la tabla de guardias y rompe Art. 1.9.
- Confiar en la severidad del modelo sin suelo: permitiría que un P0 real decayera a P3.

---

## R5. Contexto, `similar_incident_ids` y alias de componente

**Decisión**:

- `retrieve_similar_incidents` llama a
  `search_similar(report.raw_text, limit=context_limit, only_open=False,
  exclude_incident_id=report.incident_id, min_similarity=min_similarity)` con
  `context_limit=3` y `min_similarity=0.45`.
- El contexto se pasa al modelo con `incident_id`, `title`, `component`, `status`,
  `similarity_score` y `snippet`; nunca con el `raw_text` completo.
- `similar_incident_ids` se fija con los ids del contexto recuperado que se entregaron al
  modelo, en el orden de similitud y con tope de tres. Si el contexto está vacío o falló, es
  `()`. El agente nunca inventa ids ni publica ids que no estén en el contexto.
- El alias `payments-gateway` se normaliza con `normalize_component()` en toda entrada: el
  texto del reporte (vía `route_component`), el componente del veredicto y el filtro
  `component` del resumen. El alias nunca se publica. La normalización del texto también
  alcanza al lote: es la excepción que RNF-007 declara explícitamente y no altera umbrales ni
  la auditoría graduada.

**Justificación**:

- `only_open=False` porque un incidente resuelto es la mejor referencia de cómo se manifestó
  el problema; no se propone como duplicado (spec 006 solo considera abiertos).
- Umbral 0.45 y tope 3: un falso positivo de contexto solo cuesta una referencia; perder un
  caso parecido cuesta comprensión (spec 007, «Decisiones de alcance»).
- El contrato solo puede publicar ids realmente entregados al modelo; el veredicto no declara
  ids (FR-021), así que la traza honesta es el contexto entregado. FR-020 y FR-025 se
  redactaron así en la revisión del 2026-11-30 y el contrato del adaptador lo repite.

**Alternativas descartadas**:

- `only_open=True`: perdería el historial resuelto, que es el más útil.
- Umbral 0.50 (el de duplicados): demasiado restrictivo para contexto.
- Incluir el `raw_text` completo: amplía el egreso de datos y el riesgo de inyección.
- Pedir al modelo que devuelva ids usados: amplía el esquema del veredicto y permite que
  invente; el contrato no lo admite.

---

## R6. Composición por entorno

**Decisión**:

- `factory.create_triage_classifier(semantic_store)`:
  - `RuleBasedTriageClassifier()` si no hay índice semántico o no hay `GEMINI_API_KEY`;
  - `LangGraphTriageAgent(semantic_store, RuleBasedTriageClassifier(), api_key=…, model=…)`
    en caso contrario, importado de forma perezosa.
- `create_incident_service()` pasa el clasificador a `IncidentService`. `GEMINI_MODEL` fija
  el modelo de chat; por defecto `gemini-3.5-flash-lite`.
- `main.build_service` conserva su firma: delega en la fábrica cuando no recibe repositorio
  ni detector; con dependencias inyectadas (pruebas), el servicio usa las reglas.

| Entorno | Repositorio | `semantic_store` | Clasificador |
|---|---|---|---|
| `postgresql://…` + clave | PostgreSQL | pgvector | `LangGraphTriageAgent` (respaldo reglas) |
| `postgresql://…` sin clave | PostgreSQL | — | `RuleBasedTriageClassifier` |
| SQLite (por defecto o archivo) | SQLite | — | `RuleBasedTriageClassifier` |

**Justificación**:

- Art. 6.4 y FR-026: solo la raíz de composición elige; sin configuración del proveedor, el
  servicio se comporta como la línea base.
- El contexto requiere el índice vectorial; con SQLite el agente no tendría memoria y
  añadiría latencia y egreso sin beneficio. Por eso el encargo «con `GEMINI_API_KEY`» se
  acota a PostgreSQL.
- El import perezoso mantiene RNF-012: un proceso SQLite no carga `langgraph` ni
  `langchain_*`.

**Alternativas descartadas**:

- Componer el agente con SQLite y contexto vacío: gasta una llamada al modelo sin memoria y
  amplía el egreso de datos.
- Leer el entorno en `application`: viola Art. 2.3 y 3.5.
- Un interruptor `TRIAGE_CLASSIFIER`: queda como pregunta abierta de la spec; no se añade en
  este corte.

---

## R7. Contrato de canales: triaje aditivo, creación intacta, ruta alias

**Decisión**:

- `to_contract()` publica `strategy` y `similar_incident_ids` (tupla → lista) después de
  `analysis`. `TriageResultOut` en `schemas.py` los declara.
- `creation_to_contract()` **no cambia**: la creación no publica `strategy`,
  `triage_strategy` ni `similar_incident_ids`.
- `POST /api/v1/incidents/triage` se registra como alias exacto de `POST /v1/triage` (mismo
  esquema, cuerpo, códigos y sobre de error).
- `cli triage --format json` hereda los campos de `to_contract`; la tabla humana no cambia,
  porque no es contrato (spec 003 FR-020) y su salida graduada debe permanecer.
- MCP: `triage_incident` documenta los dos campos nuevos; `create_incident` documenta que la
  clasificación puede venir del agente y que la respuesta no cambia. Se conservan las
  secciones `Funcionamiento y efectos`, `Args`, `Returns` y `Errors` (spec 005 E11).

**Justificación**:

- FR-025 y E34: paridad de los tres canales en triaje, con el mismo cuerpo. Publicar los
  campos en creación rompería los contratos de Semana 2/3 y E25/E34; el encargo que lo pide
  exige una enmienda previa de la spec (F1, Art. 5.6).
- La tabla del CLI es presentación humana; añadir una línea cambiaría la salida graduada sin
  que ningún requisito lo pida.
- El alias REST es D-G8 (decisión del usuario del 2026-11-30) y no cambia el caso de uso.

**Alternativas descartadas**:

- Publicar `triage_strategy` en creación: contradice las Clarifications de la spec 007.
- Un `--format json` distinto por canal: rompe Art. 2.7 y RNF-014.
- Añadir la ruta alias con un segundo handler: duplicaría la lógica; se registra el mismo.

---

## R8. Estrategia de pruebas offline

**Decisión**:

- Archivo nuevo `tests/test_spec_007_langgraph_triage.py` con:
  - E19–E39 (21 escenarios), agrupados en las cinco historias de la spec;
  - `test_fr015_puerto_minimo`, `test_fr018_creacion_usa_clasificador`,
    `test_fr027_ruta_alias`, `test_fr028_alias_componente` y `test_rnf015_concurrencia`;
  - la revisión de RNF-011 (que la suite use solo dobles) se ejecuta junto con la verificación
    final, sin función de prueba nueva;
  - `test_rnf012_confinamiento` y el ajuste de RNF-001 viven en
    `tests/test_arquitectura.py`, como fija la trazabilidad de la spec.
- Dobles:
  - `FakeVerdictProvider`: recibe `(raw_text, created_at, context)`, cuenta llamadas y
    devuelve un veredicto programado, lo lanza o tarda;
  - `InMemorySemanticSearch` + `FakeEmbeddings` (spec 006) para el contexto;
  - `FailingSemanticSearch` (buscar) y un doble que cuenta `search_similar`;
  - `InMemoryIncidentRepository` con reloj fijo.
- Pruebas de canal: `TestClient` para REST (incluido el alias), `CliRunner` para CLI y
  `call_tool`/`list_tools` para MCP, con el mismo servicio compuesto.
- RNF-012 se comprueba en un subproceso aislado que importa la fábrica con SQLite/sin clave y
  verifica que `sys.modules` no contiene `langgraph`, `langchain_core`,
  `langchain_google_genai` ni `pgvector`.

**Justificación**:

- Art. 6.5 y RNF-011: ninguna prueba puede llamar a un proveedor real.
- El doble del veredicto permite probar excepción, plazo e invalidez sin red.
- Un solo archivo mantiene la trazabilidad E19–E39 de la spec y la convención del repo.

**Alternativas descartadas**:

- `tests/test_spec_005_triage_agent.py`: el número 005 ya identifica el canal MCP y la spec
  007 fija el archivo; duplicar la suite la haría divergir.
- `unittest.mock` del SDK: frágil ante versiones y no reproduce el contrato del veredicto.
- Pruebas con Gemini reales: quedan fuera de `pytest` (SC-005/SC-007, manuales).

---

## R9. Privacidad, registro y errores

**Decisión**:

- Logger `incidentops.triage`. Una línea por reporte, nivel `INFO`: rótulo o `incident_id`,
  `strategy`, número de incidentes de contexto, duración en ms y, si hubo respaldo, el
  **tipo** de la excepción. Nunca título, `raw_text`, snippet, veredicto, notas del modelo,
  clave ni DSN.
- El agente captura cualquier excepción del proveedor y del almacén; no la propaga al canal.
- Un fallo del contexto deja contexto vacío y no cambia la estrategia; un fallo del proveedor
  produce `heuristic_fallback`.

**Justificación**:

- RNF-010, Art. 6.6 y el patrón de spec 006/007 Parte I: los mensajes de excepción pueden
  arrastrar texto del incidente.
- Distinguir «contexto vacío por fallo» de «proveedor caído» es necesario para E33 y para
  no degradar la comprensión por un fallo del índice.

**Alternativas descartadas**:

- Registrar el veredicto crudo para depurar: contiene texto derivado del incidente y amplía
  la superficie de privacidad.
- Propagar la excepción al canal: viola Art. 6.2 y RNF-008.

---

## R10. Gobernanza y criterio de terminado

**Decisión**:

- Se implementa la Parte II por decisión del usuario registrada en la spec 007 (D-G1–D-G8) y
  en `AGENTS.md`. El 2026-11-30 el usuario aceptó **ADR-007**, con la Constitución 4.0.0
  vigente (Principio VI y Art. 1.3 enmendado).
- No se declara F4(f): un ADR de stack debe cubrir todavía `langgraph`,
  `langchain-google-genai`, `pgvector`, el egreso de datos, la fábrica que lee el entorno,
  Pydantic en outbound, la ruta alias y el alias de componente (D-G1–D-G7).
- El plan no crea dependencias, tablas ni rutas fuera de D-G8. No se editan ADR-005 ni
  ADR-007: solo su estado, por la decisión del usuario.

**Justificación**:

- La Constitución prevalece: no se puede declarar terminado un cambio con desviaciones sin
  ADR (Art. 4.1, F4(f), Governance).
- La decisión de implementar primero ya está tomada y documentada; repetirla en el plan evita
  que el cierre la olvide.

**Alternativas descartadas**:

- Bloquear la implementación hasta aceptar el ADR: contradice la decisión del usuario del
  2026-11-30 y el estado actual de `AGENTS.md`.
- Editar ADR-007 para «aceptarlo» desde el plan: la aceptación es una decisión de
  gobernanza, no un efecto de `/speckit.plan`. La tomó el usuario el 2026-11-30; el plan solo
  registra el cambio de estado.

---

## R11. Diferencias entre el encargo y la spec (resueltas)

**Decisión**:

| Encargo | Plan | Norma que decide |
|---|---|---|
| `classify(incident_id, raw_text)` | `classify_incident(report)` | Art. 3.2, ADR-007 §3, FR-015 |
| `RuleBasedTriageClassifier` en outbound | En `src/domain/triage_rules.py` | Art. 1.13 y 3.2, ADR-007 §3, FR-016 |
| Nodos `reason_triage` / `fallback_rule_based` | `classify_with_llm` / `fallback_rules` | FR-019 |
| Publicar estrategia en creación | No se publica | Clarifications 2026-11-30, FR-025, E25/E34 |
| Agente siempre que haya clave | Solo PostgreSQL + clave | FR-026, ADR-007 §3 |
| `tests/test_spec_005_triage_agent.py` | `tests/test_spec_007_langgraph_triage.py` | Trazabilidad de la spec, `AGENTS.md` |
| `strategy: str` | `TriageStrategy = Literal[...]` | Art. 6.3 |

**Justificación**: el encargo es un resumen; la spec 007 es el contrato detallado y la
Constitución es superior. Las diferencias funcionales (publicar en creación, archivo de
pruebas) no cambian el objetivo del hito: clasificación semántica con respaldo determinista.

**Alternativas descartadas**: aplicar el encargo literalmente y luego enmendar la spec, la
Constitución y las pruebas de Semana 2/3; eso invierte F1 y el Art. 5.6.

---

## R12. Persistencia y verificación de no regresión

**Decisión**:

- No hay cambios de esquema, SQL, migraciones ni adaptadores de persistencia. El agente
  reutiliza `IncidentSemanticSearchPort` tal cual.
- Se ejecutan la suite rápida, los oráculos de dominio y, cuando haya base, `pytest -m
  postgres` para confirmar que la Parte I sigue verde (Constitución 3.6).
- La auditoría de `data/sample_incidents.json` y `_run_demo()` deben producir su salida de
  siempre; el único añadido es `strategy="heuristic"` y `similar_incident_ids=[]` en el
  contrato JSON del triaje, que no usan esos arneses.

**Justificación**:

- El hito es de clasificación, no de persistencia; tocar el esquema añadiría riesgo y
  obligaría a verificar ambos motores byte a byte.
- Un `pytest -m postgres` omitido no cuenta como verde (Art. 3.6); se ejecuta cuando el
  entorno de pruebas está disponible.

**Alternativas descartadas**:

- Guardar el veredicto del modelo en una columna nueva: fuera de alcance (pregunta abierta de
  la spec) y exigiría cambio de esquema en ambos adaptadores.
