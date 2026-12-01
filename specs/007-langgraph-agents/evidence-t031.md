# Evidencia T031 — PostgreSQL y validación manual con Gemini real (spec 007 Parte II)

**Fecha**: 2026-12-01 · **Modelo**: `gemini-3.5-flash-lite` · **Embeddings**: `gemini-embedding-001`
**Base**: `db-test` desechable (`pgvector/pgvector:pg16`, `127.0.0.1:55432`)

## 1. `pytest -m postgres`

`INCIDENTOPS_TEST_POSTGRES_URL` e `INCIDENTOPS_TEST_PGVECTOR_URL` apuntando a `db-test`:
**16 passed, 0 skipped** (conformidad C1–C10, E9/E11 de spec 004, E10–E12 de spec 006 y
FR-012 de spec 007 Parte I). Constitución 3.6: ningún caso omitido.

## 2. Validación manual (fuera de `pytest`)

Arnés de un solo uso, fuera del repositorio: compone el servicio con
`create_incident_service()` sobre `db-test` y la clave de `.env`. Indexa `INC-2001`…`INC-2008`
como historial y espacia las llamadas reales ~5 s por la cuota por minuto del proveedor (el
espaciado queda fuera de los tiempos medidos). Ventana: 01:13–01:33.

### Hallazgos previos a la medición

1. **Defecto corregido**: el proveedor por defecto pedía `request_timeout=8`. La API de Gemini
   rechaza plazos menores de 10 s (`400 INVALID_ARGUMENT`), así que **toda** llamada real caía al
   respaldo; la suite offline no podía verlo. Ahora el plazo HTTP es
   `max(llm_timeout_seconds, 10)` (`PROVIDER_MIN_REQUEST_TIMEOUT_SECONDS`) y el presupuesto de
   8 s lo sigue imponiendo el hilo del agente. Prueba de regresión offline:
   `test_fr021_plazo_http_del_proveedor`.
2. **Entorno**: detrás del proxy TLS local, Python no confía en su certificado
   (`CERTIFICATE_VERIFY_FAILED`). Para el arnés se usó `SSL_CERT_FILE` con un paquete que une
   `certifi` y el almacén raíz de Windows. No es un cambio del código.
3. Una primera corrida sin espaciado agotó la cuota por minuto (`GoogleRateLimit…`); el agente
   respondió igual con `heuristic_fallback`, como exige RNF-008.

### Conjunto graduado (SC-005)

| Id | Reporte | Esperado | Línea base | Agente |
|---|---|---|---|---|
| G1 | Nadie en ninguna empresa está pudiendo pagar desde la aplicación | P0 payment-gateway | P3 unclassified | P0 payment-gateway |
| G2 | Al cambiar un número en el enlace veo facturas que no son de mi empresa | P0 security-tenant-isolation | P3 unclassified | P0 security-tenant-isolation |
| G3 | Los clientes intentan finalizar su compra y el botón de confirmar no hace nada en ninguna tienda | P0 payment-gateway | P3 frontend-ui | P0 payment-gateway |
| G4 | Desde esta mañana ningún comercio logra completar transacciones con tarjeta | P0 payment-gateway | P3 payment-gateway | P0 payment-gateway |
| G5 | Si cambio el identificador en la URL aparecen los pedidos de un cliente que no es nuestro | P0 security-tenant-isolation | P3 unclassified | P0 security-tenant-isolation |
| G6 | La app de cobros no carga para ningún usuario, se queda en blanco | P0 payment-gateway | P3 payment-gateway | P0 payment-gateway |
| G7 | El servidor de base de datos principal está al límite de memoria y las consultas empiezan a fallar para todos | P1 database-cluster | P3 database-cluster | **P0** database-cluster |
| G8 | Las réplicas de la base de datos van muy atrasadas y la aplicación entera responde con errores de conexión | P1 database-cluster | P3 database-cluster | P1 database-cluster |
| G9 | Nadie puede iniciar sesión en la plataforma; todos los usuarios rebotan en la pantalla de acceso | P1 auth-identity | P3 unclassified | **P0** auth-identity |
| G10 | El certificado del dominio principal ya expiró y los navegadores bloquean el sitio para todos los visitantes | P1 infrastructure-tls | P3 infrastructure-tls | **P0** infrastructure-tls |
| G11 | Mi cuenta quedó bloqueada después de cambiar la contraseña y necesito entrar hoy mismo | P2 auth-identity | P2 auth-identity | P2 auth-identity |
| G12 | No se cayó nada, solo tarda un poco en abrir el reporte de ventas | P3 application-performance | P3 application-performance | P3 **reporting-export** |
| G13 | Sería bueno que el botón de exportar tuviera otro color | P3 frontend-ui | P3 frontend-ui | P3 frontend-ui |
| G14 | La exportación mensual de facturas tarda unos 40 minutos pero termina bien | P3 reporting-export | P3 reporting-export | P3 reporting-export |
| G15 | El certificado TLS del portal vence en 20 días; conviene programar la renovación | P3 infrastructure-tls | P3 infrastructure-tls | P3 infrastructure-tls |
| G16 | Una sola usuaria no puede entrar a su cuenta porque quedó bloqueada | P2 auth-identity | P3 auth-identity | P2 auth-identity |
| G17 | La búsqueda de productos tarda cerca de 6 segundos en responder, aunque funciona | P2 application-performance | P2 application-performance | P2 application-performance |
| G18 | Urgente: el ícono del carrito se ve pixelado en la versión móvil | P3 frontend-ui | P3 frontend-ui | P3 frontend-ui |
| G19 | El listado de clientes demora unos 8 segundos al abrir, sin errores | P2 application-performance | P2 application-performance | P2 application-performance |
| G20 | En el entorno de staging la pantalla de login responde lento | P3 auth-identity | P3 auth-identity | P3 auth-identity |

## 3. Resultados por criterio

| Criterio | Meta | Medido | Estado |
|---|---|---|---|
| SC-005 severidad | ≥ 90 % | 17/20 = 85 % (línea base 9/20) | ❌ Los 3 fallos **elevan** P1 a P0 (G7, G9, G10); ninguno rebaja. |
| SC-005 componente | ≥ 85 % | 19/20 = 95 % | ✅ |
| SC-006 disponibilidad | 100 % responde en 200 ejecuciones con fallos inyectados | 200/200, 0 excepciones | ✅ Ver desglose. |
| SC-007 latencia | p95 añadido ≤ 3 s, máximo ≤ 10 s | p95 2,11 s · mediana 1,67 s · máximo 2,11 s | ✅ |
| SC-008 suelo de criticidad | ninguna rebaja | 0 rebajas | ✅ |
| SC-009 paridad | 100 % igual por REST, CLI y MCP | 16/20 clasificación idéntica; 0/20 cuerpos idénticos | ❌ Ver análisis. |
| SC-010 privacidad | 0 registros con texto, clave o URL | 321 líneas, 0 fugas | ✅ |
| `similar_incident_ids` | solo ids reales del índice | 0 ids inventados | ✅ |

### Desglose de SC-006 (200 ejecuciones, modos rotados)

| Modo | Ejecuciones | Responde | Estrategia esperada | Máx. ms |
|---|---|---|---|---|
| Excepción del proveedor | 34 | 34 | `heuristic_fallback` 34/34 | 779 |
| Plazo del proveedor (0,3 s) | 34 | 34 | `heuristic_fallback` 34/34 | 939 |
| Veredicto inválido | 33 | 33 | `heuristic_fallback` 33/33 | 627 |
| Clave inválida (red real) | 33 | 33 | `heuristic_fallback` 33/33 | 1203 |
| Excepción del contexto | 33 | 33 | `langgraph_agent` 33/33 | 2403 |
| Plazo del contexto (0,3 s) | 33 | 33 | `langgraph_agent` 33/33 | 1985 |

### Análisis de SC-009

Los cuatro bordes (`/v1/triage`, el alias, CLI y MCP) invocan el mismo `IncidentService` y la
misma proyección. La paridad del **código** está probada por construcción y offline (E34). Sin
embargo, cada canal hace **su propia** llamada al modelo y Gemini no es determinista aun con
`temperature=0`:

- `analysis` difiere siempre (la nota «Lectura semántica:» sale de las notas del modelo), por
  eso 0/20 cuerpos son idénticos byte a byte;
- en 4/20 la clasificación varió entre llamadas: G7 y G8 oscilan entre P1 y P0, G19 entre
  `application-performance` y `reporting-export`, y G2 conserva severidad y componente pero
  cambia un campo derivado del `impact_kind`.

SC-009, tal como estaba redactado, no se podía cumplir con un modelo vivo sin caché de
veredictos (fuera de alcance de la spec) o sin redefinir la medición. Se resolvió con la
enmienda del 2026-12-01 (sección 4).

## 4. Corrida 2 (tras la enmienda del 2026-12-01)

Cambios previos a la corrida, en este orden (F1):

1. **Spec**: sesión de aclaraciones del 2026-12-01. SC-009 se mide ahora con **una** llamada
   al modelo por reporte, cuyo veredicto se repite en los cuatro bordes; la varianza entre
   llamadas se informa como dato. FR-021 describe la escala de severidad del prompt (P0 solo
   para exposición entre organizaciones o indisponibilidad global de un servicio crítico de
   cobro; P1 para indisponibilidad global no crítica o saturación compartida).
2. **Prompt** (`_SYSTEM_PROMPT` de `langgraph_triage_agent.py`): sección de severidad
   reescrita con ese criterio. El suelo de criticidad no cambia. Prueba offline nueva que fija
   el criterio en el prompt.
3. **Arnés**: un proveedor de reproducción llama a Gemini una vez por texto y repite ese
   veredicto por `POST /v1/triage`, el alias, CLI y MCP.

Ventana: 01:45–01:59, mismo modelo, misma base y mismo espaciado de ~5 s.

### Conjunto graduado (SC-005), corrida 2

Solo cambian respecto de la corrida 1 las filas siguientes; el resto coincide con lo esperado.

| Id | Esperado | Corrida 1 | Corrida 2 |
|---|---|---|---|
| G7 | P1 database-cluster | P0 database-cluster | **P1** database-cluster |
| G9 | P1 auth-identity | P0 auth-identity | **P1** auth-identity |
| G10 | P1 infrastructure-tls | P0 infrastructure-tls | **P1** infrastructure-tls |
| G12 | P3 application-performance | P3 reporting-export | P3 **reporting-export** (sigue fallando) |
| G19 | P2 application-performance | P2 application-performance | P2 **reporting-export** (falla nueva) |

Las 20 respuestas salieron con `strategy = "langgraph_agent"`.

### Resultados por criterio, corrida 2

| Criterio | Meta | Medido | Estado |
|---|---|---|---|
| SC-005 severidad | ≥ 90 % | 20/20 = 100 % (línea base 9/20) | ✅ |
| SC-005 componente | ≥ 85 % | 18/20 = 90 % | ✅ G12 y G19 → `reporting-export` («reporte», «listado»). |
| SC-006 disponibilidad | 100 % en 200 ejecuciones | 200/200, 0 excepciones; cada modo tomó su estrategia esperada | ✅ |
| SC-007 latencia | p95 añadido ≤ 3 s, máximo ≤ 10 s | p95 2,09 s · mediana 1,79 s · máximo 2,10 s | ✅ |
| SC-008 suelo de criticidad | ninguna rebaja | 0 rebajas | ✅ |
| SC-009 paridad (enmendado) | 100 % de cuerpos idénticos byte a byte | 20/20 idénticos, 20 llamadas reales | ✅ |
| SC-010 privacidad | 0 registros con texto, clave o URL | 321 líneas, 0 fugas | ✅ |
| `similar_incident_ids` | solo ids reales del índice | 0 ids inventados | ✅ |

Desglose de SC-006, corrida 2: excepción del proveedor 34/34 · plazo del proveedor 34/34 ·
veredicto inválido 33/33 · clave inválida 33/33 (todas `heuristic_fallback`); excepción del
contexto 33/33 · plazo del contexto 33/33 (ambas `langgraph_agent`). Máximo 1,98 s.

**Varianza del modelo entre llamadas** (dato, no fallo de SC-009): 1/20. En G17, la llamada de
SC-005 dio `P2 application-performance` y la de paridad `P2 database-cluster`.

**Observación**: el componente sigue siendo la parte menos estable del veredicto: falla en
G12 y G19 y varía en G17. Queda por encima de la meta, pero con poco margen (90 % frente a
85 %). Si se quiere más margen, la siguiente revisión de la spec debería afinar en el prompt la
frontera entre `application-performance` y `reporting-export`/`database-cluster`.
