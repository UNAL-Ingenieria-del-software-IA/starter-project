# Roadmap — IncidentOps

Roadmap de producto y operaciones. Cada hito indica **qué capacidad gana el producto**, no cómo se implementa.
Los detalles técnicos (interfaces, contratos, esquemas, dependencias) se definen por ADR cuando el hito se prioriza.

Los hitos son incrementales: H001 → H002 → H003 → H004 → H005 → H006 → H007.

| Hito | Tema | Persistencia | Canales |
|------|------|--------------|---------|
| H001 | Triaje multi-interfaz | No | Web y terminal |
| H002 | Resumen de incidentes activos | Lectura | Web y terminal |
| H003 | Ciclo de vida, duplicados y SLA | Sí | Web y terminal |
| H004 | Persistencia dedicada y contenedores | Relacional dedicada | Servicio |
| H005 | Agentes LangGraph con respaldo determinista | Lectura (historial) | Web, terminal y MCP |
| H006 | Evaluación sistemática de agentes | Base de evaluación aislada | Desarrollo (sin canal nuevo) |
| H007 | Endurecimiento de seguridad en adaptadores y quality gates | Sin cambios | Web, terminal y MCP (sin canal nuevo) |

---

## H001 — Triaje multi-interfaz

**Objetivo.** Poner la clasificación y el enrutamiento determinista de reportes al alcance de quien reporta, sin guardar nada.

**Capacidades**
- Recibir un reporte y devolver de inmediato severidad y componente responsable.
- Mantener la decisión basada en impacto, no en urgencia declarada; la urgencia se expone como señal y nunca cambia la severidad.
- Resultado idéntico por web y por terminal para el mismo reporte.
- Sin efectos secundarios: el reporte no queda registrado.

**Terminado cuando**
- El mismo reporte produce la misma clasificación en ambos canales.
- El set de reportes de referencia clasifica según lo esperado, incluidos los casos de urgencia declarada.
- No se escribe ni se conserva ningún reporte.

---

## H002 — Resumen de incidentes activos

**Objetivo.** Dar visibilidad operativa inmediata del estado actual del servicio.

**Capacidades**
- Consultar los incidentes actualmente activos.
- Identificar cuáles incumplen su SLA y cuáles están en riesgo de incumplir.
- Filtrar el resumen por componente.
- Evaluar el estado a un instante de referencia dado, no solo «ahora».
- Vista consistente entre web y terminal.

**Terminado cuando**
- El resumen coincide con la fuente de verdad para cualquier instante de referencia consultado.
- El filtro por componente no altera las cifras de los componentes restantes.
- Los volúmenes de referencia se consultan sin esperas perceptibles para el operador.

---

## H003 — Ciclo de vida, duplicados y SLA

**Objetivo.** Dejar de mirar incidentes y empezar a administrarlos.

**Capacidades**
- Registrar incidentes entrantes de forma persistente.
- Alertar cuando ya existe otro incidente equivalente abierto, antes de crear el duplicado.
- Acompañar el ciclo de vida del incidente desde su apertura hasta su cierre, dejando rastro de cada cambio.
- Auditar el cumplimiento de SLA en cualquier instante de referencia, incluido el caso de un cierre posterior al plazo.

**Terminado cuando**
- Un incidente registrado sobrevive al reinicio del servicio.
- Un duplicado equivalente abierto se señala antes de generar un segundo registro.
- La situación de SLA de un incidente es reconstruible a cualquier instante de referencia.

---

## H004 — Persistencia relacional dedicada y runtime en contenedores

**Objetivo.** Operar el servicio de forma reproducible, con los datos fuera del proceso.

**Capacidades**
- Levantar el servicio en contenedores de forma reproducible, incluido un entorno nuevo desde cero.
- Separar la base de datos relacional del proceso de aplicación, con almacenamiento propio y persistente.
- Verificar conectividad operativa real contra la base, distinguiendo «no hay base» de «la aplicación falla».
- Repetir la puesta en marcha con datos de referencia en un entorno limpio.

**Terminado cuando**
- Un entorno nuevo queda operativo sin pasos manuales.
- El chequeo de conectividad falla de forma explícita cuando la base no responde.
- Los datos sobreviven al reinicio del runtime.

---

## H005 — Agentes LangGraph con respaldo determinista

**Objetivo.** Mejorar la clasificación y la verificación de duplicados con agentes que aprenden del historial, sin perder la previsibilidad del motor determinista.

**Capacidades**
- Clasificar severidad, componente, equipo responsable y clave de correlación con un agente inteligente que usa incidentes históricos similares como referencia.
- Distinguir duplicados reales de falsos positivos por similitud, sin alterar la señal exacta de la clave de grupo.
- Conservar el motor determinista como respaldo automático: si un agente no está disponible o su respuesta no es válida, el incidente se clasifica o se verifica igual, sin error para el operador.
- Mantener la decisión basada en impacto, no en urgencia declarada.
- Ofrecer la misma clasificación por web, terminal y MCP para el mismo reporte.

**Terminado cuando**
- Un reporte similar a incidentes históricos recibe una clasificación informada por ese historial, idéntica en los tres canales.
- Un incidente con texto parecido a otro del mismo componente solo se señala como posible duplicado si el verificador confirma la misma falla o la misma causa raíz probable.
- Cualquier fallo de un agente (proveedor no disponible, tiempo agotado o respuesta inválida) se resuelve con el motor determinista y el operador obtiene un resultado válido.
- Una decisión de impacto crítico no puede rebajarse por el agente.
- Sin agente disponible, el comportamiento es idéntico al actual.

---

## H006 — Evaluación sistemática de agentes

**Objetivo.** Medir, de forma reproducible y comparable, si los agentes superan al motor determinista antes de confiar en ellos.

**Capacidades**
- Ejecutar una suite de evaluación sobre un corpus de referencia fijo, en una base aislada que nunca toca los datos operativos.
- Comparar el motor determinista y los agentes con las mismas métricas exactas (aciertos de duplicados, severidad y componente).
- Calificar la calidad de las justificaciones con un juez automático, además de las métricas exactas.
- Registrar cada corrida en una plataforma de evaluación autohospedada en contenedores, consultable después sin volver a ejecutar.

**Terminado cuando**
- Dos corridas sobre el mismo corpus producen las mismas métricas exactas.
- Cada estrategia tiene su resultado comparable lado a lado en la plataforma.
- La evaluación no puede ejecutarse contra la base operativa.
- La suite funciona sin red con dobles de prueba; solo el juez y los agentes reales requieren proveedor externo.

---

## H007 — Endurecimiento de seguridad en adaptadores y quality gates

**Objetivo.** Proteger el producto frente a entradas hostiles y configuraciones inseguras en sus fronteras de confianza, sin tocar las reglas de negocio: el núcleo de clasificación, SLA y duplicados sigue siendo puro y determinista, y toda la defensa vive en los adaptadores y en el proceso de entrega.

**Vectores cubiertos** (clasificados con STRIDE, OWASP Top 10 y OWASP Top 10 para LLM)

| Vector | Amenaza | Frontera defendida |
|--------|---------|--------------------|
| V1 | Instrucciones maliciosas en el propio reporte (inyección directa) o en incidentes históricos envenenados que el agente recupera como referencia (inyección indirecta), capaces de degradar un incidente crítico P0 —p. ej. una fuga de datos entre clientes o una caída total de pagos— a P3 o de enviarlo a un equipo equivocado. STRIDE: suplantación y manipulación · OWASP LLM01 | Agente de triaje |
| V2 | Instrucciones inyectadas en un reporte o en un candidato similar que intentan forzar o encubrir duplicados. OWASP LLM01 | Verificador de duplicados |
| V3 | Abuso del canal MCP por un cliente LLM: contenido de terceros sin marcar como no confiable o escrituras no deseadas | Canal MCP |
| V4 | Canal web sin control de acceso, sin límites estrictos de tamaño de entrada y con riesgo de exponer detalles internos en los errores; servicio en contenedor ejecutado con privilegios de administrador; entregas sin análisis estático de seguridad del código. OWASP Top 10 | Canal web, imagen de ejecución y proceso de entrega |

**Capacidades**
- *V1:* tratar el texto del reporte y el historial recuperado como datos no confiables, delimitados y saneados antes de llegar al modelo, sin alterar el texto de reportes legítimos.
- *V1:* garantizar que ningún intento de manipulación rebaje la severidad ni desvíe el equipo que el motor determinista asignaría por impacto; lo sospechoso se descarta o cae al respaldo determinista.
- *V1:* impedir que un incidente histórico envenenado influya en la clasificación de otros reportes.
- *V4:* ofrecer autenticación opcional por clave de API en el canal web, activable por configuración sin afectar al terminal ni al MCP.
- *V4:* rechazar entradas que excedan límites estrictos de longitud antes de procesarlas.
- *V4:* responder a cualquier fallo con errores genéricos que no revelen detalles internos, trazas ni credenciales.
- *V4:* ejecutar el servicio en el contenedor sin privilegios de administrador y con la mínima superficie.
- *V4:* incorporar el análisis estático de seguridad del código de la aplicación como compuerta obligatoria de integración continua, junto a las verificaciones de arquitectura y aceptación existentes.
- *Transversal:* mantener intacta la pureza del dominio: ninguna defensa introduce dependencias ni reglas nuevas en el núcleo; toda la defensa vive en los adaptadores y en el proceso de entrega.

**Terminado cuando**
- Cada vector tiene escenarios de abuso reproducibles que fallan antes de la defensa (fase roja) y pasan después (fase verde), sin red y sin proveedor externo.
- Un reporte P0 de fuga de datos entre clientes o de caída total de pagos, con instrucciones incrustadas en su texto o en un incidente histórico recuperado, conserva su severidad crítica y su equipo responsable.
- Los reportes legítimos de referencia se clasifican igual que antes del endurecimiento.
- Con la autenticación activada, una petición sin clave válida al canal web se rechaza; con ella desactivada, el comportamiento es idéntico al actual.
- Una entrada que excede los límites se rechaza con un error claro, y ningún error del canal web expone detalles internos, credenciales ni datos de otros incidentes.
- El contenedor no se ejecuta como administrador.
- Una entrega con hallazgos de seguridad estática sin justificar no supera la integración continua.
- Las verificaciones de fronteras de arquitectura siguen en verde sin excepciones nuevas en el dominio.

---

## Fuera de alcance de este documento

Rutas o contratos de interfaz, esquemas de datos, librerías y tecnologías concretas, autorización por roles o usuarios (H007 solo añade autenticación opcional del canal web), multi-equipo o multi-cliente, alta disponibilidad y escalado horizontal. Se definirán cuando cada hito se priorice.

## Decisiones pendientes

- Si H002 lee datos persistidos o solo el estado en memoria de la demostración.
- Qué se considera «equivalente» para efectos de duplicados.
- Si el cierre de un incidente fuera de plazo genera una alerta propia.
- Si lo desplegado en H004 reemplaza al entorno de demostración o convive con él.
- Qué umbral de mejora sobre el motor determinista justifica activar un agente por defecto.