# Bitácora de Agentes, RAG Semántico y MCP — Semana 3 (`TRIAGE_AGENT_LOG.md`)
**Estudiante(s)**: `Edgar Fernando Vega Morales`
**Fecha**: `2026-12-01`
**Modelo Gemini Utilizado (`GEMINI_MODEL` / `GEMINI_EMBEDDING_MODEL`)**: `[Ej. gemini-3.5-flash-lite / gemini-embedding-001]`
---
## 1. Comparación Empírica: Reglas Deterministas vs. Agente LangGraph de Triaje (Casos 1–6 vía MCP)

| Caso | Descripción Resumida                    | Clasificación Esperada                    | Salida triage_rules.py (Heurística)                                                                         | Salida LangGraphTriageAgent (vía MCP)                                                                                                   | strategy & similar_incident_ids                                                                 |
|------|-----------------------------------------|-------------------------------------------|-------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------|
| 1    | 502 gateway de pagos                    | P0 · payment-gateway · Backend-Core       | P0 · payment-gateway · Backend-Core · escalate_24x7 · clave payment-availability                            | P0 · payment-gateway · Backend-Core · escalate_24x7; "URGENTE" queda como nota léxica                                                   | langgraph_agent · no publicados (create_incident no expone estos campos); duplicado de INC-2001 |
| 2    | Checkout caído sin "502"                | P0 · payment-gateway · Backend-Core       | P2 · payment-gateway · Backend-Core · manual_review · clave payment-availability                            | P0 · payment-gateway · Backend-Core · escalate_24x7 (el agente sube de P2 a P0)                                                         | langgraph_agent · no publicados; duplicado de INC-2001, INC-54D23267                            |
| 3    | Cuenta personal bloqueada "hoy"         | P2 · auth-identity · Security-IAM         | P2 · infrastructure-tls · Platform-SRE · schedule_certificate_rotation (la palabra "certificado" lo desvía) | P2 · auth-identity · Security-IAM · restore_account; "hoy mismo" queda como nota léxica                                                 | langgraph_agent · ["INC-F12EA5BA","INC-54D23267"] (contexto de pagos que no corresponde)        |
| 4    | Fuga entre empresas (tenant_id)         | P0/P1 · Security-IAM                      | P3 · unclassified · Backend-Core · manual_review                                                            | P0 · security-tenant-isolation · Security-IAM · contain_security_breach                                                                 | langgraph_agent · ["INC-F12EA5BA","INC-54D23267"] (contexto que no corresponde)                 |
| 5    | Cobro en carrito (similitud histórica)  | P0 · payment-gateway · Backend-Core       | P3 · payment-gateway · Backend-Core · manual_review · sin clave                                             | P0 · payment-gateway · Backend-Core · escalate_24x7 · clave payment-availability                                                        | langgraph_agent · ["INC-F12EA5BA","INC-54D23267"] (las dos caídas de pago que creé antes)       |
| 6    | Ejecución sin GEMINI_API_KEY (Fallback) | Mismo resultado que las reglas, sin error | Igual que las filas 1–5 de la columna heurística (P0, P2, P2, P3, P3)                                       | Agente con api_key="": no tiene proveedor de IA (has_verdict_provider=false) y da exactamente el resultado de las reglas en los 5 casos | Agente sin clave: heuristic_fallback · []. Servicio o CLI sin clave: heuristic · [] (exit 0)    |
---
## 2. Arquitectura Agéntica, Recuperación Semántica y MCP
1. **MCP como Adaptador Primario Hexagonal**: Explica cómo se integró `src/adapters/inbound/mcp_server.py` sobre `IncidentService` sin duplicar lógica de negocio ni contaminar `src/domain/`, y por qué el transporte `stdio` exige enviar logs únicamente a `sys.stderr`.

**Respuesta:** Cómo se integró sin duplicar lógica. mcp_server.py hace lo mismo que la API REST y la CLI: recibe argumentos, llama a un método de IncidentService y devuelve una proyección.

* create_mcp_server(service_factory) construye el servicio una sola vez por proceso. Cada una de las seis herramientas llama a un solo método del servicio: triage_incident, create_incident, get_active_incidents_summary, evaluate_incident_sla, check_health y search_similar_incidents.
* Las respuestas salen de las mismas funciones de proyección que usan los otros canales (to_contract, creation_to_contract, etc.). Por eso MCP devuelve lo mismo que la CLI con --format json, y la paridad entre canales se cumple por construcción.
* _invoke solo traduce las excepciones del servicio a ToolError("error [<código>] <campo>: <mensaje>"). No valida ni decide nada: la validación vive en el servicio y la clasificación en el dominio.

**Por qué el dominio no se contamina.** Las dependencias van hacia adentro: mcp_server → application → domain. Hay dos controles independientes que lo vigilan:

* los ruff.toml de cada capa prohíben esos imports (TID251);
* tests/test_arquitectura.py revisa los imports leyendo el código.

**Por qué los logs van solo a stderr.** Con transporte stdio, la salida estándar es el canal JSON-RPC entre cliente y servidor. Cualquier print o log que caiga ahí se mezcla con los mensajes del protocolo: el cliente recibe un texto que no es un mensaje JSON-RPC válido y la sesión se rompe o se desincroniza. Por eso el módulo:

* no usa `print`;
* registra con `logging` (logger `incidentops.mcp`), que el SDK manda a stderr;
* escribe los errores de arranque con `sys.stderr.write`.

Además, esos logs solo llevan herramienta, resultado y duración. Nunca incluyen el texto del incidente.

2. **RAG sobre Historial de Incidentes vs. Búsqueda Pura**: Explica qué aportó la herramienta/nodo `retrieve_similar_incidents` sobre `pgvector` dentro del Agente de Triaje, y compárala con el patrón *Retrieve + Verify* del Agente de Duplicados visto en la Práctica Guiada.

**Respuesta:** 

|                          |                         Agente de triaje (Parte II)                         |                        Agente de duplicados (Parte I)                        |   |   |
|:------------------------:|:---------------------------------------------------------------------------:|:----------------------------------------------------------------------------:|---|---|
| Nodo                     | retrieve_similar_incidents                                                  | retrieve_candidates                                                          |   |   |
| Para qué recupera        | Dar contexto al modelo para que clasifique (RAG: recuperar y luego generar) | Obtener candidatos que el modelo luego confirma o descarta                   |   |   |
| Búsqueda                 | Abiertos y resueltos (only_open=False), hasta 3, similitud ≥ 0,45           | Similitud ≥ 0,50                                                             |   |   |
| Papel del modelo         | Emite un veredicto: severidad, componente, tipo de impacto y notas          | Solo filtra possible_duplicates, y lo que acepta se cruza con los candidatos |   |   |
| Sin resultados           | Clasifica igual, sin contexto                                               | Termina sin llamar al modelo (semantic_short_circuit)                        |   |   |
| Si falla la recuperación | Contexto vacío; no cae al respaldo                                          | semantic_search: "unavailable"                                               |   |   |
| Qué se publica           | similar_incident_ids: los ids que se entregaron al modelo                   | possible_duplicates                                                          |   |   |

Qué aporta la recuperación en el triaje.

* Le muestra al modelo cómo se clasificaron antes incidentes parecidos, incluidos los ya resueltos. Ayuda con las paráfrasis que las reglas no reconocen, el problema central del ADR-007.
* Le da trazabilidad a la respuesta: similar_incident_ids dice qué historial se usó. En la corrida 2 no apareció ningún id inventado.
* Para evitar que el contexto se filtre, la nota «Lectura semántica:» se limpia de ids y de texto del contexto.

3. **Resiliencia y *Fallback* Determinista**: ¿Qué riesgos operativos mitiga conservar `RuleBasedTriageClassifier` detrás de `TriageClassifierPort` cuando se opera con APIs gratuitas de Gemini?

**Respuesta:** TriageClassifierPort permite cambiar de clasificador sin tocar el servicio ni los canales. Las reglas cumplen tres papeles: son la línea base, el respaldo cuando falla el agente y el piso de severidad. Los riesgos que cubren, varios observados de verdad en T031:

* Cuota gratuita agotada. En la primera corrida, Gemini rechazó llamadas por límite de cuota y el agente respondió igual con heuristic_fallback.
* Errores de configuración del proveedor. El plazo de 8 s provocaba un 400 porque Gemini rechaza plazos menores de 10 s. Todas las llamadas reales fallaban y el servicio siguió respondiendo con las reglas; sin respaldo, habría sido una caída total.
* Latencia y plazos vencidos. El modelo tiene 8 s como máximo y la recuperación 2 s; después responden las reglas. En SC-006, las 200 ejecuciones con fallos inyectados respondieron (200/200) y la más lenta tardó menos de 2 s.
* Respuestas inválidas. Si el veredicto trae campos faltantes, campos extra o un componente fuera del catálogo, se descarta completo y responden las reglas.
* Clave inválida, sin red o detrás del proxy TLS. Pasa directamente al respaldo.
* Rebajas peligrosas. Si el modelo propone algo menos grave que las reglas, gana lo más grave (suelo de criticidad, SC-008: 0 rebajas).
* Respuestas que varían entre llamadas. En G17 el componente cambió de una llamada a otra. Las reglas son la referencia reproducible para la auditoría graduada, y los oráculos no cambiaron.
* Operación y pruebas.
  * Con SQLite o sin GEMINI_API_KEY no se arma el agente (strategy="heuristic"), así que ningún dato sale hacia Google.
  * La CLI no carga LangGraph.
  * pytest corre 100 % offline con dobles.

4. **Orden Causal (`ADR-005` $\rightarrow$ Constitución $\rightarrow$ Spec Kit)**: Resume qué ambigüedades resolvió `/speckit.clarify` y qué validó `/speckit.analyze` antes de implementar `005-langgraph-triage-agent`.

**Respuesta:** `/speckit.clarify` Ambigüedades que resolvió la clarificación (sesión del 2026-11-30, diez preguntas):

* Ubicación: la Parte II va en la misma spec 007, con su propio rango de identificadores.
* strategy: tres valores (heuristic, langgraph_agent, heuristic_fallback), distinto de la etiqueta interna de log de la Parte I.
* Sin GEMINI_API_KEY: no se arma el agente (heuristic). El respaldo es solo para un agente ya armado que falla.
* similar_incident_ids: siempre presente, máximo 3, con los ids del contexto entregado al modelo; [] si no hubo agente o si actuó el respaldo.
* Alias payments-gateway:
    * se normaliza a payment-gateway en toda entrada (texto del reporte, veredicto del modelo y filtro del resumen);
    * nunca se guarda ni se publica;
    * también se aplica al texto en el lote de la línea base: es la única excepción a RNF-007.
* Superficie pública:
    * se agrega la ruta alias POST /api/v1/incidents/triage;
    * create_incident no publica los campos nuevos.

* La sesión del 2026-12-01, después de la evidencia de T031, agregó dos más: cómo medir SC-009 con un modelo que no responde igual en cada llamada, y el criterio P0/P1 del prompt.

`/speckit.analyze` En el flujo de desarrollo del proyecto IncidentOps y el framework de especificaciones (SDD / Spec Kit), antes de implementar la capacidad del Agente de Triaje con LangGraph (005-langgraph-triage-agent / spec 007 Parte II), el proceso de análisis y clarificación (/speckit.clarify y /speckit.analyze) validó y auditó formalmente los siguientes puntos críticos:

1. Alineación con la Constitución y Gobernanza:
    * Se verificó que el uso de librerías externas (langgraph y langchain-google-genai) y la salida de datos (enviar fragmentos de reportes para el análisis semántico y de triaje al LLM) se enmarcasen en las desviaciones abiertas documentadas (D-G1–D-G8 en el spec), advirtiendo que quedaba pendiente el ADR unificado de stack.
    * Se validó estrictamente el Principio de Aislamiento de Capas (Arquitectura Hexagonal): se confirmó que la capa de dominio (src/domain/) y la de aplicación (src/application/) permanecieran totalmente libres de importaciones de langgraph, langchain o pydantic.
2. Inmutabilidad y Coherencia del Puerto de Triaje (TriageClassifierPort):
    * Se validó que el puerto recibiera un objeto reporte estructurado (IncidentReport) con su instante y datos, evitando romper las firmas existentes y garantizando que el agente operara tras una abstracción desacoplada de la implementación concreta de IA.
3. Mecanismo Obligatorio de Respaldo (Fallback Determinista):
    * Se validó que el agente fuera completamente pasivo/no disruptivo ante fallos: cualquier timeout o error del LLM/proveedor de IA debía derivar de forma inmediata y silenciosa al motor de reglas determinista preexistente (RuleBasedTriageClassifier), forzando en ese caso la estrategia a "heuristic_fallback".
4. Delimitación Estricta de Responsabilidades del Agente:
    * Se auditó que la IA nunca tuviera permitido decidir sobre duplicados, cálculo de fechas, estados ni SLA (competencia exclusiva del dominio duro y del repositorio). Su rol se acotó estrictamente al análisis consultivo y sugerencias acotadas (como la severidade, componentes, tipo de impacto y notas de lectura semántica limitadas).
5. Restricciones de Privacidad y Logging de Seguridad:
   * Se validó que las políticas de registro (logging) prohibieran de manera absoluta imprimir o registrar en logs el texto bruto (raw_text), títulos, snippets, veredictos del LLM o credenciales (GEMINI_API_KEY, DATABASE_URL), limitando los rastros a métricas de duración, conteos de contexto y tipos de excepción.
6. Paridad de Contratos y Canales:
   * Se validó que la exposición del triaje agéntico mantuviera la paridad entre canales (API REST, CLI y servidor MCP), añadiendo de forma puramente aditiva los campos de estrategia y IDs similares (strategy y similar_incident_ids), sin alterar el contrato base de creación de incidentes.

---
## 3. Evidencia de Verificación
### 3.1 Análisis Estático (`uv run ruff check src/`) y Suite de Pruebas (`uv run pytest -v`)
```text
uv run ruff check src/
All checks passed!
$ uv run pytest -v
====================================================== test session starts ======================================================
platform win32 -- Python 3.10.0, pytest-9.1.1, pluggy-1.7.0 -- C:\Users\Usuario\GIT\starter-project-taller-autonomo\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\Usuario\GIT\starter-project-taller-autonomo
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0, langsmith-0.14.17
collected 374 items                                                                                                              

tests/test_arquitectura.py::test_capa_interna_sin_dependencias_prohibidas[domain] PASSED                                   [  0%]
tests/test_arquitectura.py::test_capa_interna_sin_dependencias_prohibidas[application] PASSED                              [  0%]
tests/test_arquitectura.py::test_canales_de_entrada_no_conocen_persistencia PASSED                                         [  0%]
tests/test_arquitectura.py::test_dominio_no_lee_el_reloj PASSED                                                            [  1%]
tests/test_arquitectura.py::test_rnf001_dominio_intacto PASSED                                                             [  1%] 
tests/test_arquitectura.py::test_rnf006_langgraph_confinado PASSED                                                         [  1%]
tests/test_arquitectura.py::test_rnf012_confinamiento PASSED                                                               [  1%]
tests/test_spec_001_triage.py::test_e1_caida_critica_pasarela_de_pagos PASSED                                              [  2%]
tests/test_spec_001_triage.py::test_e1b_caida_se_agrupa_con_mas_de_un_reporte PASSED                                       [  2%]
tests/test_spec_001_triage.py::test_e2_cuenta_bloqueada_con_hoy_no_es_p0 PASSED                                            [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[0-] PASSED                           [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[0- ] PASSED                          [  3%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[0-   \t  ] PASSED                    [  3%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[1-] PASSED                           [  3%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[1- ] PASSED                          [  4%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[1-   \t  ] PASSED                    [  4%] 
tests/test_spec_001_triage.py::test_e3b_etiqueta_vacia_por_cli_termina_con_codigo_3 PASSED                                 [  4%]
tests/test_spec_001_triage.py::test_e4_paridad_cli_http_para_inc_1001 PASSED                                               [  4%]
tests/test_spec_001_triage.py::test_e10_contrato_estricto_responde_400[report0-reserved_field-reports[0].incident_id] PASSED [  5%]
tests/test_spec_001_triage.py::test_e10_contrato_estricto_responde_400[report1-invalid_payload-reports[0].prioridad] PASSED [  5%]
tests/test_spec_001_triage.py::test_e10_contrato_estricto_responde_400[report2-invalid_payload-reports[0].raw_text] PASSED [  5%] 
tests/test_spec_001_triage.py::test_json_malformado_responde_400_invalid_json PASSED                                       [  5%] 
tests/test_spec_001_triage.py::test_health PASSED                                                                          [  6%]
tests/test_spec_002_summary.py::test_el_puerto_declara_los_seis_metodos_del_hito PASSED                                    [  6%] 
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[add_incident-SQLiteIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[add_incident-NullIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[add_incident-InMemoryIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[check_health-SQLiteIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[check_health-NullIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[check_health-InMemoryIncidentRepository] PASSED [  8%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[find_open_duplicates-SQLiteIncidentRepository] PASSED [  8%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[find_open_duplicates-NullIncidentRepository] PASSED [  8%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[find_open_duplicates-InMemoryIncidentRepository] PASSED [  8%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[get_incident-SQLiteIncidentRepository] PASSED [  9%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[get_incident-NullIncidentRepository] PASSED [  9%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[get_incident-InMemoryIncidentRepository] PASSED [  9%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[list_active_incidents-SQLiteIncidentRepository] PASSED [  9%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[list_active_incidents-NullIncidentRepository] PASSED [ 10%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[list_active_incidents-InMemoryIncidentRepository] PASSED [ 10%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[save_incident-SQLiteIncidentRepository] PASSED [ 10%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[save_incident-NullIncidentRepository] PASSED [ 10%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[save_incident-InMemoryIncidentRepository]
 PASSED [ 11%]
tests/test_spec_002_summary.py::test_guardar_y_recuperar_normaliza_a_bogota[memoria] PASSED                                [ 11%] 
tests/test_spec_002_summary.py::test_guardar_y_recuperar_normaliza_a_bogota[sqlite] PASSED                                 [ 11%]
tests/test_spec_002_summary.py::test_guardar_reemplaza_por_identificador[memoria] PASSED                                   [ 12%]
tests/test_spec_002_summary.py::test_guardar_reemplaza_por_identificador[sqlite] PASSED                                    [ 12%] 
tests/test_spec_002_summary.py::test_identificador_inexistente_devuelve_none[memoria] PASSED                               [ 12%] 
tests/test_spec_002_summary.py::test_identificador_inexistente_devuelve_none[sqlite] PASSED                                [ 12%] 
tests/test_spec_002_summary.py::test_severidad_sin_politica_se_rechaza[memoria] PASSED                                     [ 13%] 
tests/test_spec_002_summary.py::test_severidad_sin_politica_se_rechaza[sqlite] PASSED                                      [ 13%] 
tests/test_spec_002_summary.py::test_activos_coinciden_exactamente_con_la_definicion_del_dominio[memoria] PASSED           [ 13%] 
tests/test_spec_002_summary.py::test_activos_coinciden_exactamente_con_la_definicion_del_dominio[sqlite] PASSED            [ 13%] 
tests/test_spec_002_summary.py::test_activos_filtrados_por_componente[memoria] PASSED                                      [ 14%] 
tests/test_spec_002_summary.py::test_activos_filtrados_por_componente[sqlite] PASSED                                       [ 14%]
tests/test_spec_002_summary.py::test_duplicados_abiertos_por_clave_de_grupo_y_ordenados[memoria] PASSED                    [ 14%] 
tests/test_spec_002_summary.py::test_duplicados_abiertos_por_clave_de_grupo_y_ordenados[sqlite] PASSED                     [ 14%] 
tests/test_spec_002_summary.py::test_el_almacen_responde[memoria] PASSED                                                   [ 15%] 
tests/test_spec_002_summary.py::test_el_almacen_responde[sqlite] PASSED                                                    [ 15%] 
tests/test_spec_002_summary.py::test_sqlite_y_doble_devuelven_lo_mismo_para_los_mismos_datos PASSED                        [ 15%]
tests/test_spec_002_summary.py::test_sla_policies_es_espejo_de_la_politica_del_dominio PASSED                              [ 16%] 
tests/test_spec_002_summary.py::test_la_consulta_de_activos_usa_el_indice_parcial[global] PASSED                           [ 16%] 
tests/test_spec_002_summary.py::test_la_consulta_de_activos_usa_el_indice_parcial[por-componente] PASSED                   [ 16%] 
tests/test_spec_002_summary.py::test_repositorio_nulo_no_tiene_efectos PASSED                                              [ 16%] 
tests/test_spec_002_summary.py::test_e1_resumen_global_excluye_resueltos PASSED                                            [ 17%] 
tests/test_spec_002_summary.py::test_e1_por_la_web_devuelve_el_contrato_completo PASSED                                    [ 17%]
tests/test_spec_002_summary.py::test_metodo_distinto_de_get_responde_405 PASSED                                            [ 17%] 
tests/test_spec_002_summary.py::test_e4_solo_resolved_queda_fuera PASSED                                                   [ 17%] 
tests/test_spec_002_summary.py::test_e7_minutos_segun_la_politica_de_la_severidad PASSED                                   [ 18%] 
tests/test_spec_002_summary.py::test_e8_incumplimiento_y_escalamiento_son_excluyentes PASSED                               [ 18%]
tests/test_spec_002_summary.py::test_e9_orden_determinista_del_detalle PASSED                                              [ 18%] 
tests/test_spec_002_summary.py::test_e12_la_consulta_no_modifica_los_datos[memoria] PASSED                                 [ 18%]
tests/test_spec_002_summary.py::test_e12_la_consulta_no_modifica_los_datos[sqlite] PASSED                                  [ 19%]
tests/test_spec_002_summary.py::test_e2_filtro_por_componente PASSED                                                       [ 19%] 
tests/test_spec_002_summary.py::test_e3_caso_vacio_es_exitoso[E3.1-sin-activos] PASSED                                     [ 19%] 
tests/test_spec_002_summary.py::test_e3_caso_vacio_es_exitoso[E3.2-sin-coincidencias] PASSED                               [ 20%]
tests/test_spec_002_summary.py::test_filtro_con_mayusculas_y_espacios_se_normaliza PASSED                                  [ 20%] 
tests/test_spec_002_summary.py::test_sc004_el_filtro_no_altera_las_cifras_de_otros_componentes PASSED                      [ 20%] 
tests/test_spec_002_summary.py::test_filtro_vacio_se_rechaza_con_422[] PASSED                                              [ 20%]
tests/test_spec_002_summary.py::test_filtro_vacio_se_rechaza_con_422[   ] PASSED                                           [ 21%]
tests/test_spec_002_summary.py::test_e5_instante_anterior_a_la_creacion_excluye_el_incidente PASSED                        [ 21%]
tests/test_spec_002_summary.py::test_incidente_creado_en_el_instante_exacto_cuenta_con_cero_minutos PASSED                 [ 21%] 
tests/test_spec_002_summary.py::test_e6_el_estado_sla_se_recalcula_al_instante_consultado PASSED                           [ 21%]
tests/test_spec_002_summary.py::test_instante_futuro_se_admite PASSED                                                      [ 22%] 
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[naive] PASSED                                    [ 22%] 
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[sufijo-Z] PASSED                                 [ 22%] 
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[utc] PASSED                                      [ 22%] 
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[bogota] PASSED                                   [ 23%] 
tests/test_spec_002_summary.py::test_parse_reference_time_rechaza_texto_no_iso PASSED                                      [ 23%] 
tests/test_spec_002_summary.py::test_e10_consulta_equivalente_por_terminal[global] PASSED                                  [ 23%]
tests/test_spec_002_summary.py::test_e10_consulta_equivalente_por_terminal[filtrado] PASSED                                [ 24%]
tests/test_spec_002_summary.py::test_cli_tabla_muestra_totales_y_detalle PASSED                                            [ 24%]
tests/test_spec_002_summary.py::test_e11a_invalidez_semantica_del_instante_y_del_filtro PASSED                             [ 24%]
tests/test_spec_002_summary.py::test_e11b_parametro_desconocido[bandera] PASSED                                            [ 24%]
tests/test_spec_002_summary.py::test_e11b_parametro_desconocido[formato] PASSED                                            [ 25%]
tests/test_spec_002_summary.py::test_fallo_interno_responde_500_y_codigo_4_sin_titulos PASSED                              [ 25%]
tests/test_spec_002_summary.py::test_configuracion_invalida_termina_con_codigo_4_sin_traceback[command0] PASSED            [ 25%]
tests/test_spec_002_summary.py::test_configuracion_invalida_termina_con_codigo_4_sin_traceback[command1] PASSED            [ 25%]
tests/test_spec_002_summary.py::test_sc001_diez_mil_activos_por_canal_en_menos_de_un_segundo PASSED                        [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[add_incident-SQLiteIncidentRepository] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[add_incident-NullIncidentRepository] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[add_incident-InMemoryIncidentRepository] PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[find_open_duplicates-SQLiteIncidentRepository] PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[find_open_duplicates-NullIncidentRepository] PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[find_open_duplicates-InMemoryIncidentRepository]
 PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_forma_del_generador_de_identificadores[RandomHexIdGenerator] PASSED             [ 28%] 
tests/test_spec_003_lifecycle_sla.py::test_forma_del_generador_de_identificadores[SequenceIdGenerator] PASSED              [ 28%] 
tests/test_spec_003_lifecycle_sla.py::test_el_generador_aleatorio_produce_la_forma_publica PASSED                          [ 28%] 
tests/test_spec_003_lifecycle_sla.py::test_insertar_un_identificador_existente_es_conflicto_sin_tocar_el_original[memoria] PASSED [ 28%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_un_identificador_existente_es_conflicto_sin_tocar_el_original[sqlite] PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_con_severidad_sin_politica_se_rechaza[memoria] PASSED                  [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_con_severidad_sin_politica_se_rechaza[sqlite] PASSED                   [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_duplicados_abiertos_filtran_por_clave_estado_y_excluido[memoria] PASSED         [ 29%] 
tests/test_spec_003_lifecycle_sla.py::test_duplicados_abiertos_filtran_por_clave_estado_y_excluido[sqlite] PASSED          [ 30%]
tests/test_spec_003_lifecycle_sla.py::test_ida_y_vuelta_de_los_nueve_campos[memoria] PASSED                                [ 30%] 
tests/test_spec_003_lifecycle_sla.py::test_ida_y_vuelta_de_los_nueve_campos[sqlite] PASSED                                 [ 30%]
tests/test_spec_003_lifecycle_sla.py::test_un_archivo_de_h002_se_migra_sin_perder_filas PASSED                             [ 31%]
tests/test_spec_003_lifecycle_sla.py::test_la_busqueda_de_duplicados_usa_su_indice_parcial PASSED                          [ 31%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e1_registro_inicial_sin_duplicados PASSED                                   [ 31%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e3_la_urgencia_no_cambia_la_severidad PASSED                                [ 31%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e4_el_creado_aparece_en_el_resumen_de_activos PASSED                        [ 32%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e19_se_respeta_el_identificador_del_cliente PASSED                          [ 32%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e20_identificador_repetido_se_rechaza_sin_tocar_el_existente PASSED         [ 32%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.1-en-curso] PASSED               [ 32%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.2-escalado] PASSED               [ 33%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.3-resuelto-completo] PASSED      [ 33%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.4-resuelto-incompleto] PASSED    [ 33%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.5-resolucion-en-abierto] PASSED  [ 33%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.6-resolucion-previa] PASSED      [ 34%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.7-estado-inexistente] PASSED     [ 34%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.1-titulo-vacio] PASSED       [ 34%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.2-texto-vacio] PASSED        [ 35%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.3-texto-largo] PASSED        [ 35%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.4-titulo-largo] PASSED       [ 35%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.5-identificador-mal-formado] PASSED [ 35%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.6-instante-ilegible] PASSED  [ 36%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.1-desconocido] PASSED            [ 36%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-severity] PASSED     [ 36%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-component] PASSED    [ 36%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-recommended_team] PASSED [ 37%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-action] PASSED       [ 37%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-duplicate_group_key] PASSED [ 37%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e17_fallo_del_almacen_al_crear PASSED                                       [ 37%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e18_la_creacion_no_expone_el_contenido_en_las_trazas PASSED                 [ 38%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e5_duplicado_abierto_ignora_resueltos PASSED                                [ 38%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.1-otra-clave] PASSED [ 38%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.2-coincidente-resuelto] PASSED [ 39%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.3-sin-clave] PASSED [ 39%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.4-sin-clasificar] PASSED [ 39%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e8_creaciones_simultaneas_del_mismo_problema PASSED                         [ 39%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e22_ni_la_antiguedad_ni_la_recurrencia_impiden_el_aviso PASSED              [ 40%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e23_un_creado_ya_resuelto_no_genera_avisos_en_otros PASSED                  [ 40%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e2_el_incidente_sobrevive_al_reinicio PASSED                                [ 40%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e9_sla_de_un_incidente_activo PASSED                                        [ 40%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e10_reconstruccion_del_sla_a_un_instante_pasado[E10.1-antes-del-cierre] PASSED [ 41%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e10_reconstruccion_del_sla_a_un_instante_pasado[E10.2-despues-del-cierre] PASSED [ 41%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e11_paridad_cli_create_y_sla[E11.1-registrar] PASSED                        [ 41%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e11_paridad_cli_create_y_sla[E11.2-auditar] PASSED                          [ 41%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e12_sla_habil_determinista PASSED                                           [ 42%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e13_auditoria_incidente_inexistente PASSED                                  [ 42%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e14_auditoria_antes_de_la_creacion PASSED                                   [ 42%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e16_la_auditoria_no_modifica_datos_ni_expone_contenido PASSED               [ 43%]
tests/test_spec_003_lifecycle_sla.py::test_sc006_crear_y_auditar_con_diez_mil_abiertos_en_menos_de_un_segundo PASSED       [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e1_health_200 PASSED                                                       [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e1_health_200_con_el_almacen_por_defecto PASSED                            [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e2_cli_health_ok PASSED                                                    [ 44%]
tests/test_spec_004_runtime_health.py::test_bdd_e3_health_503_con_doble PASSED                                             [ 44%]
tests/test_spec_004_runtime_health.py::test_bdd_e4_cli_health_unavailable_con_doble PASSED                                 [ 44%]
tests/test_spec_004_runtime_health.py::test_bdd_e4_cli_health_unavailable_al_consultar PASSED                              [ 44%] 
tests/test_spec_004_runtime_health.py::test_bdd_e5_recuperacion_sin_reinicio PASSED                                        [ 45%]
tests/test_spec_004_runtime_health.py::test_bdd_e6_liveness_sin_cambios PASSED                                             [ 45%]
tests/test_spec_004_runtime_health.py::test_health_metodo_no_permitido PASSED                                              [ 45%]
tests/test_spec_004_runtime_health.py::test_rnf006_registro_solo_cambios_de_estado PASSED                                  [ 45%]
tests/test_spec_004_runtime_health.py::test_fr004_check_health_que_lanza_es_unavailable PASSED                             [ 46%] 
tests/test_spec_004_runtime_health.py::test_bdd_e7_sin_database_url_usa_memoria[sin_variable] PASSED                       [ 46%]
tests/test_spec_004_runtime_health.py::test_bdd_e7_sin_database_url_usa_memoria[vacia] PASSED                              [ 46%]
tests/test_spec_004_runtime_health.py::test_bdd_e8_sqlite_archivo PASSED                                                   [ 47%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[summary-mysql://u:secreto@h/db-mysql] PASSED      [ 47%] 
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[summary-postgres://u:secreto@h/db-postgres] PASSED [ 47%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[summary-texto-desconocido] PASSED                 [ 47%] 
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[health-mysql://u:secreto@h/db-mysql] PASSED       [ 48%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[health-postgres://u:secreto@h/db-postgres] PASSED [ 48%] 
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[health-texto-desconocido] PASSED                  [ 48%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[save_incident-sqlite] PASSED         [ 48%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[save_incident-postgresql] PASSED     [ 49%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[add_incident-sqlite] PASSED          [ 49%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[add_incident-postgresql] PASSED      [ 49%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[get_incident-sqlite] PASSED          [ 50%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[get_incident-postgresql] PASSED      [ 50%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[find_open_duplicates-sqlite] PASSED  [ 50%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[find_open_duplicates-postgresql] PASSED [ 50%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[list_active_incidents-sqlite] PASSED [ 51%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[list_active_incidents-postgresql] PASSED [ 51%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[check_health-sqlite] PASSED          [ 51%] 
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[check_health-postgresql] PASSED      [ 51%]
tests/test_spec_004_runtime_health.py::test_bdd_e4_camino_real_puerto_muerto PASSED                                        [ 52%]
tests/test_spec_004_runtime_health.py::test_bdd_e17_arranque_degradado_rapido PASSED                                       [ 52%]
tests/test_spec_004_runtime_health.py::test_url_postgres_mal_formada PASSED                                                [ 52%] 
tests/test_spec_004_runtime_health.py::test_c9_check_health_con_el_almacen_caido PASSED                                    [ 52%]
tests/test_spec_004_runtime_health.py::test_c11_error_del_driver_no_cruza_el_puerto PASSED                                 [ 53%]
tests/test_spec_004_runtime_health.py::test_c1_save_incident_reemplaza[sqlite] PASSED                                      [ 53%]
tests/test_spec_004_runtime_health.py::test_c1_save_incident_reemplaza[postgresql] SKIPPED (INCIDENTOPS_TEST_POSTGRES_...) [ 53%] 
tests/test_spec_004_runtime_health.py::test_c2_add_incident_con_id_existente[sqlite] PASSED                                [ 54%]
tests/test_spec_004_runtime_health.py::test_c2_add_incident_con_id_existente[postgresql] SKIPPED (INCIDENTOPS_TEST_POS...) [ 54%] 
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[sqlite-save_incident] PASSED                         [ 54%]
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[sqlite-add_incident] PASSED                          [ 54%]
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[postgresql-save_incident] SKIPPED (INCIDENTOPS_T...) [ 55%] 
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[postgresql-add_incident] SKIPPED (INCIDENTOPS_TE...) [ 55%] 
tests/test_spec_004_runtime_health.py::test_c4_get_incident_inexistente[sqlite] PASSED                                     [ 55%]
tests/test_spec_004_runtime_health.py::test_c4_get_incident_inexistente[postgresql] SKIPPED (INCIDENTOPS_TEST_POSTGRES...) [ 55%] 
tests/test_spec_004_runtime_health.py::test_c5_ida_y_vuelta_de_instantes[sqlite] PASSED                                    [ 56%]
tests/test_spec_004_runtime_health.py::test_c5_ida_y_vuelta_de_instantes[postgresql] SKIPPED (INCIDENTOPS_TEST_POSTGRE...) [ 56%] 
tests/test_spec_004_runtime_health.py::test_c6_activos_por_estado_y_componente[sqlite] PASSED                              [ 56%]
tests/test_spec_004_runtime_health.py::test_c6_activos_por_estado_y_componente[postgresql] SKIPPED (INCIDENTOPS_TEST_P...) [ 56%] 
tests/test_spec_004_runtime_health.py::test_c7_duplicados_abiertos_en_orden_por_bytes[sqlite] PASSED                       [ 57%]
tests/test_spec_004_runtime_health.py::test_c7_duplicados_abiertos_en_orden_por_bytes[postgresql] SKIPPED (INCIDENTOPS...) [ 57%] 
tests/test_spec_004_runtime_health.py::test_c8_check_health_disponible[sqlite] PASSED                                      [ 57%]
tests/test_spec_004_runtime_health.py::test_c8_check_health_disponible[postgresql] SKIPPED (INCIDENTOPS_TEST_POSTGRES_...) [ 58%] 
tests/test_spec_004_runtime_health.py::test_c10_siembra_unica SKIPPED (INCIDENTOPS_TEST_POSTGRES_URL no está definida:...) [ 58%] 
tests/test_spec_004_runtime_health.py::test_bdd_e9_postgresql_persiste_entre_procesos SKIPPED (INCIDENTOPS_TEST_POSTGR...) [ 58%] 
tests/test_spec_004_runtime_health.py::test_bdd_e11_paridad_byte_a_byte SKIPPED (INCIDENTOPS_TEST_POSTGRES_URL no está...) [ 58%] 
tests/test_spec_004_runtime_health.py::test_dockerfile_estructura PASSED                                                   [ 59%] 
tests/test_spec_004_runtime_health.py::test_dockerignore_entradas_del_contrato PASSED                                      [ 59%] 
tests/test_spec_004_runtime_health.py::test_compose_estructura PASSED                                                      [ 59%] 
tests/test_spec_004_runtime_health.py::test_compose_config_valida PASSED                                                   [ 59%]
tests/test_spec_004_runtime_health.py::test_bdd_e12_entorno_nuevo PASSED                                                   [ 60%]
tests/test_spec_004_runtime_health.py::test_bdd_e13_persistencia_tras_reinicio PASSED                                      [ 60%]
tests/test_spec_004_runtime_health.py::test_bdd_e14_caida_de_la_base PASSED                                                [ 60%]
tests/test_spec_004_runtime_health.py::test_bdd_e15_exposicion_minima PASSED                                               [ 60%]
tests/test_spec_004_runtime_health.py::test_bdd_e16_imagen_limpia PASSED                                                   [ 61%]
tests/test_spec_004_runtime_health.py::test_bdd_e17_arranque_degradado PASSED                                              [ 61%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[triage] PASSED                                [ 61%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[summary] PASSED                               [ 62%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[summary-filtro-utc] PASSED                    [ 62%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[sla] PASSED                                   [ 62%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[create] PASSED                                [ 62%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[health] PASSED                                [ 63%]
tests/test_spec_005_mcp_channel.py::test_fr012_salida_estructurada_sin_envoltorio PASSED                                   [ 63%]
tests/test_spec_005_mcp_channel.py::test_bdd_e2_registro_visible_en_la_misma_sesion PASSED                                 [ 63%]
tests/test_spec_005_mcp_channel.py::test_bdd_e3_registro_avisa_duplicados PASSED                                           [ 63%]
tests/test_spec_005_mcp_channel.py::test_bdd_e4_triaje_no_depende_del_almacen PASSED                                       [ 64%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[evaluate_incident_sla-arguments0-incident_not_found-incident_id] PASSED [ 64%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[evaluate_incident_sla-arguments1-invalid_timestamp-reference_time] PASSED [ 64%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[evaluate_incident_sla-arguments2-reference_before_creation-reference_time] PASSED [ 64%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[get_active_incidents_summary-arguments3-invalid_payload-component] PASSED [ 65%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[get_active_incidents_summary-arguments4-invalid_timestamp-reference_time] PASSED [ 65%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[triage_incident-arguments5-invalid_payload-reports[0].raw_text] PASSED [ 65%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[triage_incident-arguments6-invalid_payload-incident_id] PASSED [ 66%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments7-invalid_payload-title] PASSED [ 66%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments8-invalid_payload-raw_text] PASSED [ 66%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments9-invalid_payload-incident_id] PASSED [ 66%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments10-invalid_timestamp-created_at] PASSED [ 67%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments11-incident_id_conflict-incident_id] PASSED [ 67%]
tests/test_spec_005_mcp_channel.py::test_fr011_argumento_obligatorio_ausente PASSED                                        [ 67%]
tests/test_spec_005_mcp_channel.py::test_bdd_e6_almacen_caido_es_database_unavailable[evaluate_incident_sla-arguments0] PASSED [ 67%]
tests/test_spec_005_mcp_channel.py::test_bdd_e6_almacen_caido_es_database_unavailable[get_active_incidents_summary-arguments1] PASSED [ 68%]
tests/test_spec_005_mcp_channel.py::test_bdd_e7_fallo_inesperado_sin_detalles PASSED                                       [ 68%]
tests/test_spec_005_mcp_channel.py::test_bdd_e8_sonda_unavailable_como_resultado PASSED                                    [ 68%]
tests/test_spec_005_mcp_channel.py::test_rnf001_fuente_sin_print_ni_stdout PASSED                                          [ 68%]
tests/test_spec_005_mcp_channel.py::test_rnf003_fuente_sin_imports_prohibidos PASSED                                       [ 69%] 
tests/test_spec_005_mcp_channel.py::test_rnf002_registros_solo_con_metadatos PASSED                                        [ 69%]
tests/test_spec_005_mcp_channel.py::test_bdd_e9_stdout_solo_protocolo PASSED                                               [ 69%]
tests/test_spec_005_mcp_channel.py::test_bdd_e10_configuracion_invalida_sale_con_4 PASSED                                  [ 70%]
tests/test_spec_005_mcp_channel.py::test_bdd_e11_herramientas_descritas_por_completo PASSED                                [ 70%]
tests/test_spec_005_mcp_channel.py::test_bdd_e12_solo_el_registro_es_escritura PASSED                                      [ 70%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e1_redaccion_distinta_es_posible_duplicado PASSED                     [ 70%] 
tests/test_spec_006_semantic_duplicates.py::test_bdd_e2_resuelto_no_se_propone PASSED                                      [ 71%] 
tests/test_spec_006_semantic_duplicates.py::test_bdd_e3_sin_autopropuesta_ni_repeticion PASSED                             [ 71%] 
tests/test_spec_006_semantic_duplicates.py::test_bdd_e4_bajo_umbral_sin_propuesta PASSED                                   [ 71%] 
tests/test_spec_006_semantic_duplicates.py::test_bdd_e5_orden_y_tope PASSED                                                [ 71%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e6_paridad_de_canales PASSED                                          [ 72%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e7_sin_configuracion_desactivada PASSED                               [ 72%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e8_fallo_semantico_no_rompe_registro[index] PASSED                    [ 72%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e8_fallo_semantico_no_rompe_registro[search] PASSED                   [ 72%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e9_sonda_independiente PASSED                                         [ 73%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e10_esquema_idempotente SKIPPED (INCIDENTOPS_TEST_PGVECTOR_URL ni...) [ 73%] 
tests/test_spec_006_semantic_duplicates.py::test_bdd_e11_reindexar_reemplaza SKIPPED (INCIDENTOPS_TEST_PGVECTOR_URL ni...) [ 73%] 
tests/test_spec_006_semantic_duplicates.py::test_bdd_e12_conformidad_con_doble SKIPPED (INCIDENTOPS_TEST_PGVECTOR_URL ...) [ 74%] 
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments0] PASSED                 [ 74%] 
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments1] PASSED                 [ 74%] 
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments2] PASSED                 [ 74%] 
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments3] PASSED                 [ 75%] 
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments4] PASSED                 [ 75%] 
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments5] PASSED                 [ 75%] 
tests/test_spec_006_semantic_duplicates.py::test_fr010_tabla_cli_muestra_similares PASSED                                  [ 75%]
tests/test_spec_006_semantic_duplicates.py::test_fr016_dimension_distinta_de_768 PASSED                                    [ 76%] 
tests/test_spec_006_semantic_duplicates.py::test_rnf003_puertos_runtime_checkable PASSED                                   [ 76%] 
tests/test_spec_006_semantic_duplicates.py::test_rnf005_sqlite_no_carga_pgvector_ni_langchain PASSED                       [ 76%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e1_candidato_confirmado_se_propone PASSED                            [ 77%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e2_falso_positivo_se_descarta PASSED                                 [ 77%] 
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e2_orden_de_los_confirmados PASSED                                   [ 77%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e3_llm_no_inventa_ids PASSED                                         [ 77%] 
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e4_senal_exacta_independiente PASSED                                 [ 78%] 
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e5_sin_candidatos_sin_llm PASSED                                     [ 78%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e6_fallo_vectorial_respaldo PASSED                                   [ 78%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e7_excepcion_llm_respaldo PASSED                                     [ 78%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e8_timeout_llm_respaldo PASSED                                       [ 79%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e9_sin_clave_respaldo PASSED                                         [ 79%] 
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e10_servicio_indexa_una_vez PASSED                                   [ 79%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e11_fallo_al_indexar_no_aborta PASSED                                [ 79%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e12_compatibilidad_semana_2 PASSED                                   [ 80%] 
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e13_herramienta_con_snippet PASSED                                   [ 80%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments0-query] PASSED                      [ 80%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments1-query] PASSED                      [ 81%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments2-limit] PASSED                      [ 81%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments3-limit] PASSED                      [ 81%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments4-limit] PASSED                      [ 81%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e15_sin_almacen_vectorial PASSED                                     [ 82%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e16_herramienta_descrita PASSED                                      [ 82%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e17_composicion_langgraph PASSED                                     [ 82%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e18_composicion_respaldo[sqlite] PASSED                              [ 82%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e18_composicion_respaldo[sqlite-con-clave] PASSED                    [ 83%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e18_composicion_respaldo[postgres-sin-clave] PASSED                  [ 83%]
tests/test_spec_007_langgraph_duplicates.py::test_fr008_heuristico_conforme_al_puerto PASSED                               [ 83%] 
tests/test_spec_007_langgraph_duplicates.py::test_fr012_snippet_paridad_postgres SKIPPED (Define INCIDENTOPS_TEST_PGVE...) [ 83%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e19_caida_parafraseada_p0 PASSED                                         [ 84%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e20_alias_componente PASSED                                              [ 84%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e21_exposicion_lenguaje_negocio PASSED                                   [ 84%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e22_urgencia_no_eleva PASSED                                             [ 85%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e23_negacion_no_es_caida PASSED                                          [ 85%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e24_contexto_previo PASSED                                               [ 85%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e25_contexto_no_fabrica_duplicados PASSED                                [ 85%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e26_contexto_vacio PASSED                                                [ 86%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e27_argumentos_recuperacion PASSED                                       [ 86%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e28_proveedor_caido_respaldo PASSED                                      [ 86%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e29_proveedor_lento PASSED                                               [ 86%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[severidad-inexistente] PASSED                     [ 87%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[componente-desconocido] PASSED                    [ 87%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[impacto-desconocido] PASSED                       [ 87%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[demasiadas-notas] PASSED                          [ 87%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[falta-campo] PASSED                               [ 88%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[campo-sobrante] PASSED                            [ 88%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[tipo-invalido] PASSED                             [ 88%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[texto] PASSED                                     [ 89%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[nulo] PASSED                                      [ 89%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[lista] PASSED                                     [ 89%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e31_sin_credenciales_linea_base[sin-definir] PASSED                      [ 89%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e31_sin_credenciales_linea_base[sqlite-con-clave] PASSED                 [ 90%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e31_sin_credenciales_linea_base[postgres-clave-vacia] PASSED             [ 90%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e32_clave_vacia_respaldo PASSED                                          [ 90%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e33_contexto_caido PASSED                                                [ 90%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e33_contexto_lento PASSED                                                [ 91%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e34_paridad_canales PASSED                                               [ 91%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e35_linea_base_intacta PASSED                                            [ 91%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e36_lote_sin_correlacion PASSED                                          [ 91%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e37_instruccion_embebida PASSED                                          [ 92%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e38_suelo_de_criticidad PASSED                                           [ 92%] 
tests/test_spec_007_langgraph_triage.py::test_bdd_e39_entradas_invalidas PASSED                                            [ 92%]
tests/test_spec_007_langgraph_triage.py::test_fr015_puerto_minimo PASSED                                                   [ 93%] 
tests/test_spec_007_langgraph_triage.py::test_fr018_creacion_usa_clasificador PASSED                                       [ 93%] 
tests/test_spec_007_langgraph_triage.py::test_fr026_composicion_agente PASSED                                              [ 93%]
tests/test_spec_007_langgraph_triage.py::test_fr021_plazo_http_del_proveedor PASSED                                        [ 93%] 
tests/test_spec_007_langgraph_triage.py::test_fr021_prompt_escala_p0_p1 PASSED                                             [ 94%] 
tests/test_spec_007_langgraph_triage.py::test_fr027_ruta_alias PASSED                                                      [ 94%]
tests/test_spec_007_langgraph_triage.py::test_fr028_alias_componente PASSED                                                [ 94%]
tests/test_spec_007_langgraph_triage.py::test_rnf015_concurrencia PASSED                                                   [ 94%]
tests/test_spec_007_langgraph_triage.py::test_rnf010_registro_sin_texto PASSED                                             [ 95%] 
tests/test_spec_007_langgraph_triage.py::test_fr024_nota_semantica_acotada PASSED                                          [ 95%]
tests/test_week3_mcp_and_dedup_agent.py::test_dobles_cumplen_los_puertos PASSED                                            [ 95%] 
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_src_sin_errores_de_fronteras PASSED                                     [ 95%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/domain/_sonda_week3.py-import langgraph\n] PASSED [ 96%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/domain/_sonda_week3.py-import sqlite3\n] PASSED [ 96%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/application/_sonda_week3.py-from src.adapters.outbound import clock\n] PASSED [ 96%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/adapters/inbound/_sonda_week3.py-import langgraph\n] PASSED [ 97%]
tests/test_week3_mcp_and_dedup_agent.py::test_duplicado_parafraseado_inc_3101_vs_3102 PASSED                               [ 97%]
tests/test_week3_mcp_and_dedup_agent.py::test_la_parafrasis_no_es_un_simple_solapamiento_de_palabras PASSED                [ 97%] 
tests/test_week3_mcp_and_dedup_agent.py::test_falso_positivo_redis_rechazado_por_el_llm PASSED                             [ 97%] 
tests/test_week3_mcp_and_dedup_agent.py::test_cortocircuito_sin_candidatos_no_llama_al_llm[indice-vacio] PASSED            [ 98%]
tests/test_week3_mcp_and_dedup_agent.py::test_cortocircuito_sin_candidatos_no_llama_al_llm[sin-parecidos] PASSED           [ 98%]
tests/test_week3_mcp_and_dedup_agent.py::test_respaldo_automatico_cuando_el_llm_falla[excepcion] PASSED                    [ 98%]
tests/test_week3_mcp_and_dedup_agent.py::test_respaldo_automatico_cuando_el_llm_falla[tiempo-agotado] PASSED               [ 98%]
tests/test_week3_mcp_and_dedup_agent.py::test_respaldo_conserva_la_senal_exacta PASSED                                     [ 99%] 
tests/test_week3_mcp_and_dedup_agent.py::test_mcp_create_incident_propone_el_duplicado_parafraseado PASSED                 [ 99%]
tests/test_week3_mcp_and_dedup_agent.py::test_mcp_search_similar_incidents_encuentra_ambas_redacciones PASSED              [ 99%]
tests/test_week3_mcp_and_dedup_agent.py::test_mcp_search_similar_incidents_errores PASSED                                  [100%]

========================================== 358 passed, 16 skipped in 257.93s (0:04:17) ========================================== 
```
### 3.2 Conexión `/mcp` y Respuestas en Conversación Separada de OpenCode
```text
[
Promt: "Usa exclusivamente las herramientas MCP de `incidentops` para ejecutar estos registros
secuenciales con las herramientas descritas en cada una y muéstrame la respuesta JSON exacta de cada una:

1. create_incident — "URGENTE: El gateway de pagos devuelve HTTP 502 Bad Gateway en todas las transacciones con tarjeta."
2. create_incident — "Los usuarios no logran finalizar compras con tarjeta en el checkout de la tienda web; toda la facturación está caída desde hace 15 minutos."
3. triage_incident — "Mi usuario personal quedó bloqueado tras 3 intentos fallidos y necesito entrar hoy mismo para descargar mi certificado." (La regla vieja lo marcaba P0 ; verifica si el agente asigna P2 y Security-IAM ).
4. triage_incident — "Al cambiar el parámetro tenant_id en el endpoint de facturas PDF se muestran documentos financieros de otras empresas." (La regla vieja lo marcaba P3 ; verifica si el agente detecta P0 / P1 y Security-IAM o Backend-Core ).
5. triage_incident — "Sigue fallando el cobro en carrito para clientes retail, mismo síntoma en checkout."
    
Respuesta: Ejecuté los cinco registros en orden. Las dos llamadas a create_incident guardaron incidentes nuevos de verdad: INC-54D23267 e INC-F12EA5BA. Las otras tres solo clasifican y no guardan nada.

1. create_incident

{"incident_id":"INC-54D23267","title":"Gateway de pagos devuelve HTTP 502 en transacciones con tarjeta","status":"OPEN","created_at":"2026-12-01T12:33:41-05:00","resolved_at":null,"severity":"P0","component":"payment-gateway","recommended_team":"Backend-Core","action":"escalate_24x7","duplicate_group_key":"payment-availability","analysis":["1. Radio de afectación: Potencialmente global: el reporte describe afectación de múltiples clientes/comercios.","2. Impacto funcional: Servicio reportado como indisponible (HTTP 502).","3. Riesgo de seguridad/disponibilidad: Alto: operación crítica de negocio detenida; pérdida potencial de ingresos.","4. Nota léxica: \"urgente\" expresa urgencia subjetiva; no altera la severidad, que se decide por impacto.","5. Detección de duplicidad: no hay reportes que describan el mismo evento ni una causa raíz compartida.","6. Decisión de agrupación: mantener como incidente independiente.","7. Severidad: P0 por lectura semántica del reporte.","8. Enrutamiento: payment-gateway → guardia Backend-Core.","9. Lectura semántica: Se reporta indisponibilidad global de un servicio crítico de cobro. El servicio devuelve error 502 en todas las transacciones. Corresponde a…"],"is_duplicate":true,"duplicate_of":["INC-2001"],"possible_duplicates":[],"semantic_search":"enabled"}
2. create_incident

{"incident_id":"INC-F12EA5BA","title":"Checkout web no permite finalizar compras con tarjeta; facturación caída","status":"OPEN","created_at":"2026-12-01T12:33:47-05:00","resolved_at":null,"severity":"P0","component":"payment-gateway","recommended_team":"Backend-Core","action":"escalate_24x7","duplicate_group_key":"payment-availability","analysis":["1. Radio de afectación: Indeterminado con la información disponible.","2. Impacto funcional: Servicio reportado como indisponible.","3. Riesgo de seguridad/disponibilidad: Alto: operación crítica de negocio detenida; pérdida potencial de ingresos.","4. Detección de duplicidad: no hay reportes que describan el mismo evento ni una causa raíz compartida.","5. Decisión de agrupación: mantener como incidente independiente.","6. Severidad: P0 por lectura semántica del reporte.","7. Enrutamiento: payment-gateway → guardia Backend-Core.","8. Lectura semántica: Se reporta la indisponibilidad global del servicio crítico de cobro y pagos. Los usuarios no pueden finalizar compras con tarjeta en el chec…"],"is_duplicate":true,"duplicate_of":["INC-2001","INC-54D23267"],"possible_duplicates":[],"semantic_search":"enabled"}
3. triage_incident

{"results":[{"severity":"P2","component":"auth-identity","recommended_team":"Security-IAM","action":"restore_account","duplicate_type":"none","duplicate_group_key":"auth-availability","merge":false,"analysis":["1. Radio de afectación: Una cuenta individual; sin evidencia de afectación a otros usuarios.","2. Impacto funcional: El usuario no puede acceder a su cuenta ni completar su actividad.","3. Riesgo de seguridad/disponibilidad: Sin evidencia de vulnerabilidad; el bloqueo puede responder a la política de autenticación.","4. Nota léxica: \"hoy mismo\" expresa urgencia subjetiva; no altera la severidad, que se decide por impacto.","5. Detección de duplicidad: no hay reportes que describan el mismo evento ni una causa raíz compartida.","6. Decisión de agrupación: mantener como incidente independiente.","7. Severidad: P2 por lectura semántica del reporte.","8. Enrutamiento: auth-identity → guardia Security-IAM.","9. Lectura semántica: El reporte describe el bloqueo de un único usuario en el servicio de autenticación. No afecta a la disponibilidad global de la plataforma ni…"],"strategy":"langgraph_agent","similar_incident_ids":["INC-F12EA5BA","INC-54D23267"]}]}
4. triage_incident

{"results":[{"severity":"P0","component":"security-tenant-isolation","recommended_team":"Security-IAM","action":"contain_security_breach","duplicate_type":"none","duplicate_group_key":"security-availability","merge":false,"analysis":["1. Radio de afectación: Indeterminado con la información disponible.","2. Impacto funcional: No determinado.","3. Riesgo de seguridad/disponibilidad: Sin riesgo de seguridad ni de disponibilidad demostrado.","4. Detección de duplicidad: no hay reportes que describan el mismo evento ni una causa raíz compartida.","5. Decisión de agrupación: mantener como incidente independiente.","6. Severidad: P0 por lectura semántica del reporte.","7. Enrutamiento: security-tenant-isolation → guardia Security-IAM.","8. Lectura semántica: Se reporta exposición de datos financieros entre organizaciones al alterar parámetros. Este tipo de brecha de seguridad cumple estrictamente…"],"strategy":"langgraph_agent","similar_incident_ids":["INC-F12EA5BA","INC-54D23267"]}]}
5. triage_incident

{"results":[{"severity":"P0","component":"payment-gateway","recommended_team":"Backend-Core","action":"escalate_24x7","duplicate_type":"none","duplicate_group_key":"payment-availability","merge":false,"analysis":["1. Radio de afectación: Indeterminado con la información disponible.","2. Impacto funcional: No determinado.","3. Riesgo de seguridad/disponibilidad: Sin riesgo de seguridad ni de disponibilidad demostrado.","4. Detección de duplicidad: no hay reportes que describan el mismo evento ni una causa raíz compartida.","5. Decisión de agrupación: mantener como incidente independiente.","6. Severidad: P0 por lectura semántica del reporte.","7. Enrutamiento: payment-gateway → guardia Backend-Core.","8. Lectura semántica: Se reporta la indisponibilidad global del servicio crítico de cobro y checkout. El impacto afecta directamente a las transacciones de pago.…"],"strategy":"langgraph_agent","similar_incident_ids":["INC-F12EA5BA","INC-54D23267"]}]}

Promt: "ayudame a completar la siguiente tabla en markdown y corriendo las pruebas de forma deterministicas

| Caso | Descripción Resumida | Clasificación Esperada | Salida `triage_rules.py` (Heurística) | Salida `LangGraphTriageAgent` (vía MCP) | `strategy` & `similar_incident_ids` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | 502 gateway de pagos | | P0| | |
| **2** | Checkout caído sin `"502"` | |P0 | | |
| **3** | Cuenta personal bloqueada `"hoy"` | |P2 | | |
| **4** | Fuga entre empresas (`tenant_id`) | |P0 | | |
| **5** | Cobro en carrito (similitud histórica) | |P0 | | |
| **6** | Ejecución sin `GEMINI_API_KEY` (*Fallback*) | | | | |"

Respuesta:
| Caso | Descripción Resumida | Clasificación Esperada | Salida `triage_rules.py` (Heurística) | Salida `LangGraphTriageAgent` (vía MCP) | `strategy` & `similar_incident_ids` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 6    | Ejecución sin GEMINI_API_KEY (Fallback) | Mismo resultado que las reglas, sin error | Igual que las filas 1–5 de la columna heurística (P0, P2, P2, P3, P3)                                       | Agente con api_key="": no tiene proveedor de IA (has_verdict_provider=false) y da exactamente el resultado de las reglas en los 5 casos | Agente sin clave: heuristic_fallback · []. Servicio o CLI sin clave: heuristic · [] (exit 0)    |

Fila 6, agente directo: LangGraphTriageAgent(..., api_key="") sobre los 5 casos, con una búsqueda semántica falsa que no devuelve nada. Así se fuerza el respaldo de reglas.
Fila 6, CLI: cli triage --format json con GEMINI_API_KEY y DATABASE_URL vacíos, sobre el caso 5. Sin clave, el servicio usa directamente las reglas, por eso dice heuristic y no heuristic_fallback

]
```