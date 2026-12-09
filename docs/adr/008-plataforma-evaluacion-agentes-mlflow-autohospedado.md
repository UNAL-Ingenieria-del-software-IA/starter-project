# ADR-008: Evaluación de agentes en un perfil de contenedores aislado con MLflow 3 autohospedado, fuera de la topología hexagonal
- **Estado**: Aceptado
- **Fecha**: 2026-12-09
- **Autor(es)**: Equipo de Ingeniería IncidentOps
- **Reemplaza a**: *(ninguno)*
---

## 1. Contexto y Problema

ADR-007 puso detrás de puertos dos componentes que dependen de un LLM: el verificador de
duplicados y el agente de triaje LangGraph. Cada uno tiene un respaldo determinista. La
arquitectura garantiza que el sistema funcione sin el agente. No dice si el agente mejora
al motor determinista ni cuánto. El hito H006 del roadmap pide responder esa pregunta de
forma sistemática. Hay que comparar, con métricas exactas y con un juez automático sobre
las justificaciones, las estrategias heredadas y las agénticas sobre un corpus fijo. El
resultado de cada corrida debe quedar consultable después.

La decisión a registrar es **una sola**: dónde vive la evaluación respecto al sistema y
sobre qué plataforma se registran y comparan sus corridas. Las restricciones que la
condicionan son estas:

- **Núcleo sin librerías de evaluación.** `src/domain/` y `src/application/` no pueden
  depender de un SDK de evaluación ni de trazas (Art. 1.2, 3.3). Las reglas TID251 ya
  vigilan esas fronteras.
- **Datos operativos intactos.** Sembrar, truncar y reindexar el corpus nunca debe tocar
  la base operativa `db` ni su volumen (ADR-004).
- **Local y coherente con la topología de contenedores.** El proyecto ya se opera con
  Compose: `db` y `api` en el runtime, y `db-test` bajo un perfil. La plataforma debe
  levantarse igual, en el loopback y en una máquina de desarrollo.
- **Sin licencias pagas ni cuentas externas.** Un curso y un equipo pequeño deben poder
  reproducir la evaluación sin suscripción, sin registro en un SaaS y sin enviar trazas a
  un tercero que no sea el proveedor de modelos ya en uso.

Esta decisión es difícil de revertir. Fija el SDK con el que se escriben los scorers y los
jueces, el formato en que se guardan corridas y trazas, y la frontera entre el paquete
de evaluación y el sistema. Cambiar de plataforma obliga a reescribir los evaluadores y
a perder la comparabilidad con las corridas históricas.

Este ADR no decide el corpus, las métricas concretas, los umbrales de aceptación ni el
modelo del juez, que pertenecen a la especificación. Tampoco autoriza el envío de texto
de incidentes al proveedor de modelos. Ese egreso sigue siendo la desviación abierta de
spec 006/007/009.

---

## 2. Opciones Consideradas

1. **Opción A — MLflow 3 autohospedado en un perfil `eval` de Compose**: es un contenedor
   liviano con la imagen oficial fijada en `v3.18.0` y un almacén SQLite sobre volumen
   propio. Se levanta junto a una base PostgreSQL/pgvector de evaluación dedicada
   (`db-eval`) bajo el mismo perfil. El paquete de evaluación usa el SDK unificado de
   MLflow 3 (`mlflow.genai.evaluate`, `@scorer`, `make_judge`) y el proveedor nativo
   `gemini:/` para el juez.
   - *Ventajas*:
     - Licencia Apache 2.0, sin cuenta ni plan.
     - Un solo contenedor con almacenamiento en volumen, sin dependencias de
       infraestructura adicionales.
     - Se integra con Compose como un perfil más, así que `docker compose up -d` sigue
       levantando solo `db` y `api`.
     - Un único SDK cubre corridas, métricas, trazas, scorers deterministas y jueces LLM,
       sin paquetes satélite.
     - El juez usa el mismo proveedor de modelos que los agentes, sin intermediarios
       adicionales.
     - Tiene una UI de comparación de corridas y una API de lectura que permite
       inspeccionar resultados sin volver a ejecutar.
   - *Desventajas*:
     - El paquete `mlflow` es pesado como dependencia de Python.
     - La API `mlflow.genai` es reciente y cambia entre versiones menores, así que fijar la
       imagen y el cliente es obligatorio.
     - SQLite admite un solo escritor y no sirve para un servidor compartido.
     - El servidor no tiene autenticación, por lo que solo es aceptable en el loopback.
     - La instrumentación de LangGraph no es nativa como en LangSmith y requiere el
       autolog genérico o spans manuales.
   **Resultado:** Seleccionada.

2. **Opción B — LangSmith, con `openevals`/`agentevals`**:
   - *Ventajas*:
     - Es el estándar nativo del ecosistema LangChain/LangGraph, con trazado de grafos
       sin configuración.
     - Su catálogo de evaluadores para trayectorias de agentes ya está hecho.
     - Su UI de datasets y experimentos es madura.
     - Sería la opción de menor fricción si el proyecto ya usara la nube de LangChain.
   - *Desventajas*:
     - El plan gratuito solo existe en la nube y exige una cuenta.
     - Las trazas, con títulos y `raw_text` de incidentes, saldrían a un tercero adicional.
     - El autohospedaje está restringido al plan Enterprise pago sobre Kubernetes, que es
       incompatible con Compose en una máquina de desarrollo.
     - La evaluación no se puede reproducir sin red ni credenciales de la plataforma.
   **Resultado:** Descartada: incumple las restricciones de licencia, cuenta externa y
   ejecución local.

3. **Opción C — Arize Phoenix autohospedado**:
   - *Ventajas*:
     - Un contenedor liviano.
     - Se basa en OpenTelemetry, que es un estándar abierto y portable para las trazas.
     - Tiene buena visualización de trazas de LLM y de agentes.
     - Ofrece evaluadores LLM incluidos.
     - Encaja en Compose como un perfil.
   - *Desventajas*:
     - Su Elastic License 2.0 no es una licencia de código abierto aprobada por la OSI y
       limita ofrecerlo como servicio gestionado. En un repositorio docente que se
       redistribuye, eso añade una condición de licencia que no existe en las alternativas
       Apache/MIT.
     - El SDK está repartido en varios paquetes (instrumentación, evaluadores, cliente)
       que hay que alinear en versión.
     - La gestión de experimentos y la comparación entre corridas es menos central que el
       trazado.
   **Resultado:** Descartada por la licencia y la fragmentación del SDK. Técnicamente
   viable.

4. **Opción D — Langfuse autohospedado**:
   - *Ventajas*:
     - El núcleo es de código abierto bajo MIT.
     - Su UI de trazas, datasets, evaluaciones y anotación humana es muy completa.
     - Tiene integración con LangChain/LangGraph.
     - No requiere cuenta externa.
   - *Desventajas*:
     - El despliegue actual son 6–7 contenedores (web, worker, PostgreSQL, ClickHouse,
       Redis, almacenamiento compatible con S3 como MinIO).
     - Consume mucha RAM y tarda en arrancar en un portátil de desarrollo.
     - Duplica en el perfil `eval` más infraestructura que todo el runtime del producto.
     - Hay que operar y actualizar varios motores de datos ajenos al dominio.
   **Resultado:** Descartada por coste operativo desproporcionado para un entorno local.

---

## 3. Decisión Arquitectónica

Se adopta la **Opción A**. Es la única de las cuatro que cumple a la vez las tres
restricciones duras: se ejecuta localmente en Compose, no exige cuenta ni licencia de
pago y tiene una huella de un contenedor. Además, un único SDK cubre métricas exactas y
juez LLM. LangSmith habría sido la opción natural por el ecosistema, pero exige la nube o
un plan Enterprise. Phoenix y Langfuse son viables, pero la primera añade una licencia no
OSI y la segunda multiplica la infraestructura.

**Estructura resultante**

- **Paquete `evals/` fuera de la topología hexagonal.** Es un consumidor de desarrollo
  del sistema, como lo son las pruebas. Usa solo superficies públicas de `src/`
  (servicio, puertos, adaptadores) y `src/` nunca lo importa. El SDK de evaluación queda
  confinado a este paquete. Las capas `domain`, `application` y `adapters/inbound`
  mantienen el veto a `mlflow` en sus reglas de frontera.
- **Perfil de contenedores `eval`.** Agrupa una base de evaluación dedicada (`db-eval`,
  con volumen, puerto y nombre de base propios) y el servidor `mlflow` (con volumen
  propio). Ninguno arranca con el runtime normal y ambos se publican solo en el loopback.
- **Base operativa intocable.** La evaluación nunca se dirige a `db`. La separación es
  física (otro contenedor, otro volumen) y no una convención de nombres.

```mermaid
flowchart LR
    subgraph SRC["src/ — topología hexagonal"]
        direction TB
        INB["adapters/inbound<br/>REST · CLI · MCP"]
        APP["application<br/>casos de uso y puertos"]
        DOM["domain<br/>núcleo puro"]
        OUT["adapters/outbound<br/>repositorios · pgvector · agentes LangGraph"]
        INB --> APP
        APP --> DOM
        OUT -.->|"implementa puertos"| APP
    end

    EVALS["evals/<br/>paquete de evaluación<br/>SDK MLflow confinado aquí"]

    subgraph RUNTIME["Compose — runtime"]
        DB[("db<br/>base operativa")]
        API["api"]
    end

    subgraph EVALPROFILE["Compose — perfil eval"]
        DBEVAL[("db-eval<br/>base de evaluación")]
        MLFLOW["mlflow<br/>servidor de seguimiento<br/>volumen SQLite"]
    end

    LLM[["Proveedor LLM externo"]]

    API --> INB
    OUT --> DB
    EVALS -->|"superficies públicas"| APP
    EVALS -->|"superficies públicas"| OUT
    EVALS --> DBEVAL
    EVALS --> MLFLOW
    OUT --> LLM
    EVALS -->|"juez"| LLM
```

Las flechas apuntan hacia lo que se depende. Ninguna flecha sale de `src/` hacia `evals/`.
Ninguna flecha une `evals/` con `db`. El perfil `eval` no comparte volúmenes con el
runtime.

---

## 4. Consecuencias y Trade-offs

- **Positivas**:
  - **Núcleo sin cambios.** La evaluación no añade dependencias a `domain` ni a
    `application`. Las fronteras de Ruff y la prueba de arquitectura vigentes la
    excluyen sin excepciones nuevas.
  - **Datos operativos protegidos por estructura.** Truncar y resembrar la base de
    evaluación no puede afectar a `db`, porque viven en contenedores y volúmenes
    distintos.
  - **Reproducible en cualquier máquina del curso.** Basta Compose y un perfil, sin
    cuentas ni suscripciones. El runtime normal no cambia ni consume más recursos.
  - **Corridas comparables e inspeccionables a posteriori.** Las métricas, las trazas y
    los veredictos del juez quedan persistidos en un volumen y se consultan sin
    reejecutar ni gastar cuota del proveedor.
  - **Un solo modelo mental para evaluar.** Los scorers deterministas y los jueces LLM se
    expresan con el mismo SDK y se registran en el mismo experimento.
- **Negativas / Trade-offs**:
  - **Composición fuera de la raíz.** `evals/` ensambla repositorio, almacén vectorial y
    detectores por su cuenta, en tensión con Art. 2.8. Este ADR lo legitima como
    consumidor de desarrollo, pero la constitución debe reconocer esa excepción o la
    desviación D-G9 sigue abierta.
  - **Dependencia pesada y API joven.** `mlflow` amplía el entorno de desarrollo y su API
    `genai` evoluciona rápido. Imagen y cliente deben fijarse y actualizarse juntos, y
    cada salto de versión puede romper scorers o jueces.
  - **Más datos sensibles en un segundo almacén.** Las trazas guardan títulos y
    `raw_text` en el volumen de MLflow, que no tiene autenticación. La única protección es
    el loopback, y no sirve como plataforma compartida sin otra decisión.
  - **Egreso al proveedor no resuelto.** El juez envía texto de incidentes al proveedor
    de modelos (D-G11). Este ADR no autoriza ese egreso ni registra el resto del stack
    (`langgraph`, `langchain-google-genai`). El ADR de stack sigue pendiente.
  - **Menos integración nativa con LangGraph** que LangSmith. Las trayectorias del grafo
    se observan con autolog genérico o spans manuales, y los evaluadores de trayectoria
    del ecosistema LangChain no se reutilizan tal cual.
  - **Escala limitada.** El almacén SQLite de un solo escritor sirve para un desarrollador
    o un CI, no para un equipo que evalúa en paralelo contra un servidor común.
    Compartirlo exigiría otra base de datos y una decisión nueva.
