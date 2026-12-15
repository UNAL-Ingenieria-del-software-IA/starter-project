# ADR-009: Seguridad y guardrails de agentes como defensa en profundidad en los adaptadores, con el dominio intacto
- **Estado**: Aceptado (2026-12-15, decisión del usuario)
- **Fecha**: 2026-12-14
- **Autor(es)**: Equipo de Ingeniería IncidentOps
- **Reemplaza a**: *(ninguno)*
---

## 1. Contexto y Problema

ADR-007 puso dos componentes basados en LLM detrás de puertos: el verificador de
duplicados y el agente de triaje. Los dos reciben texto escrito por terceros: el reporte
del incidente y los incidentes históricos que la búsqueda semántica recupera como
contexto. Ese texto puede llevar instrucciones dirigidas al modelo. Una directiva en el
reporte (inyección directa) o en un incidente histórico envenenado (inyección indirecta
por RAG) puede rebajar un incidente crítico, por ejemplo una fuga de datos entre clientes
o una caída total de pagos, de P0 a P3, o desviarlo a un equipo equivocado. STRIDE lo
clasifica como suplantación y manipulación, y OWASP Top 10 para LLM como LLM01. Es el
error más costoso del sistema, y el respaldo determinista de ADR-007 no lo evita: el
agente responde con un veredicto válido, solo que manipulado.

A la vez, los canales de entrada exponen el sistema a riesgos clásicos (OWASP Top 10):
peticiones sin control de acceso, entradas desmesuradas y errores que revelan detalles
internos. El canal MCP añade un riesgo propio: un cliente LLM puede tomar como
instrucciones los textos de incidentes que recibe.

La decisión a registrar es **una sola**: en qué capa de la arquitectura hexagonal viven
los controles de seguridad frente a entradas hostiles y a la manipulación de los agentes.
Las restricciones que la condicionan son estas:

- **Núcleo puro y determinista.** `domain/` no hace E/S, no importa frameworks y se
  prueba sin red (Art. 1.2, 1.3, 3.3). Es la única fuente de las reglas de severidad,
  equipos y claves de grupo (Art. 1.1).
- **Severidad por impacto (Art. 1.4).** Ninguna redacción del reporte, legítima u
  hostil, puede cambiar la severidad que el impacto justifica.
- **Pruebas 100 % offline.** Cada vector debe poder reproducirse como escenario de abuso
  sin proveedor externo, con dobles del modelo.
- **Sin dependencias nuevas sin ADR.** El stack de agentes ya acumula desviaciones
  abiertas (Art. 3.2). Una defensa que exija otra dependencia o servicio las amplía.
- **Egreso de datos ya en tensión.** El texto de los incidentes ya sale hacia el
  proveedor de modelos sin ADR de stack (D-G2, D-G4, D-G11). Una defensa que lo envíe a
  un tercero más empeora esa desviación.

Esta decisión es difícil de revertir. Fija qué capa es dueña de la confianza en el texto
de terceros, dónde se vigila cada frontera y qué garantías de seguridad se pueden probar
sin red. Mover la defensa después obliga a reescribir los escenarios de abuso y a
reabrir las fronteras de arquitectura que vigilan Ruff y la prueba AST.

Este ADR no decide los patrones concretos de detección, los límites de tamaño, el
mecanismo de la clave de acceso, la configuración del contenedor ni la compuerta de
análisis estático en integración continua. Eso pertenece a la especificación del hito
H007. Tampoco autoriza el egreso de texto de incidentes al proveedor de modelos, que
sigue pendiente del ADR de stack.

---

## 2. Opciones Consideradas

1. **Opción A — Defensa en profundidad en los adaptadores: guardrails puros en los
   adaptadores secundarios y controles de frontera en los primarios**:
   - *Ventajas*:
     - El dominio y la aplicación no cambian. Ni la pureza ni las fronteras vigentes
       necesitan excepciones nuevas.
     - Cada control vive junto a la frontera de confianza que protege. Los adaptadores de
       salida sanean y delimitan el texto de terceros antes del modelo y filtran su
       respuesta después. Los canales controlan el acceso, el tamaño de la entrada y la
       forma de los errores.
     - El módulo de guardrails es puro, sin red ni dependencias nuevas, así que se prueba
       offline como el dominio. Es compartido: lo aplica cualquier agente, no solo el que
       lo introdujo.
     - La decisión final sigue anclada al dominio: el agente nunca puede bajar de lo que
       las reglas deciden por impacto, que es el piso crítico de ADR-007. Si la respuesta
       es sospechosa, se descarta o se usa el respaldo determinista. El guardrail no
       reimplementa reglas de severidad (Art. 1.1).
     - No añade latencia de red, coste por llamada ni egreso de datos.
   - *Desventajas*:
     - La detección basada en patrones es incompleta por naturaleza: un atacante puede
       usar redacciones que no se enumeraron. Por eso la garantía estructural recae en
       el piso del dominio y en la delimitación del texto, no en la detección.
     - Los patrones pueden alterar reportes legítimos (falsos positivos) o endurecer el
       prompt hasta que el modelo rechace duplicados reales. Ya ocurrió con un caso
       dorado de duplicados (spec 007 FR-005). Cada cambio exige reevaluar con los
       benchmarks de spec 009/012.
     - Hay controles repartidos en varios adaptadores, con el riesgo de que un canal o
       agente nuevo se componga sin ellos. Solo los escenarios de abuso por vector lo
       vigilan; la estructura no lo impide.
   **Resultado:** Seleccionada.

2. **Opción B — Modelo guardia o proxy externo delante del LLM (tipo Llama Guard, Prompt
   Guard o un gateway de IA)**:
   - *Ventajas*:
     - Un clasificador entrenado para detectar inyecciones generaliza mejor que una
       lista de patrones ante redacciones nuevas.
     - Concentra la política de contenido en un único punto, independiente de cada
       agente, y la mantiene un tercero especializado.
     - Es una práctica reconocida en despliegues de LLM en producción.
   - *Desventajas*:
     - Añade un modelo o servicio más, que hay que autohospedar o contratar: otra
       dependencia sin ADR y otra pieza en Compose, en un entorno que ya opera en
       máquinas de desarrollo.
     - Si es externo, el texto de los incidentes sale hacia un tercero más y la
       desviación de egreso abierta empeora.
     - Su veredicto no es determinista ni reproducible offline. Los escenarios de abuso
       tendrían que simularlo y perderían valor como evidencia.
     - Añade latencia y un punto de fallo al camino de triaje y de creación. Además, si
       el guardia no responde, hay que decidir entre bloquear o dejar pasar.
     - No cubre los riesgos de los canales (control de acceso, tamaño, errores), así que
       igualmente harían falta controles en los adaptadores primarios.
     - Sobre todo, no garantiza la invariante de negocio. Un guardia puede dejar pasar un
       texto que manipula la severidad sin parecer un ataque. Seguiría haciendo falta el
       piso del dominio.
   **Resultado:** Descartada como base de la estrategia. Sigue siendo compatible como capa
   adicional futura detrás del mismo punto de los adaptadores, con su propio ADR.

3. **Opción C — Validación de prompts y detección de inyecciones dentro del dominio**:
   - *Ventajas*:
     - La regla de qué texto es hostil quedaría junto a las demás reglas de negocio,
       en una fuente única.
     - Aplicaría a todos los canales y agentes por construcción, sin riesgo de que un
       adaptador nuevo la omita.
     - El dominio ya es puro y se prueba offline, así que la detección heredaría esas
       propiedades.
   - *Desventajas*:
     - Mete en el núcleo conceptos que no son del negocio de incidentes: prompts,
       delimitadores para un modelo, formato de mensajes y candidatos recuperados de un
       almacén vectorial. Cambiarían con cada proveedor o técnica de ataque.
     - Acopla el dominio a la existencia de agentes LLM, que ADR-007 dejó como un
       adaptador opcional detrás de un puerto. Sin agente compuesto, el dominio cargaría
       una defensa sin objeto.
     - Toda mejora de patrones pasaría a ser un cambio de dominio. Exigiría actualizar en
       el mismo cambio `_run_demo`, la auditoría graduada y los escenarios BDD (Art. 1.12)
       por algo que no altera ninguna regla de triaje.
     - Un saneamiento aplicado en el núcleo podría modificar el texto que usan las reglas
       deterministas y cambiar clasificaciones que hoy son el oráculo.
     - No cubre los riesgos de los canales, que por definición viven en los adaptadores
       primarios (Art. 2.5).
   **Resultado:** Descartada: compromete la pureza y el propósito del dominio sin ganar
   una garantía que la Opción A no ofrezca.

---

## 3. Decisión Arquitectónica

Se adopta la **Opción A**. Es la única que defiende cada frontera de confianza sin añadir
dependencias, red ni egreso de datos, y sin reabrir el núcleo. Además se puede probar por
completo offline. La garantía de negocio, que un intento de manipulación nunca rebaja
lo que el impacto exige, no depende de detectar el ataque: la da el dominio, que sigue
siendo el piso de toda decisión del agente. La detección y la delimitación reducen la
superficie; el dominio fija el límite.

**Responsabilidades resultantes**

- **`domain` — sin cambios.** Sigue siendo el oráculo de severidad, equipo y clave de
  grupo y el piso crítico frente al agente. No conoce prompts, delimitadores, modelos ni
  claves de acceso.
- **`application` — sin cambios estructurales.** Los puertos de ADR-007 siguen siendo el
  contrato. Los tipos de valor que ya transportan (reportes, candidatos similares) son lo
  único que el guardrail necesita conocer.
- **`adapters/outbound` — guardrails de agentes.** Un módulo puro y compartido, sin red
  ni dependencias externas, que todo adaptador basado en LLM aplica en dos puntos:
  - *antes del modelo*, trata el reporte y el historial recuperado como datos no
    confiables: los sanea, los delimita y marca los candidatos sospechosos;
  - *después del modelo*, filtra la respuesta: descarta lo que proviene de contenido
    marcado y nunca acepta un veredicto por debajo del dominio; ante duda usa el
    respaldo determinista.

  El verificador de duplicados ya lo aplica. El agente de triaje debe adoptarlo bajo
  esta misma decisión.
- **`adapters/inbound` — controles de frontera por canal.** Cada canal se protege a sí
  mismo antes de llamar al caso de uso: control de acceso opcional, límites de tamaño de
  la entrada, errores genéricos sin detalles internos y, en MCP, marcado del contenido de
  terceros como no confiable para el cliente LLM. Ninguno de estos controles ramifica
  dentro de `application` ni de `domain` (Art. 2.5).
- **Raíz de composición.** Decide con qué configuración de seguridad arranca cada canal,
  igual que hoy decide qué agente se compone. El núcleo no lee esa configuración.

**Fronteras de confianza resultantes**

```mermaid
flowchart TB
    CLIENT[["Clientes: web · terminal · cliente LLM (MCP)"]]

    subgraph INBOUND["adapters/inbound — controles de frontera"]
        CTRL["Acceso opcional · límites de entrada<br/>errores genéricos · marcado no confiable (MCP)"]
    end

    subgraph APPLICATION["application — casos de uso y puertos (sin cambios)"]
        SVC["IncidentService"]
        PORTS(["Puertos de triaje, duplicados<br/>y búsqueda semántica"])
    end

    subgraph DOMAIN["domain — núcleo puro (sin cambios)"]
        RULES["Reglas por impacto<br/>piso crítico · vocabulario cerrado"]
    end

    subgraph OUTBOUND["adapters/outbound — agentes LLM"]
        GUARD["Guardrails puros compartidos<br/>saneo · delimitación · filtro de salida"]
        AGENTS["Agente de triaje<br/>verificador de duplicados"]
        VEC["Almacén vectorial<br/>historial no confiable"]
    end

    PROVIDER[["Proveedor LLM externo"]]

    CLIENT --> CTRL
    CTRL --> SVC
    SVC --> PORTS
    SVC --> RULES
    AGENTS -.->|"implementa"| PORTS
    AGENTS --> GUARD
    AGENTS --> RULES
    AGENTS --> VEC
    AGENTS --> PROVIDER
```

Las flechas apuntan hacia lo que se depende. El texto de terceros entra por dos fronteras:
los canales y el historial recuperado. Las dos se defienden en adaptadores. `domain` y
`application` no tienen dependencias nuevas, y el proveedor solo es alcanzable desde
`adapters/outbound`, siempre a través de los guardrails.

---

## 4. Consecuencias y Trade-offs

- **Positivas**:
  - **Núcleo intacto.** Las reglas TID251 y la prueba de arquitectura vigentes cubren
    la nueva defensa sin excepciones. El oráculo graduado no cambia.
  - **Garantía de negocio independiente de la detección.** Aunque un ataque no se
    detecte, el agente no puede rebajar lo que el dominio decide por impacto. La
    detección mejora la calidad; no sostiene la invariante.
  - **Seguridad verificable offline.** Cada vector se reproduce como escenario de abuso
    con dobles del modelo, primero en rojo y después en verde, sin red ni cuota.
  - **Una sola defensa para todos los agentes.** El módulo compartido evita que cada
    agente invente su propio saneamiento y permite mejorar los patrones una vez.
  - **Sin coste operativo ni egreso adicional.** No hay servicio nuevo que levantar,
    latencia de red ni tercero que reciba datos.
  - **Abierta a capas adicionales.** Un modelo guardia (Opción B) se podría añadir más
    adelante en el mismo punto de los adaptadores, con su propio ADR, sin tocar el
    núcleo.
- **Negativas / Trade-offs**:
  - **Detección incompleta.** Los patrones no generalizan ante redacciones nuevas. Hay
    que mantenerlos ante cada ataque conocido y asumir que siempre habrá falsos
    negativos.
  - **Coste en calidad.** Un prompt endurecido puede hacer que el modelo rechace casos
    legítimos, como ya pasó con un duplicado real. Cada cambio en los guardrails exige
    reevaluar los benchmarks, y una sola corrida no basta porque el modelo no es
    determinista.
  - **Controles repartidos.** La seguridad de un canal o agente nuevo depende de que se
    componga con sus controles. Solo los escenarios de abuso lo vigilan, no la
    estructura.
  - **Aplicación pendiente.** Hoy el agente de triaje no aplica los guardrails. Hasta que
    lo haga, esta decisión describe el estado objetivo para ese adaptador, no el actual.
  - **Gobernanza abierta sin resolver.** Este ADR no autoriza el egreso de texto de
    incidentes al proveedor ni registra las dependencias de los agentes. Esas
    desviaciones siguen pendientes del ADR de stack, igual que la ubicación del canal MCP
    frente al Art. 2.5.
