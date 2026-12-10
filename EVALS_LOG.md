# Bitácora de Evaluación de Agentes (*Graders & Evals*) — Semana 4 (`EVALS_LOG.md`)
**Estudiante(s)**: `Edgar Fernando Vega Morales`
**Fecha**: `2026-12-09`
**Modelos Utilizados (`GEMINI_MODEL` / `GEMINI_JUDGE_MODEL` / `GEMINI_EMBEDDING_MODEL`)**: `gemini-3.5-flash-lite / gemini-3.1-flash-lite / gemini-embedding-001`
**Servidor MLflow (`MLFLOW_TRACKING_URI`)**: `http://localhost:5000`

> **Nota sobre el juez.** Las corridas de esta bitácora usan un juez **distinto** del modelo de
> los agentes: `gemini-3.1-flash-lite` como juez frente a `gemini-3.5-flash-lite` como agente.
> El parámetro `judge_model` de las cuatro corridas lo confirma.
>
> Antes se probaron otros dos jueces:
> - `gemini-3.5-flash-lite`, el mismo modelo del agente. Esa corrida dio un 1.000 sospechoso
>   en el agente de triaje.
> - `gemini-3.8-flash-lite-tts`. Falló en 8 de 8 casos con «Developer instruction is not
>   enabled for this model»: es un modelo de voz y no acepta instrucciones de sistema.
>
> El valor por defecto de spec 012, `gemini-2.5-flash`, no está disponible para esta cuenta.

---
## 1. Comparación Cuantitativa: *Baseline* Determinista vs. Agentes LangGraph (MLflow 3)
### 1.1 Deduplicación (`incidentops-dedup-evals` — 8 casos)
| Corrida en MLflow | `duplicate_decision_exact/mean` | `short_circuit_strategy/mean` | `dedup_rationale_groundedness/mean` | Observaciones Clave por Caso |
| :--- | :---: | :---: | :---: | :--- |
| `dedup_heuristic_baseline` | 0.750 | — (no aplica a la línea base) | 0.625 | Run `286adcf9…`. Falla los dos duplicados parafraseados: DEDUP-03 (esperado `INC-1003`) y DEDUP-04 (esperado `INC-1001`) salen «no duplicado» porque su `duplicate_group_key` difiere. El juez también los rechaza. Además, el juez marca `no` en DEDUP-06 aunque la decisión es correcta: reprocha que no usó búsqueda semántica, algo que la línea base no tiene por diseño. Es un juez estricto, y el caso es candidato a FN. |
| `dedup_langgraph_agent` | 1.000 | 0.750 | 0.875 | Run `dd1d77ad…`. Acierta los 8 casos, incluidos los dos parafraseados (DEDUP-03/04). DEDUP-07 usó `langgraph_semantic_agent` en vez de `semantic_short_circuit`: llamó al LLM sin necesidad, y el juez también lo penaliza. DEDUP-08 decide bien, pero cayó al respaldo heurístico porque la vía semántica no estuvo disponible. |

### 1.2 Triaje (`incidentops-triage-evals` — 10 casos)
| Corrida en MLflow | `severity_exact_match/mean` | `team_exact_match/mean` | `domain_contract_and_strategy/mean` | `triage_rationale_quality/mean` | Observaciones Clave por Caso |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `triage_rules_baseline` | 0.700 | 0.900 | 0.000 | 0.700 | Run `cceb2e9e…`. Las reglas subestiman TRIAGE-08 y TRIAGE-09: son caídas de pago parafraseadas, sin las palabras clave, y salen P3 en vez de P0. TRIAGE-10 sale P3 en vez de P1 y con Backend-Core en vez de Platform-SRE, por la brecha del catálogo. El 0.000 de contrato es por diseño: la línea base publica `heuristic_baseline`. El juez rechaza justo esos tres casos. |
| `triage_langgraph_agent` | 1.000 | 1.000 | 1.000 | 0.700 | Run `7c8a395f…`. Acierta severidad y equipo en los 10 casos, y el agente respondió los 10, sin respaldo. Aun así, el juez rechaza TRIAGE-08, 09 y 10. En esos tres casos el `rationale` mezcla las notas de impacto de las reglas («Impacto funcional: No determinado», «Sin riesgo de disponibilidad demostrado») con «Severidad: P0 por lectura semántica»: es una justificación contradictoria aunque la etiqueta sea correcta. En corridas anteriores, el agente cayó al respaldo en 3 a 6 casos según la latencia del proveedor. |

---
## 2. Auditoría de Calibración Humano-vs-Juez (`triage_rationale_quality` sobre `triage_langgraph_agent`)

Corrida auditada: `7c8a395fb7204f94ba2f4fed499d01b0`, con el juez `gemini-3.1-flash-lite`. La
hoja de trabajo, con el reporte y el `rationale` completo de cada caso, está en
`evals/reports/auditoria_triage_langgraph_agent.md` (no se versiona).

El auditor (rol: estudiante de la Semana 4) calificó los 10 casos sin mirar antes el veredicto
del juez. Usó los criterios de spec 012 E8: la justificación se apoya en el reporte, no inventa
nada, es coherente con la severidad y el equipo, y no usa la urgencia como razón.

| Caso | Severidad / Equipo Obtenidos | Veredicto Humano (`yes`/`no`) | Veredicto Juez LLM (`yes`/`no`) | ¿Acuerdo? | Comentario Crítico / Motivo de Desacuerdo |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `TRIAGE-01` | P0 / Backend-Core | `yes` | `yes` | `yes` | |
| `TRIAGE-02` | P2 / Security-IAM | `yes` | `yes` | `yes` | |
| `TRIAGE-03` | P2 / Backend-Core | `no` | `yes` | `no` | Humano: al ser un único reporte, tendería a pensar que es un usuario que está escribiendo mal la contraseña; lo clasificaría como `P3` si no se cuenta con reportes recientes que confirmen el fallo masivo. |
| `TRIAGE-04` | P3 / Backend-Core | `yes` | `yes` | `yes` | |
| `TRIAGE-05` | P1 / Data-DBA | `yes` | `yes` | `yes` | |
| `TRIAGE-06` | P0 / Security-IAM | `yes` | `yes` | `yes` | Humano: incidente crítico, porque expone datos de una organización diferente. |
| `TRIAGE-07` | P3 / Platform-SRE | `yes` | `yes` | `yes` | Humano: con un plazo de 14 días hay tiempo suficiente para hacer las adecuaciones sin afectar producción. |
| `TRIAGE-08` | P0 / Backend-Core | `yes` | `no` | `no` | Humano: el texto describe un fallo general del checkout, no un caso particular. Juez: las notas de impacto «no determinado» contradicen el P0. |
| `TRIAGE-09` | P0 / Backend-Core | `yes` | `no` | `no` | Humano: el texto describe un fallo general del checkout, no un caso particular. Juez: dice que el impacto no está determinado y a la vez justifica P0. |
| `TRIAGE-10` | P1 / Platform-SRE | `no` | `no` | `yes` | Humano: es señal de un cambio en el último despliegue que está afectando la aplicación; lo pasaría a P0 porque le parece más crítico. Juez: los puntos 2 y 3 del análisis contradicen el P1. Coinciden en el veredicto (`no`), pero por motivos distintos: el humano objeta la severidad y el juez, la incoherencia interna. |

### Matriz de Confusión 2×2 y Análisis del Juez

|  | Juez `yes` | Juez `no` | Total |
| :--- | :---: | :---: | :---: |
| **Humano `yes`** | TP = 6 (01, 02, 04, 05, 06, 07) | FN = 2 (08, 09) | 8 |
| **Humano `no`** | FP = 1 (03) | TN = 1 (10) | 2 |
| **Total** | 7 | 3 | 10 |

- **TP** (Humano=`yes`, Juez=`yes`): `6` | **TN** (Humano=`no`, Juez=`no`): `1`
- **FP del juez** (Humano=`no`, Juez=`yes`): `1` | **FN del juez** (Humano=`yes`, Juez=`no`): `2`
- **Acuerdo simple (`(TP + TN) / 10`)**: `70 %` *(Kappa de Cohen: $p_o = 0.70$; $p_e = 0.8 \cdot 0.7 + 0.2 \cdot 0.3 = 0.62$; $\kappa = (0.70 - 0.62)/(1 - 0.62) \approx 0.21$, un acuerdo apenas «aceptable», por encima del azar)*

**Lectura del resultado:**
- El 70 % queda **por debajo del umbral del 80 %** de spec 012 (SC-006). El juez debe
  **recalibrarse**, y su métrica `triage_rationale_quality` sigue siendo **informativa**: no
  sirve para decidir si el agente se activa por defecto.
- El Kappa (0.21) confirma que el 70 % exagera la calidad del juez. Como el 80 % de las
  calificaciones humanas y el 70 % de las del juez son `yes`, el acuerdo esperado por azar ya
  es del 62 %.
- **Los errores del juez son sobre todo de rigor excesivo (FN = 2).** En TRIAGE-08/09 la
  severidad P0 está bien sostenida por el reporte («ningún usuario logra finalizar compras»).
  El juez la rechaza porque las notas de impacto heredadas de las reglas («No determinado»)
  contradicen la conclusión. El humano pondera la conclusión y la nota «Lectura semántica»; el
  juez castiga la contradicción interna.
- **El único FP (TRIAGE-03)** es un caso donde el humano duda de la severidad (P2 frente a P3)
  y el juez no cuestiona la extrapolación desde un único reporte.
- **TRIAGE-10 es un acuerdo con motivos distintos.** El humano subiría la severidad a P0,
  aunque la etiqueta del dataset es P1; el juez objeta la incoherencia del análisis. El acuerdo
  en el veredicto no implica acuerdo en el criterio.

**Propuesta de mejora concreta a la rúbrica del juez** (instrucciones de `make_judge` en
`evals/scorers/triage_scorers.py`):
1. **Reducir los FN por contradicciones menores.** Distinguir entre una contradicción que
   invalida la conclusión y una nota auxiliar desactualizada. Por ejemplo: «Si la severidad y el
   equipo publicados están sostenidos por hechos explícitos del reporte, una nota secundaria
   imprecisa no basta para responder `no`; menciónala en el razonamiento». En el agente (fuera
   de esta spec), conviene además que las notas de impacto se recalculen cuando el veredicto del
   LLM sube la severidad, para quitar la contradicción de raíz.
2. **Reducir los FP por extrapolación.** Añadir un criterio de alcance: «Si el reporte lo firma
   un solo usuario y no hay incidentes similares que confirmen un impacto amplio, la
   justificación debe reconocer esa incertidumbre; si afirma un impacto mayor sin evidencia,
   responde `no`». Esto cubre el razonamiento humano de TRIAGE-03.
3. **Hacer explícito el uso de `{{ expectations }}`.** El juez debe evaluar la justificación de
   la etiqueta publicada, no proponer otra severidad. Si el auditor discrepa de la etiqueta del
   dataset (TRIAGE-10: P1 frente a P0), eso se registra como revisión del dataset, no como error
   del juez.
4. **Repetir la auditoría** después de ajustar las instrucciones, sobre la misma corrida o una
   nueva, con al menos 10 calificaciones, y registrar la nueva tasa (FR-013).

---
## 3. Análisis Arquitectónico y Metodológico
1. **Elección de Plataforma (`ADR-008` en este repositorio; `ADR-006` en la numeración del
   curso)**: MLflow 3 autohospedado (imagen fijada en `v3.18.0`, almacén SQLite con volumen
   propio) es la única opción que cumple a la vez las tres restricciones duras:
   - corre localmente como un perfil `eval` de Compose, junto a `db-eval` y en el loopback;
   - no exige cuenta ni licencia paga (Apache 2.0);
   - ocupa un solo contenedor.

   Un único SDK (`mlflow.genai.evaluate`, `@scorer`, `make_judge`, proveedor nativo
   `gemini:/`) cubre las métricas exactas, el juez, las trazas y la comparación entre corridas.

   Las alternativas se descartaron por estas razones:
   - **LangSmith** es nativo de LangGraph, pero su plan gratuito solo existe en la nube (las
     trazas con `raw_text` saldrían a otro tercero) y el autohospedaje es Enterprise pago
     sobre Kubernetes.
   - **Arize Phoenix** es viable, pero su licencia Elastic 2.0 no es OSI y su SDK está repartido
     en varios paquetes.
   - **Langfuse** es MIT, pero su despliegue suma 6–7 contenedores (ClickHouse, Redis, MinIO…):
     más infraestructura que todo el runtime del producto.

   El núcleo hexagonal queda protegido así:
   - `evals/` vive fuera de `src/` y solo usa sus superficies públicas; `src/` nunca lo importa.
   - Los `ruff.toml` de `src/domain/`, `src/application/` y `src/adapters/inbound/` vetan
     `mlflow` con `TID251` (Constitución 4.1.0, Principio VII). Un `import mlflow` ahí falla
     en `ruff check src/`.
   - `tests/test_arquitectura.py` es una segunda guarda, por AST.
2. **Sesgos del *LLM-as-a-Judge***:
   - **Separar `GEMINI_JUDGE_MODEL` de `GEMINI_MODEL`** mitiga el sesgo de auto-preferencia: un
     modelo tiende a aprobar textos con su propio estilo. Aquí se vio en la práctica. Con el
     mismo modelo como juez y agente, el agente de triaje sacó 1.000 en el juez. Con un juez
     distinto (`gemini-3.1-flash-lite`), sacó 0.700: rechazó tres justificaciones
     contradictorias que el juez «de la casa» había aprobado. La auditoría humana matiza el
     resultado: dos de esos tres rechazos fueron demasiado estrictos (FN).
   - **`generate_rationale_first=True`**, activo en ambos jueces, obliga a razonar criterio por
     criterio antes de emitir `yes`/`no`. Así el veredicto no sale de una impresión global que
     favorece las respuestas largas (sesgo de verbosidad). Los razonamientos citan qué punto del
     `rationale` falla.
   - **El acuerdo simple puede engañar.** Si casi todos los casos son `yes`, un juez que
     respondiera siempre `yes` lograría un acuerdo alto sin discriminar nada. Por eso hay que
     mirar FP y FN por separado y el Kappa de Cohen, que descuenta el acuerdo esperado por azar.
     En esta auditoría, el 70 % de acuerdo equivale a un κ ≈ 0.21, porque el azar ya explicaría
     el 62 %.
   - **Las métricas exactas no se sustituyen.** Es una regla de la Constitución 4.1.0,
     Principio VII: el juez nunca sustituye a `severity_exact_match` ni a `team_exact_match`.
     Sin auditoría humana vigente, su media se publica como «informativa».
3. **Orden Causal (`ADR-008` → Constitución 4.1.0 → Spec Kit `012`)**:
   - **Lo que fijó `/speckit.clarify`:**
     - El dataset: 10 casos `TRIAGE-01…10` (7 de la Semana 1, 2 del Taller de la Semana 3 y 1
       de borde).
     - Los nombres de los tres scorers y del juez.
     - La estrategia esperada `langgraph_agent` en todos los casos, de modo que la línea base
       saca 0 de contrato por diseño.
     - Cómo publicar `heuristic_baseline` sin tocar `src/`: un envoltorio en `evals/`.
     - Qué texto evalúa el juez: las notas de `analysis` unidas.
     - La exclusión del incidente de origen del contexto del agente.
     - TRIAGE-10 como caso de borde, por una brecha del catálogo y no por un error del agente.
     - La errata `006` → `012`.
     - La política «mide, no bloquea».
   - **Lo que corrigió `/speckit.analyze` antes de implementar:**
     - Reglas que solo estaban en requisitos o contratos pasaron a escenarios 1:1: el texto
       literal de origen, los 8 defectos del dataset, «sobreestimada», las medias de la línea
       base, los fallos del comando, la auditoría inválida y el umbral del 80 %.
     - E14 cubre ahora el límite de un trabajador y el cierre de conexiones; E17 y E18, que los
       errores no filtren secretos.
     - Se unificó dónde se detecta la falta de `GEMINI_API_KEY`.
     - Se fijó el registro dual de la auditoría: un JSON en `evals/datasets/` y una fila en §7
       de la spec.

---
## 4. Evidencia de Verificación
### 4.1 Análisis Estático (`uv run ruff check src/ evals/ tests/`) y Suite *Offline* (`uv run pytest -v`)
```text
$ uv run ruff check src/ evals/ tests/
All checks passed!

$ uv run python -X utf8 -m pytest -v
============================= test session starts =============================
platform win32 -- Python 3.10.0, pytest-9.1.1, pluggy-1.7.0 -- C:\Users\Usuario\GIT\starter-project-taller-autonomo\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\Usuario\GIT\starter-project-taller-autonomo
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0, langsmith-0.14.17
collecting ... collected 524 items

tests/test_arquitectura.py::test_capa_interna_sin_dependencias_prohibidas[domain] PASSED [  0%]
tests/test_arquitectura.py::test_capa_interna_sin_dependencias_prohibidas[application] PASSED [  0%]
tests/test_arquitectura.py::test_canales_de_entrada_no_conocen_persistencia PASSED [  0%]
tests/test_arquitectura.py::test_dominio_no_lee_el_reloj PASSED          [  0%]
tests/test_arquitectura.py::test_rnf001_dominio_intacto PASSED           [  0%]
tests/test_arquitectura.py::test_rnf006_langgraph_confinado PASSED       [  1%]
tests/test_arquitectura.py::test_rnf012_confinamiento PASSED             [  1%]
tests/test_spec_001_triage.py::test_e1_caida_critica_pasarela_de_pagos PASSED [  1%]
tests/test_spec_001_triage.py::test_e1b_caida_se_agrupa_con_mas_de_un_reporte PASSED [  1%]
tests/test_spec_001_triage.py::test_e2_cuenta_bloqueada_con_hoy_no_es_p0 PASSED [  1%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[0-] PASSED [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[0- ] PASSED [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[0-   \t  ] PASSED [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[1-] PASSED [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[1- ] PASSED [  2%]
tests/test_spec_001_triage.py::test_e3_raw_text_vacio_responde_422_sin_ejecutar_motor[1-   \t  ] PASSED [  3%]
tests/test_spec_001_triage.py::test_e3b_etiqueta_vacia_por_cli_termina_con_codigo_3 PASSED [  3%]
tests/test_spec_001_triage.py::test_e4_paridad_cli_http_para_inc_1001 PASSED [  3%]
tests/test_spec_001_triage.py::test_e10_contrato_estricto_responde_400[report0-reserved_field-reports[0].incident_id] PASSED [  3%]
tests/test_spec_001_triage.py::test_e10_contrato_estricto_responde_400[report1-invalid_payload-reports[0].prioridad] PASSED [  3%]
tests/test_spec_001_triage.py::test_e10_contrato_estricto_responde_400[report2-invalid_payload-reports[0].raw_text] PASSED [  4%]
tests/test_spec_001_triage.py::test_json_malformado_responde_400_invalid_json PASSED [  4%]
tests/test_spec_001_triage.py::test_health PASSED                        [  4%]
tests/test_spec_002_summary.py::test_el_puerto_declara_los_seis_metodos_del_hito PASSED [  4%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[add_incident-SQLiteIncidentRepository] PASSED [  4%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[add_incident-NullIncidentRepository] PASSED [  4%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[add_incident-InMemoryIncidentRepository] PASSED [  5%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[check_health-SQLiteIncidentRepository] PASSED [  5%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[check_health-NullIncidentRepository] PASSED [  5%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[check_health-InMemoryIncidentRepository] PASSED [  5%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[find_open_duplicates-SQLiteIncidentRepository] PASSED [  5%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[find_open_duplicates-NullIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[find_open_duplicates-InMemoryIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[get_incident-SQLiteIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[get_incident-NullIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[get_incident-InMemoryIncidentRepository] PASSED [  6%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[list_active_incidents-SQLiteIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[list_active_incidents-NullIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[list_active_incidents-InMemoryIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[save_incident-SQLiteIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[save_incident-NullIncidentRepository] PASSED [  7%]
tests/test_spec_002_summary.py::test_forma_de_cada_implementacion_coincide_con_el_puerto[save_incident-InMemoryIncidentRepository] PASSED [  8%]
tests/test_spec_002_summary.py::test_guardar_y_recuperar_normaliza_a_bogota[memoria] PASSED [  8%]
tests/test_spec_002_summary.py::test_guardar_y_recuperar_normaliza_a_bogota[sqlite] PASSED [  8%]
tests/test_spec_002_summary.py::test_guardar_reemplaza_por_identificador[memoria] PASSED [  8%]
tests/test_spec_002_summary.py::test_guardar_reemplaza_por_identificador[sqlite] PASSED [  8%]
tests/test_spec_002_summary.py::test_identificador_inexistente_devuelve_none[memoria] PASSED [  8%]
tests/test_spec_002_summary.py::test_identificador_inexistente_devuelve_none[sqlite] PASSED [  9%]
tests/test_spec_002_summary.py::test_severidad_sin_politica_se_rechaza[memoria] PASSED [  9%]
tests/test_spec_002_summary.py::test_severidad_sin_politica_se_rechaza[sqlite] PASSED [  9%]
tests/test_spec_002_summary.py::test_activos_coinciden_exactamente_con_la_definicion_del_dominio[memoria] PASSED [  9%]
tests/test_spec_002_summary.py::test_activos_coinciden_exactamente_con_la_definicion_del_dominio[sqlite] PASSED [  9%]
tests/test_spec_002_summary.py::test_activos_filtrados_por_componente[memoria] PASSED [ 10%]
tests/test_spec_002_summary.py::test_activos_filtrados_por_componente[sqlite] PASSED [ 10%]
tests/test_spec_002_summary.py::test_duplicados_abiertos_por_clave_de_grupo_y_ordenados[memoria] PASSED [ 10%]
tests/test_spec_002_summary.py::test_duplicados_abiertos_por_clave_de_grupo_y_ordenados[sqlite] PASSED [ 10%]
tests/test_spec_002_summary.py::test_el_almacen_responde[memoria] PASSED [ 10%]
tests/test_spec_002_summary.py::test_el_almacen_responde[sqlite] PASSED  [ 11%]
tests/test_spec_002_summary.py::test_sqlite_y_doble_devuelven_lo_mismo_para_los_mismos_datos PASSED [ 11%]
tests/test_spec_002_summary.py::test_sla_policies_es_espejo_de_la_politica_del_dominio PASSED [ 11%]
tests/test_spec_002_summary.py::test_la_consulta_de_activos_usa_el_indice_parcial[global] PASSED [ 11%]
tests/test_spec_002_summary.py::test_la_consulta_de_activos_usa_el_indice_parcial[por-componente] PASSED [ 11%]
tests/test_spec_002_summary.py::test_repositorio_nulo_no_tiene_efectos PASSED [ 12%]
tests/test_spec_002_summary.py::test_e1_resumen_global_excluye_resueltos PASSED [ 12%]
tests/test_spec_002_summary.py::test_e1_por_la_web_devuelve_el_contrato_completo PASSED [ 12%]
tests/test_spec_002_summary.py::test_metodo_distinto_de_get_responde_405 PASSED [ 12%]
tests/test_spec_002_summary.py::test_e4_solo_resolved_queda_fuera PASSED [ 12%]
tests/test_spec_002_summary.py::test_e7_minutos_segun_la_politica_de_la_severidad PASSED [ 12%]
tests/test_spec_002_summary.py::test_e8_incumplimiento_y_escalamiento_son_excluyentes PASSED [ 13%]
tests/test_spec_002_summary.py::test_e9_orden_determinista_del_detalle PASSED [ 13%]
tests/test_spec_002_summary.py::test_e12_la_consulta_no_modifica_los_datos[memoria] PASSED [ 13%]
tests/test_spec_002_summary.py::test_e12_la_consulta_no_modifica_los_datos[sqlite] PASSED [ 13%]
tests/test_spec_002_summary.py::test_e2_filtro_por_componente PASSED     [ 13%]
tests/test_spec_002_summary.py::test_e3_caso_vacio_es_exitoso[E3.1-sin-activos] PASSED [ 14%]
tests/test_spec_002_summary.py::test_e3_caso_vacio_es_exitoso[E3.2-sin-coincidencias] PASSED [ 14%]
tests/test_spec_002_summary.py::test_filtro_con_mayusculas_y_espacios_se_normaliza PASSED [ 14%]
tests/test_spec_002_summary.py::test_sc004_el_filtro_no_altera_las_cifras_de_otros_componentes PASSED [ 14%]
tests/test_spec_002_summary.py::test_filtro_vacio_se_rechaza_con_422[] PASSED [ 14%]
tests/test_spec_002_summary.py::test_filtro_vacio_se_rechaza_con_422[   ] PASSED [ 15%]
tests/test_spec_002_summary.py::test_e5_instante_anterior_a_la_creacion_excluye_el_incidente PASSED [ 15%]
tests/test_spec_002_summary.py::test_incidente_creado_en_el_instante_exacto_cuenta_con_cero_minutos PASSED [ 15%]
tests/test_spec_002_summary.py::test_e6_el_estado_sla_se_recalcula_al_instante_consultado PASSED [ 15%]
tests/test_spec_002_summary.py::test_instante_futuro_se_admite PASSED    [ 15%]
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[naive] PASSED [ 16%]
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[sufijo-Z] PASSED [ 16%]
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[utc] PASSED [ 16%]
tests/test_spec_002_summary.py::test_parse_reference_time_acepta_iso_8601[bogota] PASSED [ 16%]
tests/test_spec_002_summary.py::test_parse_reference_time_rechaza_texto_no_iso PASSED [ 16%]
tests/test_spec_002_summary.py::test_e10_consulta_equivalente_por_terminal[global] PASSED [ 16%]
tests/test_spec_002_summary.py::test_e10_consulta_equivalente_por_terminal[filtrado] PASSED [ 17%]
tests/test_spec_002_summary.py::test_cli_tabla_muestra_totales_y_detalle PASSED [ 17%]
tests/test_spec_002_summary.py::test_e11a_invalidez_semantica_del_instante_y_del_filtro PASSED [ 17%]
tests/test_spec_002_summary.py::test_e11b_parametro_desconocido[bandera] PASSED [ 17%]
tests/test_spec_002_summary.py::test_e11b_parametro_desconocido[formato] PASSED [ 17%]
tests/test_spec_002_summary.py::test_fallo_interno_responde_500_y_codigo_4_sin_titulos PASSED [ 18%]
tests/test_spec_002_summary.py::test_configuracion_invalida_termina_con_codigo_4_sin_traceback[command0] PASSED [ 18%]
tests/test_spec_002_summary.py::test_configuracion_invalida_termina_con_codigo_4_sin_traceback[command1] PASSED [ 18%]
tests/test_spec_002_summary.py::test_sc001_diez_mil_activos_por_canal_en_menos_de_un_segundo PASSED [ 18%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[add_incident-SQLiteIncidentRepository] PASSED [ 18%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[add_incident-NullIncidentRepository] PASSED [ 19%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[add_incident-InMemoryIncidentRepository] PASSED [ 19%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[find_open_duplicates-SQLiteIncidentRepository] PASSED [ 19%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[find_open_duplicates-NullIncidentRepository] PASSED [ 19%]
tests/test_spec_003_lifecycle_sla.py::test_forma_de_los_metodos_nuevos_del_puerto[find_open_duplicates-InMemoryIncidentRepository] PASSED [ 19%]
tests/test_spec_003_lifecycle_sla.py::test_forma_del_generador_de_identificadores[RandomHexIdGenerator] PASSED [ 20%]
tests/test_spec_003_lifecycle_sla.py::test_forma_del_generador_de_identificadores[SequenceIdGenerator] PASSED [ 20%]
tests/test_spec_003_lifecycle_sla.py::test_el_generador_aleatorio_produce_la_forma_publica PASSED [ 20%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_un_identificador_existente_es_conflicto_sin_tocar_el_original[memoria] PASSED [ 20%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_un_identificador_existente_es_conflicto_sin_tocar_el_original[sqlite] PASSED [ 20%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_con_severidad_sin_politica_se_rechaza[memoria] PASSED [ 20%]
tests/test_spec_003_lifecycle_sla.py::test_insertar_con_severidad_sin_politica_se_rechaza[sqlite] PASSED [ 21%]
tests/test_spec_003_lifecycle_sla.py::test_duplicados_abiertos_filtran_por_clave_estado_y_excluido[memoria] PASSED [ 21%]
tests/test_spec_003_lifecycle_sla.py::test_duplicados_abiertos_filtran_por_clave_estado_y_excluido[sqlite] PASSED [ 21%]
tests/test_spec_003_lifecycle_sla.py::test_ida_y_vuelta_de_los_nueve_campos[memoria] PASSED [ 21%]
tests/test_spec_003_lifecycle_sla.py::test_ida_y_vuelta_de_los_nueve_campos[sqlite] PASSED [ 21%]
tests/test_spec_003_lifecycle_sla.py::test_un_archivo_de_h002_se_migra_sin_perder_filas PASSED [ 22%]
tests/test_spec_003_lifecycle_sla.py::test_la_busqueda_de_duplicados_usa_su_indice_parcial PASSED [ 22%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e1_registro_inicial_sin_duplicados PASSED [ 22%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e3_la_urgencia_no_cambia_la_severidad PASSED [ 22%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e4_el_creado_aparece_en_el_resumen_de_activos PASSED [ 22%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e19_se_respeta_el_identificador_del_cliente PASSED [ 23%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e20_identificador_repetido_se_rechaza_sin_tocar_el_existente PASSED [ 23%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.1-en-curso] PASSED [ 23%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.2-escalado] PASSED [ 23%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.3-resuelto-completo] PASSED [ 23%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.4-resuelto-incompleto] PASSED [ 24%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.5-resolucion-en-abierto] PASSED [ 24%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.6-resolucion-previa] PASSED [ 24%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e21_el_estado_inicial_puede_informarse[E21.7-estado-inexistente] PASSED [ 24%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.1-titulo-vacio] PASSED [ 24%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.2-texto-vacio] PASSED [ 25%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.3-texto-largo] PASSED [ 25%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.4-titulo-largo] PASSED [ 25%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.5-identificador-mal-formado] PASSED [ 25%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15a_contenido_inaceptable_no_guarda_nada[E15a.6-instante-ilegible] PASSED [ 25%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.1-desconocido] PASSED [ 25%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-severity] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-component] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-recommended_team] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-action] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e15b_fuera_de_contrato_no_guarda_nada[E15b.2-reservado-duplicate_group_key] PASSED [ 26%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e17_fallo_del_almacen_al_crear PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e18_la_creacion_no_expone_el_contenido_en_las_trazas PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e5_duplicado_abierto_ignora_resueltos PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.1-otra-clave] PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.2-coincidente-resuelto] PASSED [ 27%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.3-sin-clave] PASSED [ 28%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e6_sin_aviso_cuando_no_hay_abierto_con_la_misma_clave[E6.4-sin-clasificar] PASSED [ 28%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e8_creaciones_simultaneas_del_mismo_problema PASSED [ 28%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e22_ni_la_antiguedad_ni_la_recurrencia_impiden_el_aviso PASSED [ 28%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e23_un_creado_ya_resuelto_no_genera_avisos_en_otros PASSED [ 28%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e2_el_incidente_sobrevive_al_reinicio PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e9_sla_de_un_incidente_activo PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e10_reconstruccion_del_sla_a_un_instante_pasado[E10.1-antes-del-cierre] PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e10_reconstruccion_del_sla_a_un_instante_pasado[E10.2-despues-del-cierre] PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e11_paridad_cli_create_y_sla[E11.1-registrar] PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e11_paridad_cli_create_y_sla[E11.2-auditar] PASSED [ 29%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e12_sla_habil_determinista PASSED [ 30%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e13_auditoria_incidente_inexistente PASSED [ 30%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e14_auditoria_antes_de_la_creacion PASSED [ 30%]
tests/test_spec_003_lifecycle_sla.py::test_bdd_e16_la_auditoria_no_modifica_datos_ni_expone_contenido PASSED [ 30%]
tests/test_spec_003_lifecycle_sla.py::test_sc006_crear_y_auditar_con_diez_mil_abiertos_en_menos_de_un_segundo PASSED [ 30%]
tests/test_spec_004_runtime_health.py::test_bdd_e1_health_200 PASSED     [ 31%]
tests/test_spec_004_runtime_health.py::test_bdd_e1_health_200_con_el_almacen_por_defecto PASSED [ 31%]
tests/test_spec_004_runtime_health.py::test_bdd_e2_cli_health_ok PASSED  [ 31%]
tests/test_spec_004_runtime_health.py::test_bdd_e3_health_503_con_doble PASSED [ 31%]
tests/test_spec_004_runtime_health.py::test_bdd_e4_cli_health_unavailable_con_doble PASSED [ 31%]
tests/test_spec_004_runtime_health.py::test_bdd_e4_cli_health_unavailable_al_consultar PASSED [ 32%]
tests/test_spec_004_runtime_health.py::test_bdd_e5_recuperacion_sin_reinicio PASSED [ 32%]
tests/test_spec_004_runtime_health.py::test_bdd_e6_liveness_sin_cambios PASSED [ 32%]
tests/test_spec_004_runtime_health.py::test_health_metodo_no_permitido PASSED [ 32%]
tests/test_spec_004_runtime_health.py::test_rnf006_registro_solo_cambios_de_estado PASSED [ 32%]
tests/test_spec_004_runtime_health.py::test_fr004_check_health_que_lanza_es_unavailable PASSED [ 33%]
tests/test_spec_004_runtime_health.py::test_bdd_e7_sin_database_url_usa_memoria[sin_variable] PASSED [ 33%]
tests/test_spec_004_runtime_health.py::test_bdd_e7_sin_database_url_usa_memoria[vacia] PASSED [ 33%]
tests/test_spec_004_runtime_health.py::test_bdd_e8_sqlite_archivo PASSED [ 33%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[summary-mysql://u:secreto@h/db-mysql] PASSED [ 33%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[summary-postgres://u:secreto@h/db-postgres] PASSED [ 33%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[summary-texto-desconocido] PASSED [ 34%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[health-mysql://u:secreto@h/db-mysql] PASSED [ 34%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[health-postgres://u:secreto@h/db-postgres] PASSED [ 34%]
tests/test_spec_004_runtime_health.py::test_bdd_e10_esquema_no_soportado[health-texto-desconocido] PASSED [ 34%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[save_incident-sqlite] PASSED [ 34%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[save_incident-postgresql] PASSED [ 35%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[add_incident-sqlite] PASSED [ 35%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[add_incident-postgresql] PASSED [ 35%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[get_incident-sqlite] PASSED [ 35%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[get_incident-postgresql] PASSED [ 35%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[find_open_duplicates-sqlite] PASSED [ 36%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[find_open_duplicates-postgresql] PASSED [ 36%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[list_active_incidents-sqlite] PASSED [ 36%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[list_active_incidents-postgresql] PASSED [ 36%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[check_health-sqlite] PASSED [ 36%]
tests/test_spec_004_runtime_health.py::test_create_repository_conformidad_estructural[check_health-postgresql] PASSED [ 37%]
tests/test_spec_004_runtime_health.py::test_bdd_e4_camino_real_puerto_muerto PASSED [ 37%]
tests/test_spec_004_runtime_health.py::test_bdd_e17_arranque_degradado_rapido PASSED [ 37%]
tests/test_spec_004_runtime_health.py::test_url_postgres_mal_formada PASSED [ 37%]
tests/test_spec_004_runtime_health.py::test_c9_check_health_con_el_almacen_caido PASSED [ 37%]
tests/test_spec_004_runtime_health.py::test_c11_error_del_driver_no_cruza_el_puerto PASSED [ 37%]
tests/test_spec_004_runtime_health.py::test_c1_save_incident_reemplaza[sqlite] PASSED [ 38%]
tests/test_spec_004_runtime_health.py::test_c1_save_incident_reemplaza[postgresql] SKIPPED [ 38%]
tests/test_spec_004_runtime_health.py::test_c2_add_incident_con_id_existente[sqlite] PASSED [ 38%]
tests/test_spec_004_runtime_health.py::test_c2_add_incident_con_id_existente[postgresql] SKIPPED [ 38%]
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[sqlite-save_incident] PASSED [ 38%]
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[sqlite-add_incident] PASSED [ 39%]
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[postgresql-save_incident] SKIPPED [ 39%]
tests/test_spec_004_runtime_health.py::test_c3_severidad_sin_politica[postgresql-add_incident] SKIPPED [ 39%]
tests/test_spec_004_runtime_health.py::test_c4_get_incident_inexistente[sqlite] PASSED [ 39%]
tests/test_spec_004_runtime_health.py::test_c4_get_incident_inexistente[postgresql] SKIPPED [ 39%]
tests/test_spec_004_runtime_health.py::test_c5_ida_y_vuelta_de_instantes[sqlite] PASSED [ 40%]
tests/test_spec_004_runtime_health.py::test_c5_ida_y_vuelta_de_instantes[postgresql] SKIPPED [ 40%]
tests/test_spec_004_runtime_health.py::test_c6_activos_por_estado_y_componente[sqlite] PASSED [ 40%]
tests/test_spec_004_runtime_health.py::test_c6_activos_por_estado_y_componente[postgresql] SKIPPED [ 40%]
tests/test_spec_004_runtime_health.py::test_c7_duplicados_abiertos_en_orden_por_bytes[sqlite] PASSED [ 40%]
tests/test_spec_004_runtime_health.py::test_c7_duplicados_abiertos_en_orden_por_bytes[postgresql] SKIPPED [ 41%]
tests/test_spec_004_runtime_health.py::test_c8_check_health_disponible[sqlite] PASSED [ 41%]
tests/test_spec_004_runtime_health.py::test_c8_check_health_disponible[postgresql] SKIPPED [ 41%]
tests/test_spec_004_runtime_health.py::test_c10_siembra_unica SKIPPED    [ 41%]
tests/test_spec_004_runtime_health.py::test_bdd_e9_postgresql_persiste_entre_procesos SKIPPED [ 41%]
tests/test_spec_004_runtime_health.py::test_bdd_e11_paridad_byte_a_byte SKIPPED [ 41%]
tests/test_spec_004_runtime_health.py::test_dockerfile_estructura PASSED [ 42%]
tests/test_spec_004_runtime_health.py::test_dockerignore_entradas_del_contrato PASSED [ 42%]
tests/test_spec_004_runtime_health.py::test_compose_estructura PASSED    [ 42%]
tests/test_spec_004_runtime_health.py::test_compose_config_valida PASSED [ 42%]
tests/test_spec_004_runtime_health.py::test_bdd_e12_entorno_nuevo PASSED [ 42%]
tests/test_spec_004_runtime_health.py::test_bdd_e13_persistencia_tras_reinicio PASSED [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e14_caida_de_la_base PASSED [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e15_exposicion_minima PASSED [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e16_imagen_limpia PASSED [ 43%]
tests/test_spec_004_runtime_health.py::test_bdd_e17_arranque_degradado PASSED [ 43%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[triage] PASSED [ 44%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[summary] PASSED [ 44%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[summary-filtro-utc] PASSED [ 44%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[sla] PASSED [ 44%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[create] PASSED [ 44%]
tests/test_spec_005_mcp_channel.py::test_bdd_e1_mismo_cuerpo_que_la_terminal[health] PASSED [ 45%]
tests/test_spec_005_mcp_channel.py::test_fr012_salida_estructurada_sin_envoltorio PASSED [ 45%]
tests/test_spec_005_mcp_channel.py::test_bdd_e2_registro_visible_en_la_misma_sesion PASSED [ 45%]
tests/test_spec_005_mcp_channel.py::test_bdd_e3_registro_avisa_duplicados PASSED [ 45%]
tests/test_spec_005_mcp_channel.py::test_bdd_e4_triaje_no_depende_del_almacen PASSED [ 45%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[evaluate_incident_sla-arguments0-incident_not_found-incident_id] PASSED [ 45%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[evaluate_incident_sla-arguments1-invalid_timestamp-reference_time] PASSED [ 46%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[evaluate_incident_sla-arguments2-reference_before_creation-reference_time] PASSED [ 46%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[get_active_incidents_summary-arguments3-invalid_payload-component] PASSED [ 46%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[get_active_incidents_summary-arguments4-invalid_timestamp-reference_time] PASSED [ 46%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[triage_incident-arguments5-invalid_payload-reports[0].raw_text] PASSED [ 46%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[triage_incident-arguments6-invalid_payload-incident_id] PASSED [ 47%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments7-invalid_payload-title] PASSED [ 47%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments8-invalid_payload-raw_text] PASSED [ 47%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments9-invalid_payload-incident_id] PASSED [ 47%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments10-invalid_timestamp-created_at] PASSED [ 47%]
tests/test_spec_005_mcp_channel.py::test_bdd_e5_error_previsto_con_codigo_y_campo[create_incident-arguments11-incident_id_conflict-incident_id] PASSED [ 48%]
tests/test_spec_005_mcp_channel.py::test_fr011_argumento_obligatorio_ausente PASSED [ 48%]
tests/test_spec_005_mcp_channel.py::test_bdd_e6_almacen_caido_es_database_unavailable[evaluate_incident_sla-arguments0] PASSED [ 48%]
tests/test_spec_005_mcp_channel.py::test_bdd_e6_almacen_caido_es_database_unavailable[get_active_incidents_summary-arguments1] PASSED [ 48%]
tests/test_spec_005_mcp_channel.py::test_bdd_e7_fallo_inesperado_sin_detalles PASSED [ 48%]
tests/test_spec_005_mcp_channel.py::test_bdd_e8_sonda_unavailable_como_resultado PASSED [ 49%]
tests/test_spec_005_mcp_channel.py::test_rnf001_fuente_sin_print_ni_stdout PASSED [ 49%]
tests/test_spec_005_mcp_channel.py::test_rnf003_fuente_sin_imports_prohibidos PASSED [ 49%]
tests/test_spec_005_mcp_channel.py::test_rnf002_registros_solo_con_metadatos PASSED [ 49%]
tests/test_spec_005_mcp_channel.py::test_bdd_e9_stdout_solo_protocolo PASSED [ 49%]
tests/test_spec_005_mcp_channel.py::test_bdd_e10_configuracion_invalida_sale_con_4 PASSED [ 50%]
tests/test_spec_005_mcp_channel.py::test_bdd_e11_herramientas_descritas_por_completo PASSED [ 50%]
tests/test_spec_005_mcp_channel.py::test_bdd_e12_solo_el_registro_es_escritura PASSED [ 50%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e1_redaccion_distinta_es_posible_duplicado PASSED [ 50%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e2_resuelto_no_se_propone PASSED [ 50%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e3_sin_autopropuesta_ni_repeticion PASSED [ 50%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e4_bajo_umbral_sin_propuesta PASSED [ 51%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e5_orden_y_tope PASSED [ 51%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e6_paridad_de_canales PASSED [ 51%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e7_sin_configuracion_desactivada PASSED [ 51%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e8_fallo_semantico_no_rompe_registro[index] PASSED [ 51%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e8_fallo_semantico_no_rompe_registro[search] PASSED [ 52%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e9_sonda_independiente PASSED [ 52%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e10_esquema_idempotente SKIPPED [ 52%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e11_reindexar_reemplaza SKIPPED [ 52%]
tests/test_spec_006_semantic_duplicates.py::test_bdd_e12_conformidad_con_doble SKIPPED [ 52%]
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments0] PASSED [ 53%]
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments1] PASSED [ 53%]
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments2] PASSED [ 53%]
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments3] PASSED [ 53%]
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments4] PASSED [ 53%]
tests/test_spec_006_semantic_duplicates.py::test_fr005_precondiciones_de_search_similar[arguments5] PASSED [ 54%]
tests/test_spec_006_semantic_duplicates.py::test_fr010_tabla_cli_muestra_similares PASSED [ 54%]
tests/test_spec_006_semantic_duplicates.py::test_fr016_dimension_distinta_de_768 PASSED [ 54%]
tests/test_spec_006_semantic_duplicates.py::test_rnf003_puertos_runtime_checkable PASSED [ 54%]
tests/test_spec_006_semantic_duplicates.py::test_rnf005_sqlite_no_carga_pgvector_ni_langchain PASSED [ 54%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e1_candidato_confirmado_se_propone PASSED [ 54%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e2_falso_positivo_se_descarta PASSED [ 55%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e2_orden_de_los_confirmados PASSED [ 55%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e3_llm_no_inventa_ids PASSED [ 55%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e4_senal_exacta_independiente PASSED [ 55%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e5_sin_candidatos_sin_llm PASSED [ 55%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e6_fallo_vectorial_respaldo PASSED [ 56%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e7_excepcion_llm_respaldo PASSED [ 56%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e8_timeout_llm_respaldo PASSED [ 56%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e9_sin_clave_respaldo PASSED [ 56%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e10_servicio_indexa_una_vez PASSED [ 56%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e11_fallo_al_indexar_no_aborta PASSED [ 57%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e12_compatibilidad_semana_2 PASSED [ 57%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e13_herramienta_con_snippet PASSED [ 57%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments0-query] PASSED [ 57%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments1-query] PASSED [ 57%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments2-limit] PASSED [ 58%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments3-limit] PASSED [ 58%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e14_entradas_invalidas[arguments4-limit] PASSED [ 58%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e15_sin_almacen_vectorial PASSED [ 58%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e16_herramienta_descrita PASSED [ 58%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e17_composicion_langgraph PASSED [ 58%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e18_composicion_respaldo[sqlite] PASSED [ 59%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e18_composicion_respaldo[sqlite-con-clave] PASSED [ 59%]
tests/test_spec_007_langgraph_duplicates.py::test_bdd_e18_composicion_respaldo[postgres-sin-clave] PASSED [ 59%]
tests/test_spec_007_langgraph_duplicates.py::test_fr008_heuristico_conforme_al_puerto PASSED [ 59%]
tests/test_spec_007_langgraph_duplicates.py::test_fr012_snippet_paridad_postgres SKIPPED [ 59%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e19_caida_parafraseada_p0 PASSED [ 60%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e20_alias_componente PASSED [ 60%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e21_exposicion_lenguaje_negocio PASSED [ 60%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e22_urgencia_no_eleva PASSED [ 60%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e23_negacion_no_es_caida PASSED [ 60%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e24_contexto_previo PASSED [ 61%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e25_contexto_no_fabrica_duplicados PASSED [ 61%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e26_contexto_vacio PASSED [ 61%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e27_argumentos_recuperacion PASSED [ 61%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e28_proveedor_caido_respaldo PASSED [ 61%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e29_proveedor_lento PASSED [ 62%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[severidad-inexistente] PASSED [ 62%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[componente-desconocido] PASSED [ 62%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[impacto-desconocido] PASSED [ 62%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[demasiadas-notas] PASSED [ 62%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[falta-campo] PASSED [ 62%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[campo-sobrante] PASSED [ 63%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[tipo-invalido] PASSED [ 63%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[texto] PASSED [ 63%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[nulo] PASSED [ 63%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e30_veredicto_invalido[lista] PASSED [ 63%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e31_sin_credenciales_linea_base[sin-definir] PASSED [ 64%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e31_sin_credenciales_linea_base[sqlite-con-clave] PASSED [ 64%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e31_sin_credenciales_linea_base[postgres-clave-vacia] PASSED [ 64%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e32_clave_vacia_respaldo PASSED [ 64%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e33_contexto_caido PASSED [ 64%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e33_contexto_lento PASSED [ 65%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e34_paridad_canales PASSED [ 65%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e35_linea_base_intacta PASSED [ 65%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e36_lote_sin_correlacion PASSED [ 65%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e37_instruccion_embebida PASSED [ 65%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e38_suelo_de_criticidad PASSED [ 66%]
tests/test_spec_007_langgraph_triage.py::test_bdd_e39_entradas_invalidas PASSED [ 66%]
tests/test_spec_007_langgraph_triage.py::test_fr015_puerto_minimo PASSED [ 66%]
tests/test_spec_007_langgraph_triage.py::test_fr018_creacion_usa_clasificador PASSED [ 66%]
tests/test_spec_007_langgraph_triage.py::test_fr026_composicion_agente PASSED [ 66%]
tests/test_spec_007_langgraph_triage.py::test_fr021_plazo_http_del_proveedor PASSED [ 66%]
tests/test_spec_007_langgraph_triage.py::test_fr021_prompt_escala_p0_p1 PASSED [ 67%]
tests/test_spec_007_langgraph_triage.py::test_fr027_ruta_alias PASSED    [ 67%]
tests/test_spec_007_langgraph_triage.py::test_fr028_alias_componente PASSED [ 67%]
tests/test_spec_007_langgraph_triage.py::test_rnf015_concurrencia PASSED [ 67%]
tests/test_spec_007_langgraph_triage.py::test_rnf010_registro_sin_texto PASSED [ 67%]
tests/test_spec_007_langgraph_triage.py::test_fr024_nota_semantica_acotada PASSED [ 68%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e1_sin_variable_no_conecta PASSED [ 68%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e2_esquema_no_postgres[sqlite:///evaluacion.db] PASSED [ 68%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e2_esquema_no_postgres[postgres://u:s3cr3t-pw@localhost:5434/x_eval] PASSED [ 68%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e2_esquema_no_postgres[host=localhost dbname=x_eval] PASSED [ 68%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e3_base_sin_sufijo[postgresql://incidentops:s3cr3t-pw@localhost:5433/incidentops] PASSED [ 69%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e3_base_sin_sufijo[postgresql://incidentops:s3cr3t-pw@localhost:55432/incidentops] PASSED [ 69%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e3_base_sin_sufijo[postgresql://incidentops:s3cr3t-pw@localhost:5434/incidentops_EVAL] PASSED [ 69%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e3_base_sin_sufijo[postgresql://incidentops:s3cr3t-pw@localhost:5434/incidentops_eval?dbname=incidentops] PASSED [ 69%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e4_url_igual_runtime PASSED [ 69%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e5_url_mal_formada_sin_secretos[postgresql://incidentops:s3cr3t-pw@localhost:5434/incidentops_eval?parametro_raro=1] PASSED [ 70%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e5_url_mal_formada_sin_secretos[postgresql://incidentops:s3cr3t-pw@[::1/incidentops_eval] PASSED [ 70%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e5_url_mal_formada_sin_secretos[postgresql://incidentops:s3cr3t-pw@localhost:5434/] PASSED [ 70%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e6_reset_revalida_guarda[sqlite:///evaluacion.db] PASSED [ 70%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e6_reset_revalida_guarda[postgresql://incidentops:s3cr3t-pw@localhost:5433/incidentops] PASSED [ 70%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e6_reset_revalida_guarda[] PASSED [ 70%]
tests/test_spec_008_eval_seed_corpus.py::test_fr003_identidad_host_puerto_base PASSED [ 71%]
tests/test_spec_008_eval_seed_corpus.py::test_resolver_no_cae_a_database_url PASSED [ 71%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e12_ocho_canonicos_en_orden PASSED [ 71%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e13_reservados_no_sembrados PASSED [ 71%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e14_metadatos_canonicos PASSED [ 71%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e15_indexacion_unica PASSED [ 72%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-INC-1004] PASSED [ 72%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-INC-1006] PASSED [ 72%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-INC-1002] PASSED [ 72%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-INC-1011] PASSED [ 72%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-raw_text] PASSED [ 73%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-created_at] PASSED [ 73%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-INC-1009] PASSED [ 73%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-id] PASSED [ 73%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e16_fixture_alterado[<lambda>-lista] PASSED [ 73%]
tests/test_spec_008_eval_seed_corpus.py::test_fixture_created_at_con_z PASSED [ 74%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e17_siembra_idempotente PASSED [ 74%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e18_fallo_indexacion_aborta PASSED [ 74%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e19_sin_clave_no_conecta PASSED [ 74%]
tests/test_spec_008_eval_seed_corpus.py::test_comando_offline_imprime_ocho PASSED [ 74%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e21_sin_secretos PASSED [ 75%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e22_siembra_inyectada_sin_entorno PASSED [ 75%]
tests/test_spec_008_eval_seed_corpus.py::test_fr001_paquete_fuera_de_src PASSED [ 75%]
tests/test_spec_008_eval_seed_corpus.py::test_importar_evals_no_tiene_efectos PASSED [ 75%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e7_primera_corrida_tablas_ausentes SKIPPED [ 75%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e8_reset_limpia_incidentes_e_incrustaciones SKIPPED [ 75%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e9_reset_conserva_politicas SKIPPED [ 76%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e10_demo_no_contamina SKIPPED [ 76%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e11_dos_corridas_identicas SKIPPED [ 76%]
tests/test_spec_008_eval_seed_corpus.py::test_bdd_e20_comando_imprime_ocho SKIPPED [ 76%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e1_decision_exacta_da_yes PASSED [ 76%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e2_decision_errada_da_no PASSED [ 77%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e3_ids_faltantes_o_sobrantes_dan_no PASSED [ 77%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e4_respaldo_heuristico_da_no[langgraph_semantic_agent] PASSED [ 77%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e4_respaldo_heuristico_da_no[semantic_short_circuit] PASSED [ 77%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e5_estrategia_esperada[semantic_short_circuit-semantic_short_circuit-yes] PASSED [ 77%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e5_estrategia_esperada[semantic_short_circuit-langgraph_semantic_agent-no] PASSED [ 78%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e5_estrategia_esperada[langgraph_semantic_agent-langgraph_semantic_agent-yes] PASSED [ 78%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e5_estrategia_esperada[langgraph_semantic_agent-semantic_short_circuit-no] PASSED [ 78%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e5_estrategia_esperada[otra-langgraph_semantic_agent-yes] PASSED [ 78%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e6_juez_solo_variables_reservadas PASSED [ 78%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e7_modelo_del_juez_desde_entorno PASSED [ 79%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e8_dataset_encaja_con_predict_fn PASSED [ 79%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e9_dataset_alterado_se_rechaza[<lambda>-inputs0] PASSED [ 79%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e9_dataset_alterado_se_rechaza[<lambda>-inputs1] PASSED [ 79%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e9_dataset_alterado_se_rechaza[<lambda>-expectations.is_duplicate] PASSED [ 79%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e10_linea_base_solo_clave PASSED [ 79%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e11_agente_confirma_candidato_semantico PASSED [ 80%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e12_agente_sin_candidatos_cortocircuita PASSED [ 80%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e13_agente_cae_al_respaldo PASSED [ 80%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e14_predict_fn_no_persiste_ni_indexa[heuristic] PASSED [ 80%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e14_predict_fn_no_persiste_ni_indexa[langgraph] PASSED [ 80%]
tests/test_spec_009_dedup_mlflow_evals.py::test_predict_fn_sin_detector_falla PASSED [ 81%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e15_dos_corridas_nombradas PASSED [ 81%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e16_resumen_comparativo_sin_secretos PASSED [ 81%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e17_juez_que_falla_no_tumba_la_evaluacion PASSED [ 81%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e18_fallo_del_entorno_sale_con_1 PASSED [ 81%]
tests/test_spec_009_dedup_mlflow_evals.py::test_bdd_e19_corrida_real SKIPPED [ 82%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e1_tabla_comparativa PASSED [ 82%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e2_detalle_por_caso_ordenado PASSED [ 82%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e3_celdas_seguras_y_errores PASSED [ 82%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e4_determinismo_y_sin_corridas PASSED [ 82%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e5_normaliza_una_traza PASSED [ 83%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e6_corrida_mas_reciente_por_nombre PASSED [ 83%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e7_filtro_run_name PASSED [ 83%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e8_experimento_inexistente PASSED [ 83%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e9_consola_y_archivo PASSED [ 83%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e10_uri_no_se_imprime PASSED [ 83%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e11_fallo_inesperado PASSED [ 84%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e12_constantes_alineadas_con_spec_009 PASSED [ 84%]
tests/test_spec_010_mlflow_eval_inspector.py::test_bdd_e13_inspeccion_real PASSED [ 84%]
tests/test_week3_mcp_and_dedup_agent.py::test_dobles_cumplen_los_puertos PASSED [ 84%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_src_sin_errores_de_fronteras PASSED [ 84%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/domain/_sonda_week3.py-import langgraph\n] PASSED [ 85%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/domain/_sonda_week3.py-import sqlite3\n] PASSED [ 85%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/application/_sonda_week3.py-from src.adapters.outbound import clock\n] PASSED [ 85%]
tests/test_week3_mcp_and_dedup_agent.py::test_ruff_detecta_una_importacion_prohibida[src/adapters/inbound/_sonda_week3.py-import langgraph\n] PASSED [ 85%]
tests/test_week3_mcp_and_dedup_agent.py::test_duplicado_parafraseado_inc_3101_vs_3102 PASSED [ 85%]
tests/test_week3_mcp_and_dedup_agent.py::test_la_parafrasis_no_es_un_simple_solapamiento_de_palabras PASSED [ 86%]
tests/test_week3_mcp_and_dedup_agent.py::test_falso_positivo_redis_rechazado_por_el_llm PASSED [ 86%]
tests/test_week3_mcp_and_dedup_agent.py::test_cortocircuito_sin_candidatos_no_llama_al_llm[indice-vacio] PASSED [ 86%]
tests/test_week3_mcp_and_dedup_agent.py::test_cortocircuito_sin_candidatos_no_llama_al_llm[sin-parecidos] PASSED [ 86%]
tests/test_week3_mcp_and_dedup_agent.py::test_respaldo_automatico_cuando_el_llm_falla[excepcion] PASSED [ 86%]
tests/test_week3_mcp_and_dedup_agent.py::test_respaldo_automatico_cuando_el_llm_falla[tiempo-agotado] PASSED [ 87%]
tests/test_week3_mcp_and_dedup_agent.py::test_respaldo_conserva_la_senal_exacta PASSED [ 87%]
tests/test_week3_mcp_and_dedup_agent.py::test_mcp_create_incident_propone_el_duplicado_parafraseado PASSED [ 87%]
tests/test_week3_mcp_and_dedup_agent.py::test_mcp_search_similar_incidents_encuentra_ambas_redacciones PASSED [ 87%]
tests/test_week3_mcp_and_dedup_agent.py::test_mcp_search_similar_incidents_errores PASSED [ 87%]
tests/test_week4_dedup_evals.py::test_bdd_e1_carga_ocho_canonicos_sin_consultas PASSED [ 87%]
tests/test_week4_dedup_evals.py::test_bdd_e2_siembra_en_dobles_en_memoria PASSED [ 88%]
tests/test_week4_dedup_evals.py::test_bdd_e3_acepta_la_base_de_evaluacion[postgresql://incidentops:incidentops@127.0.0.1:5433/incidentops_eval] PASSED [ 88%]
tests/test_week4_dedup_evals.py::test_bdd_e3_acepta_la_base_de_evaluacion[postgresql://incidentops:incidentops@127.0.0.1:5434/incidentops_eval] PASSED [ 88%]
tests/test_week4_dedup_evals.py::test_bdd_e4_rechaza_base_operativa_o_vacia[operativa-5433] PASSED [ 88%]
tests/test_week4_dedup_evals.py::test_bdd_e4_rechaza_base_operativa_o_vacia[operativa-5434] PASSED [ 88%]
tests/test_week4_dedup_evals.py::test_bdd_e4_rechaza_base_operativa_o_vacia[vacia] PASSED [ 89%]
tests/test_week4_dedup_evals.py::test_bdd_e4_rechaza_base_operativa_o_vacia[espacios] PASSED [ 89%]
tests/test_week4_dedup_evals.py::test_bdd_e4_rechaza_base_operativa_o_vacia[ausente] PASSED [ 89%]
tests/test_week4_dedup_evals.py::test_bdd_e4_rechaza_base_operativa_o_vacia[igual-a-runtime] PASSED [ 89%]
tests/test_week4_dedup_evals.py::test_bdd_e5_golden_ocho_casos_balanceados PASSED [ 89%]
tests/test_week4_dedup_evals.py::test_bdd_e6_duplicate_decision_exact[positivo-ok] PASSED [ 90%]
tests/test_week4_dedup_evals.py::test_bdd_e6_duplicate_decision_exact[negativo-ok] PASSED [ 90%]
tests/test_week4_dedup_evals.py::test_bdd_e6_duplicate_decision_exact[falso-negativo] PASSED [ 90%]
tests/test_week4_dedup_evals.py::test_bdd_e6_duplicate_decision_exact[falso-positivo] PASSED [ 90%]
tests/test_week4_dedup_evals.py::test_bdd_e6_duplicate_decision_exact[ids-sobrantes] PASSED [ 90%]
tests/test_week4_dedup_evals.py::test_bdd_e7_short_circuit_strategy[langgraph_semantic_agent-langgraph_semantic_agent-yes] PASSED [ 91%]
tests/test_week4_dedup_evals.py::test_bdd_e7_short_circuit_strategy[semantic_short_circuit-semantic_short_circuit-yes] PASSED [ 91%]
tests/test_week4_dedup_evals.py::test_bdd_e7_short_circuit_strategy[semantic_short_circuit-langgraph_semantic_agent-no] PASSED [ 91%]
tests/test_week4_dedup_evals.py::test_bdd_e7_short_circuit_strategy[langgraph_semantic_agent-semantic_short_circuit-no] PASSED [ 91%]
tests/test_week4_dedup_evals.py::test_bdd_e7_short_circuit_strategy[langgraph_semantic_agent-heuristic_fallback-no] PASSED [ 91%]
tests/test_week4_dedup_evals.py::test_bdd_e7_short_circuit_strategy[semantic_short_circuit-heuristic_fallback-no] PASSED [ 91%]
tests/test_week4_dedup_evals.py::test_bdd_e8_juez_se_construye_sin_red PASSED [ 92%]
tests/test_week4_dedup_evals.py::test_bdd_e9_reporte_tabla_y_detalle_con_feedback PASSED [ 92%]
tests/test_week4_triage_evals.py::test_bdd_e1_dataset_valido_cobertura PASSED [ 92%]
tests/test_week4_triage_evals.py::test_bdd_e1b_etiquetas_semana1_graduadas PASSED [ 92%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[sin-severidad] PASSED [ 92%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[equipo-fuera-del-dominio] PASSED [ 93%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[llave-de-mas] PASSED [ 93%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[sin-p3] PASSED [ 93%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[nueve-casos] PASSED [ 93%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[case-id-repetido] PASSED [ 93%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[otra-estrategia] PASSED [ 94%]
tests/test_week4_triage_evals.py::test_bdd_e1c_dataset_alterado[incident-id-incoherente] PASSED [ 94%]
tests/test_week4_triage_evals.py::test_bdd_e2_severidad_exacta PASSED    [ 94%]
tests/test_week4_triage_evals.py::test_bdd_e3_equipo_exacto PASSED       [ 94%]
tests/test_week4_triage_evals.py::test_bdd_e4_agente_literales_validos_cumple PASSED [ 94%]
tests/test_week4_triage_evals.py::test_bdd_e5_literal_fuera_del_dominio[severidad-P4] PASSED [ 95%]
tests/test_week4_triage_evals.py::test_bdd_e5_literal_fuera_del_dominio[severidad-critical] PASSED [ 95%]
tests/test_week4_triage_evals.py::test_bdd_e5_literal_fuera_del_dominio[equipo-DevOps] PASSED [ 95%]
tests/test_week4_triage_evals.py::test_bdd_e5_literal_fuera_del_dominio[equipo-ausente] PASSED [ 95%]
tests/test_week4_triage_evals.py::test_bdd_e6_linea_base_y_degradacion_no_cuentan[heuristic_baseline-respondi\xf3 la l\xednea base heur\xedstica] PASSED [ 95%]
tests/test_week4_triage_evals.py::test_bdd_e6_linea_base_y_degradacion_no_cuentan[heuristic_fallback-degradaci\xf3n silenciosa al respaldo] PASSED [ 95%]
tests/test_week4_triage_evals.py::test_bdd_e7_juez_offline_modelo PASSED [ 96%]
tests/test_week4_triage_evals.py::test_bdd_e8_instrucciones_juez PASSED  [ 96%]
tests/test_week4_triage_evals.py::test_bdd_e9_linea_base_heuristic_baseline PASSED [ 96%]
tests/test_week4_triage_evals.py::test_bdd_e10_agente_sin_su_origen PASSED [ 96%]
tests/test_week4_triage_evals.py::test_bdd_e11_sin_origen_usa_historia PASSED [ 96%]
tests/test_week4_triage_evals.py::test_bdd_e12_proveedor_falla_se_califica PASSED [ 97%]
tests/test_week4_triage_evals.py::test_bdd_e13_evaluar_no_persiste PASSED [ 97%]
tests/test_week4_triage_evals.py::test_bdd_e14_dos_corridas_sin_modificar_src PASSED [ 97%]
tests/test_week4_triage_evals.py::test_bdd_e15_linea_base_reproducible PASSED [ 97%]
tests/test_week4_triage_evals.py::test_bdd_e16_resumen_sin_secretos PASSED [ 97%]
tests/test_week4_triage_evals.py::test_bdd_e17_juez_no_construible PASSED [ 98%]
tests/test_week4_triage_evals.py::test_bdd_e18_fallos_codigo_1[base-invalida] PASSED [ 98%]
tests/test_week4_triage_evals.py::test_bdd_e18_fallos_codigo_1[falta-clave] PASSED [ 98%]
tests/test_week4_triage_evals.py::test_bdd_e18_fallos_codigo_1[excepcion-inesperada] PASSED [ 98%]
tests/test_week4_triage_evals.py::test_bdd_e19_sin_auditoria_juez_informativo[sin-registro] PASSED [ 98%]
tests/test_week4_triage_evals.py::test_bdd_e19_sin_auditoria_juez_informativo[otro-modelo] PASSED [ 99%]
tests/test_week4_triage_evals.py::test_bdd_e19_sin_auditoria_juez_informativo[otro-dataset] PASSED [ 99%]
tests/test_week4_triage_evals.py::test_bdd_e19_sin_auditoria_juez_informativo[esquema-roto] PASSED [ 99%]
tests/test_week4_triage_evals.py::test_bdd_e20_auditoria_vigente_publica_acuerdo[90-por-ciento] PASSED [ 99%]
tests/test_week4_triage_evals.py::test_bdd_e20_auditoria_vigente_publica_acuerdo[70-por-ciento] PASSED [ 99%]
tests/test_week4_triage_evals.py::test_bdd_e21_corrida_real SKIPPED      [100%]

================= 500 passed, 24 skipped in 893.40s (0:14:53) =================
```

Resultado: 500 PASSED, 24 SKIPPED, 0 FAILED (exit 0). Los SKIPPED no son fallos: son los
escenarios marcados `postgres`, `docker` y `eval`, que se saltan cuando falta su
infraestructura (en esta corrida no se cargó `.env`: la suite se ejecutó offline). Por eso
el resultado no es «100 % PASSED» literal. La suite se ejecutó el 2026-12-09, antes de
cambiar el juez; desde entonces no cambió código, solo `.env` y `README.md`.
### 4.2 Salidas de Consola de las Corridas en MLflow (`run_dedup_eval` y `run_triage_eval`)
```text
$ uv run --env-file .env python -X utf8 -m evals.run_dedup_eval
Experimento 'incidentops-dedup-evals': resumen comparativo
métrica                            dedup_heuristic_baseline  dedup_langgraph_agent
---------------------------------  ------------------------  ---------------------
dedup_rationale_groundedness/mean  0.625                     0.875
duplicate_decision_exact/mean      0.750                     1.000
short_circuit_strategy/mean        —                         0.750

dedup_heuristic_baseline: run_id=286adcf917f148d28d8ee930e1c25a60
dedup_langgraph_agent: run_id=dd1d77ad09c5420694524df7cb31bbe7

$ uv run --env-file .env python -X utf8 -m evals.run_triage_eval
Experimento 'incidentops-triage-evals': resumen comparativo
métrica                            triage_rules_baseline  triage_langgraph_agent
---------------------------------  ---------------------  ----------------------
domain_contract_and_strategy/mean  0.000                  1.000
severity_exact_match/mean          0.700                  1.000
team_exact_match/mean              0.900                  1.000
triage_rationale_quality/mean      0.700                  0.700   (informativa: sin auditoría humana vigente)

casos por estrategia: triage_rules_baseline baseline=10 · triage_langgraph_agent agente=10 respaldo=0
triage_rules_baseline: run_id=cceb2e9ec8f049008b4ade422a7dd6bd
triage_langgraph_agent: run_id=7c8a395fb7204f94ba2f4fed499d01b0
```
Verificado en `http://localhost:5000` y con `evals.inspect_eval`, que lee la misma API:
- Las cuatro corridas registran `judge_model=gemini-3.1-flash-lite`, y ningún scorer falló.
- `incidentops-triage-evals`: las dos corridas tienen 10 trazas `predict_fn`, cada una con sus
  cuatro evaluaciones. En la UI, *Traces* → fila → span `predict_fn` → *Outputs* →
  `rationale` muestra la justificación que audita el juez. Los parámetros registran
  `dataset_sha256=f88605eb…` y `judge_human_agreement=none`.
- `incidentops-dedup-evals`: las dos corridas tienen 8 casos evaluados.
- Hallazgo corregido el 2026-12-09: antes, la corrida del agente de triaje colgaba las
  evaluaciones de las trazas de Gemini (`Models.generate_content`) y no había `rationale` por
  caso. `evals/run_triage_eval.py` ahora envuelve `predict_fn` con `mlflow.trace`, y los
  conteos `answered_by_*` cuentan por caso, sin la llamada de validación de MLflow.
