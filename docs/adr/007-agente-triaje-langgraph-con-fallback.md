# ADR-007: Clasificación de triaje detrás de un puerto, con agente LangGraph y reglas deterministas como respaldo

- **Estado**: Aceptado
- **Fecha**: 2026-11-30
- **Autor(es)**: Equipo de Ingeniería IncidentOps
- **Reemplaza a**: ADR-003 §3, parcialmente (el pipeline de reglas del dominio deja de ser el
  único clasificador de triaje y pasa a ser la línea base y el respaldo detrás de un puerto).
  Desplaza también la restricción de triaje exclusivamente determinista por reglas de la
  Constitución (Art. 1.3 y 1.5 aplicados al triaje), sujeta a la enmienda explícita que exige
  su Art. 4.1.

---

## 1. Contexto y Problema

ADR-003 ubicó el triaje en el dominio como un pipeline puro de reglas
(`extract_signals → decide_severity → route_component → correlate_batch`) y la Constitución
lo consagra como invariante y determinista (Art. 1.3, 1.5). Esa decisión garantizó paridad
entre canales y una auditoría graduada reproducible, pero el motor reconoce el impacto solo
cuando el reporte usa el vocabulario que sus expresiones regulares enumeran. En la práctica
eso produce tres clases de error estructural, no corregibles añadiendo una regla más:

- **Paráfrasis.** Un reporte que describe el mismo impacto con otras palabras no activa
  ninguna señal. El caso trabajado en clase, INC-3102 («los clientes no reciben el email que
  confirma su compra») frente a INC-3101 («los correos de confirmación de pedido no
  llegan»), queda sin clave de grupo ni señal de impacto por las reglas; solo la búsqueda
  semántica de spec 006/007 lo relaciona.
- **Falsos positivos por palabras aisladas.** La detección por coincidencia léxica no
  modela negación, contexto ni intención: un término suelto puede activar o inhibir una
  señal con independencia de lo que el reporte afirma. Las trampas de urgencia como «hoy»
  solo están neutralizadas porque se enumeraron una a una; cada redacción nueva exige otra
  expresión.
- **Falsos negativos de seguridad.** Una exposición entre organizaciones (IDOR/BOLA) se
  clasifica P0 solo si el texto contiene las pistas de aislamiento multi-tenant previstas.
  Una descripción equivalente redactada en lenguaje de negocio («veo facturas que no son de
  mi empresa al cambiar un número en el enlace») puede quedar con severidad baja, que es el
  error más costoso del sistema.

Al mismo tiempo, el sistema debe seguir clasificando de forma **determinista y disponible**
sin red, sin credenciales del proveedor o con la cuota del modelo agotada: la CLI, las
pruebas, la regresión `_run_demo()` y la auditoría sobre `data/sample_incidents.json` no
pueden depender de un servicio externo, y un incidente P0 no puede quedarse sin clasificar
porque el proveedor no responde.

La decisión a registrar es **una sola**: dónde vive y cómo se compone un clasificador de
triaje basado en LLM respecto del núcleo determinista. No decide el modelo concreto, el
prompt, el umbral de confianza, el contrato público de respuesta ni la autorización de
envío de texto de incidentes a un proveedor externo; esto último sigue siendo la
desviación abierta de spec 006/007, que este ADR no subsana.

Es difícil de revertir porque fija qué capa es dueña del resultado de triaje, qué
garantías de determinismo ofrece cada canal y en qué dirección apuntan las dependencias
hacia el proveedor de modelos.

---

## 2. Opciones Consideradas

1. **Opción A — Reemplazar el motor de reglas por un clasificador LLM dentro de `src/domain/`**:
   - *Ventajas*: un único clasificador y un único camino de código; el entendimiento
     semántico llega a todos los canales sin composición adicional; elimina el
     mantenimiento de expresiones regulares y listas de trampas léxicas; menos piezas que
     cualquier alternativa con puerto.
   - *Desventajas*: el dominio importaría `langchain-google-genai`/`langgraph`, leería
     credenciales y haría E/S de red, violando la pureza (Art. 1.2), la independencia del
     núcleo (Art. 3.3) y las reglas TID251 que ya vigilan esa frontera; el triaje dejaría
     de funcionar sin red o sin cuota, y no habría respaldo determinista para un P0; la
     auditoría graduada y `_run_demo()` dejarían de ser reproducibles; probar el dominio
     exigiría simular un proveedor externo; cambiar de proveedor reabriría el núcleo.
   **Resultado:** Descartada: cambia exactitud semántica por la pérdida de la propiedad que
   el resto del sistema da por garantizada (un dominio puro, determinista y siempre disponible).

2. **Opción B — `TriageClassifierPort` en `application`, reglas en el dominio como línea
   base y respaldo, agente LangGraph como adaptador de salida**:
   - *Ventajas*: el dominio no cambia de pureza ni de dependencias; el motor de reglas
     sigue siendo el oráculo graduado y el resultado garantizado cuando el agente no está
     disponible; el proveedor queda confinado a `src/adapters/outbound/`, como ya ocurre con
     embeddings y el verificador de duplicados (spec 006/007), y las fronteras de Ruff y la
     prueba de arquitectura lo siguen vigilando sin cambios; el agente puede reutilizar
     `IncidentSemanticSearchPort` para recuperar incidentes previos como contexto, sin un
     segundo acceso al almacén vectorial; los canales siguen invocando un solo caso de uso,
     así que la paridad REST/CLI/MCP se conserva por construcción para una misma
     composición; la raíz de composición decide qué clasificador se inyecta, igual que hoy
     decide entre detector heurístico y LangGraph.
   - *Desventajas*: dos implementaciones del mismo contrato que pueden discrepar en un mismo
     reporte; el determinismo del Art. 1.3 pasa a depender de la composición (garantizado
     con reglas, no con el agente), lo que exige una enmienda constitucional explícita;
     el dominio sigue siendo dueño del vocabulario cerrado (severidades, equipos,
     componentes, claves de grupo), de modo que la salida del agente debe proyectarse y
     validarse contra él en lugar de definirlo; se añade latencia, coste por llamada y una
     dependencia operativa del proveedor en el camino de creación; las pruebas deben
     inyectar dobles del agente para seguir siendo deterministas.
   **Resultado:** Seleccionada.

3. **Opción C — Mantener solo reglas y ampliar el léxico (sinónimos, negaciones, más
   patrones de seguridad)**:
   - *Ventajas*: cero dependencias y cero egreso de datos; determinismo, disponibilidad y
     auditoría intactos sin enmienda; cada mejora es una regla revisable y explicable en el
     `analysis`.
   - *Desventajas*: ataca los síntomas caso por caso; la paráfrasis es abierta y no
     enumerable, así que cada redacción nueva vuelve a fallar hasta que alguien añade su
     patrón; el crecimiento de patrones aumenta la probabilidad de falsos positivos por
     coincidencia aislada, el problema que se quiere reducir; los falsos negativos de
     seguridad se descubren después de ocurrir.
   **Resultado:** Descartada como solución estructural; sigue siendo la vía para mejorar la
   línea base, que la opción B conserva.

---

## 3. Decisión Arquitectónica

Se adopta la **Opción B**.

Es la única de las tres que añade comprensión semántica sin trasladar el proveedor al
núcleo ni hacer depender la disponibilidad del triaje de un servicio externo. Reutiliza
el mismo patrón que el proyecto ya aplicó con éxito a la detección de duplicados: el caso
de uso depende de un puerto; la implementación con LLM es un adaptador de salida; la
implementación determinista permanece como línea base; y la raíz de composición elige.

**Responsabilidades resultantes**

- **`application` — `TriageClassifierPort`.** Contrato mínimo, declarado con
  `typing.Protocol` como el resto de puertos (Art. 2.4): recibe un reporte y su instante y
  devuelve un `TriageResult` del dominio. El caso de uso de triaje y el de creación
  dependen solo de él; no conocen el proveedor ni ramifican por él.
- **`domain` — `RuleBasedTriageClassifier`.** Envoltura del pipeline actual, sin cambios
  de orden, umbrales ni semántica (Art. 1.5). Satisface el puerto por tipado estructural,
  sin importar `application`, de modo que la dirección de dependencias no se invierte.
  Sigue siendo la fuente del vocabulario cerrado y la base de la auditoría graduada.
- **`adapters/outbound` — `LangGraphTriageAgent`.** Implementa el puerto con un grafo
  LangGraph sobre el proveedor de modelos. Depende de `IncidentSemanticSearchPort` para
  recuperar contexto de incidentes similares y recibe, también a través del puerto de
  triaje, el clasificador determinista como respaldo; su salida se expresa siempre con los
  tipos y conjuntos cerrados del dominio.
- **Raíz de composición.** Único punto que decide qué implementación recibe el servicio y
  con qué respaldo, a partir de la configuración disponible. Sin credenciales o sin
  almacén vectorial, el servicio recibe el clasificador de reglas y el sistema se comporta
  como hoy.

**Fronteras y dirección de dependencias**

```mermaid
flowchart TB
    subgraph INBOUND["adapters/inbound — canales"]
        REST["REST"]
        CLI["CLI"]
        MCP["MCP"]
    end

    subgraph APPLICATION["application — casos de uso y puertos"]
        SVC["IncidentService"]
        PTRIAGE(["TriageClassifierPort<br/>typing.Protocol"])
        PSEM(["IncidentSemanticSearchPort<br/>typing.Protocol"])
    end

    subgraph DOMAIN["domain — núcleo puro y determinista"]
        RULES["RuleBasedTriageClassifier<br/>pipeline de reglas"]
        VOCAB["TriageResult · severidades · equipos<br/>claves de grupo"]
    end

    subgraph OUTBOUND["adapters/outbound — integraciones"]
        AGENT["LangGraphTriageAgent"]
        VEC["Almacén vectorial<br/>pgvector"]
    end

    PROVIDER[["Proveedor LLM externo"]]
    ROOT["Raíz de composición"]

    REST --> SVC
    CLI --> SVC
    MCP --> SVC
    SVC --> PTRIAGE
    SVC --> VOCAB
    RULES --> VOCAB
    RULES -.->|"satisface"| PTRIAGE
    AGENT -.->|"implementa"| PTRIAGE
    AGENT -->|"respaldo vía puerto"| PTRIAGE
    AGENT --> PSEM
    AGENT --> VOCAB
    AGENT --> PROVIDER
    VEC -.->|"implementa"| PSEM
    ROOT -.->|"compone"| SVC
    ROOT -.->|"compone"| AGENT
    ROOT -.->|"compone"| RULES
```

Las flechas apuntan hacia lo que se depende. `domain` no tiene dependencias salientes fuera
de sí mismo; el proveedor externo solo es alcanzable desde `adapters/outbound`.

---

## 4. Consecuencias y Trade-offs

- **Positivas**:
  - **Comprensión semántica sin reabrir el núcleo.** Paráfrasis, negaciones y
    descripciones de seguridad en lenguaje de negocio se pueden clasificar sin añadir
    dependencias, red ni credenciales a `domain` o `application`.
  - **Disponibilidad determinista garantizada.** Sin red, sin credenciales o sin cuota, el
    sistema clasifica con las reglas; ningún incidente queda sin severidad por una falla
    del proveedor.
  - **Oráculo graduado intacto.** `_run_demo()`, la auditoría sobre
    `data/sample_incidents.json` y las pruebas siguen ejecutándose contra el clasificador
    de reglas y producen la misma salida.
  - **Fronteras ya vigiladas.** El proveedor queda en el mismo lugar que embeddings y el
    verificador de duplicados, así que las reglas TID251 y la prueba de arquitectura
    existentes cubren la nueva pieza sin excepciones.
  - **Sustitución de proveedor o modelo** como un adaptador nuevo más un cambio en la raíz
    de composición.
  - **Reutilización del contexto semántico.** El agente aprovecha el puerto de búsqueda de
    spec 006/007 en lugar de abrir un segundo camino al almacén vectorial.
- **Negativas / Trade-offs**:
  - **Determinismo condicional.** Misma entrada deja de implicar mismo resultado cuando el
    agente está compuesto; el Art. 1.3 debe enmendarse para distinguir el núcleo
    (siempre determinista) de la composición. Hasta esa enmienda, este ADR no puede pasar
    a Aceptado sin abrir una desviación como las de H003 y spec 006/007. (La enmienda llegó
    con la Constitución 4.0.0 —Art. 1.3 y Principio VI—, y por eso el ADR se aceptó.)
  - **Dos verdades posibles por reporte.** Reglas y agente pueden discrepar; un mismo
    incidente puede recibir severidades distintas según la configuración del entorno, y
    la paridad entre canales solo se garantiza dentro de una misma composición.
  - **El dominio sigue siendo dueño del vocabulario (Art. 1.1).** El agente no puede
    introducir equipos, severidades ni claves de grupo nuevas; toda salida debe
    proyectarse sobre los conjuntos cerrados del dominio, lo que limita lo que el modelo
    puede expresar y es código de mapeo que mantener.
  - **Severidad por impacto (Art. 1.4).** Un modelo puede dejarse llevar por la urgencia
    subjetiva que las reglas neutralizan; mantener esa garantía con el agente compuesto
    queda a cargo de la especificación y sus escenarios, no de la estructura.
  - **Egreso de datos y dependencias sin ADR.** El texto de los reportes llegaría al
    proveedor también en el triaje, ampliando el egreso ya registrado como desviación en
    spec 006/007; `langchain-google-genai` y `langgraph` siguen sin el ADR de stack que
    exige el Art. 3.2. Este ADR no resuelve ninguno de los dos.
  - **Coste operativo.** Latencia y coste por llamada en el camino de triaje y creación, y
    una dependencia de cuota externa que antes no existía.
  - **Más superficie de pruebas.** Cada canal necesita verificarse con ambas
    composiciones, y las pruebas deben inyectar dobles del agente para seguir siendo
    reproducibles.
