# Especificación de funcionalidad: Corpus de evaluación aislado en db-eval

**Rama de la funcionalidad**: `008-eval-seed-corpus`

**Creado**: 2026-12-08

**Estado**: Borrador para revisión. Se escribe **antes** de implementar (Constitución, F1).
No modifica ningún archivo de `src/`: añade el paquete `evals/` y su suite de pruebas.

**Entrada**: petición del usuario del 2026-12-08 para diseñar `evals/seed_corpus.py` (con
`evals/__init__.py`), capaz de preparar de forma reproducible el corpus canónico de
evaluación en el contenedor aislado `db-eval`, con guarda de seguridad, reinicio de tablas,
siembra e indexación semántica y un comando ejecutable.

**Respaldo**: `docs/constitution.md` (prevalece sobre esta especificación, los ADR y el
código), `AGENTS.md`, `docker-compose.yml` (perfil `eval`), `.env.example` y las
especificaciones 006 (búsqueda semántica) y 007 (índice pgvector y agentes), de las que se
reutilizan el puerto semántico y el adaptador sin modificarlos.

**Autoridad**: subordinada a la Constitución.

---

## Resumen

La suite de evaluación de IncidentOps necesita un **conjunto de referencia estable** sobre
el que medir recuperación semántica, verificación de duplicados y triaje agéntico. Ese
conjunto no puede vivir en la base del runtime (`db`): una corrida de evaluación que trunca
o siembra tablas no debe poder tocar los incidentes operativos, y una corrida que depende
de lo que quedó de la anterior no es reproducible.

Esta funcionalidad añade un paquete de evaluación, `evals/`, y un módulo,
`evals/seed_corpus.py`, que:

1. **Resuelve y valida** `EVAL_DATABASE_URL` con una guarda explícita: esquema PostgreSQL,
   nombre de base terminado en `_eval` y jamás igual a `DATABASE_URL`.
2. **Reinicia** las tablas de evaluación (`incidents` e `incident_embeddings`) si existen,
   sin tocar `db` ni las políticas SLA.
3. **Siembra e indexa** exactamente ocho incidentes canónicos del fixture
   `data/sample_incidents.json`, dejando fuera `INC-1006` e `INC-1008`, reservados como
   consultas de duplicación.
4. Expone una **función de siembra inyectable**, para probar todo el flujo sin red, sin
   PostgreSQL y sin clave de Gemini.
5. Ofrece un **comando operativo** (`python -m evals.seed_corpus`) que deja `db-eval` listo
   e imprime los ocho identificadores indexados, nunca la URL ni la clave.

El corpus es **infraestructura de evaluación**, no una capacidad del producto: no añade
rutas, subcomandos, herramientas MCP ni campos de contrato, y no cambia el comportamiento de
`src/`.

---

## Clarifications

### Session 2026-12-08

- Q: ¿En qué puerto vive `db-eval`? → A: En `127.0.0.1:5434`, como ya fijan
  `docker-compose.yml` y `.env.example`; `5433` es el `db` del runtime. El módulo **no
  fija** host, puerto ni nombre de base: lee `EVAL_DATABASE_URL` y solo valida las reglas de
  seguridad. Un `db-eval` distinto solo exige cambiar `.env`.
- Q: ¿Qué `duplicate_group_key` lleva el corpus? → A: Claves sintéticas `eval-<ID>`, únicas
  por incidente, salvo `INC-1001`. Las consultas reservadas, al clasificarse, producen las
  claves `payment-availability` (`INC-1006`) y `database-performance-investigation`
  (`INC-1008`); con las claves del dominio, el detector determinista cortocircuitaría y el
  eval nunca ejercería la vía semántica. Las claves del corpus garantizan que la única señal
  posible entre corpus y consulta sea la semántica.
- Q: ¿Qué clave lleva `INC-1001`? → A: `payments-gateway:http-502-outage` (decisión del
  usuario del 2026-12-08). Es un dato fijo del corpus de evaluación, no una clave producida
  por el clasificador: no enmienda el Art. 1.11 ni el formato `<prefijo>-availability` del
  dominio (`specs/001-triage-endpoint-manual.md`, que la descarta como clave del dominio). Como no coincide con
  `payment-availability`, la consulta `INC-1006` sigue sin cortocircuitar por clave.
- Q: ¿Por qué se excluyen `INC-1006` e `INC-1008`? → A: Se reservan como **consultas de
  duplicación**: 1006 debería recuperar 1001 (pasarela de pagos) y 1008 debería recuperar
  1003 (rendimiento del dashboard). Sembrarlos contaminaría el corpus con los propios
  casos de prueba.
- Q: ¿El módulo vive en `src/`? → A: No. `evals/` es un paquete de herramientas de
  desarrollo, fuera de la topología hexagonal y de sus guardas de Ruff. Solo importa
  superficies públicas de `src/` y no modifica ninguna.
- Q: ¿Entra MLflow en este corte? → A: No. `mlflow` ya figura en `pyproject.toml` y en el
  perfil `eval` de Docker, pero este corte solo prepara el corpus; el seguimiento de
  experimentos y las métricas son una especificación posterior.
- Q: ¿La guarda exige además que el host sea `localhost` o el puerto 5434? → A: No. En
  contenedor el host de `db-eval` es `db-eval:5432`; atar la guarda al loopback rompería ese
  caso. Las reglas portables son esquema, sufijo `_eval` e identidad distinta de
  `DATABASE_URL`.
- Q: ¿El reinicio borra las políticas SLA? → A: No. `sla_policies` se conserva; el
  repositorio la re-upserta al inicializar y las políticas son configuración, no datos del
  corpus. Truncarla no aportaría reproducibilidad y complicaría la inicialización.
- Q: ¿Qué pasa si el repositorio siembra la demo `INC-2001…INC-2008` al inicializar?
  → A: Es un efecto conocido de `create_repository("postgresql://…")` cuando `incidents`
  está vacía. `prepare_eval_environment()` inicializa primero (sonda de salud) y **después**
  reinicia las tablas; la demo se borra junto con cualquier corrida anterior. El orden es
  normativo (FR-008) y se prueba en E10.
- Q: ¿Cómo se prueba el comando sin red ni credenciales? → A: La guarda, el cargador del
  fixture y la siembra inyectada se prueban con dobles en memoria. Las pruebas que exigen
  `db-eval` y la API de embeddings se marcan `eval` y se saltan si faltan
  `EVAL_DATABASE_URL` o `GEMINI_API_KEY`.

---

## 1. Alcance

### 1.1 Dentro del alcance

- El paquete `evals/` (`__init__.py` y `seed_corpus.py`).
- La guarda de seguridad de `EVAL_DATABASE_URL`.
- El reinicio de las tablas de evaluación en `db-eval`.
- El cargador del corpus canónico y la siembra con indexación semántica.
- `prepare_eval_environment()` y el comando `python -m evals.seed_corpus`.
- La suite de aceptación `tests/test_spec_008_eval_seed_corpus.py`, offline por defecto y
  con escenarios `eval` para la integración real.
- El marcador `eval` en `[tool.pytest.ini_options]` de `pyproject.toml`.

### 1.2 Fuera del alcance

- Ejecutar las consultas de duplicación (`INC-1006`, `INC-1008`) o calcular métricas.
- Registrar corridas en MLflow, comparar modelos o generar informes.
- Cambiar `src/`, el contrato REST/CLI/MCP o el comportamiento de los agentes.
- Sembrar el runtime (`db`) o la base de pruebas de `pytest` (`db-test`).
- Crear o migrar el esquema: lo hacen los adaptadores existentes.
- Reindexación masiva, concurrencia de dos corridas y limpieza de volúmenes Docker.
- Cambiar `data/sample_incidents.json`; es un fixture graduado compartido con la auditoría
  de triaje.

---

## 2. Contexto y problema

| Situación actual | Consecuencia |
|---|---|
| No existe un corpus de evaluación reproducible | Cada corrida mide sobre el estado que dejó la anterior |
| `db` contiene incidentes operativos y demo | Truncar o sembrar ahí destruiría datos del runtime |
| `create_repository` siembra la demo si la base está vacía | Una base recién truncada se repuebla con `INC-2001…INC-2008` |
| Las consultas de duplicación comparten vocabulario con el corpus | Sin aislamiento, el detector por clave gana y el eval semántico no mide nada |
| La indexación semántica exige Gemini | Una prueba normal no debe depender de red ni de credenciales |

La funcionalidad resuelve las cinco con una guarda estructural, un orden de inicialización
explícito, claves sintéticas y una separación estricta entre pruebas offline e integración.

---

## 3. Arquitectura del entorno de evaluación

```text
uv run --env-file .env python -X utf8 -m evals.seed_corpus
        │
        ├─ resolve_eval_database_url()        # EVAL_DATABASE_URL + guarda
        │
        ├─ create_repository(eval_dsn)        # PostgresIncidentRepository (perezoso)
        │       └─ check_health()             # DDL + políticas + demo si estaba vacía
        │
        ├─ reset_eval_tables(eval_dsn)        # TRUNCATE incidents / incident_embeddings
        │
        ├─ PgVectorIncidentSemanticStore(eval_dsn, api_key=…, model=…)
        │
        ├─ seed_eval_corpus(repository, store)
        │       ├─ repository.save_incident(8 incidentes canónicos)
        │       └─ store.index_incident(8 textos → embeddings Gemini)
        │
        └─ close() de tienda y repositorio
```

- **`db` (runtime)** y **`db-eval`** son bases distintas, con volúmenes distintos. La guarda
  es la frontera: ninguna función de este módulo recibe ni lee `DATABASE_URL` salvo para
  comprobar que la URL de evaluación no coincide con ella.
- **`db-test`** (perfil `test`, base `incidentops`) tampoco es un destino válido: no termina
  en `_eval`.
- El repositorio y la tienda semántica son los adaptadores existentes; el módulo no
  reimplementa persistencia ni búsqueda.
- La única SQL propia del módulo es el `TRUNCATE` de mantenimiento de E7–E9, constante y sin
  parámetros de usuario. No hay SQL de negocio en `evals/`.

---

## 4. Corpus canónico

De los diez reportes de `data/sample_incidents.json` se siembran **ocho** con metadatos
fijados por esta especificación (no derivados del clasificador en tiempo de corrida, para
congelar el ground truth):

| ID | `title` canónico | `component` | `severity` | `recommended_team` | `duplicate_group_key` |
|---|---|---|---|---|---|
| INC-1001 | Pasarela de pagos devuelve HTTP 502 en todas las transacciones con tarjeta | `payment-gateway` | `P0` | `Backend-Core` | `payments-gateway:http-502-outage` |
| INC-1002 | Cuenta bloqueada tras varios intentos de acceso | `auth-identity` | `P2` | `Security-IAM` | `eval-INC-1002` |
| INC-1003 | Dashboard de reportes históricos lento con más de 10.000 órdenes | `application-performance` | `P2` | `Backend-Core` | `eval-INC-1003` |
| INC-1004 | Solicitud de cambio de color del botón de exportar CSV | `frontend-ui` | `P3` | `Backend-Core` | `eval-INC-1004` |
| INC-1005 | Nodo primario de PostgreSQL al 94 % de conexiones con timeouts | `database-cluster` | `P1` | `Data-DBA` | `eval-INC-1005` |
| INC-1007 | Facturas de otra organización visibles al cambiar `company_id` | `security-tenant-isolation` | `P0` | `Security-IAM` | `eval-INC-1007` |
| INC-1009 | Exportación mensual a Excel demora unos 20 segundos | `reporting-export` | `P3` | `Backend-Core` | `eval-INC-1009` |
| INC-1010 | Certificado TLS de staging vence en 14 días | `infrastructure-tls` | `P3` | `Platform-SRE` | `eval-INC-1010` |

Reglas del corpus:

- `status` es `"OPEN"` y `resolved_at` es `None` en los ocho.
- `created_at` se toma tal cual del fixture (`2026-11-05T08:15:00` … `2026-11-05T17:25:00`,
  hora de Bogotá); el adaptador la normaliza al guardar.
- `raw_text` se toma del fixture; es el texto que se indexa junto con el título mediante
  `semantic_text(title, raw_text)` (spec 006/007).
- Los títulos respetan el límite de 200 caracteres y los textos el de 5 000 de la creación;
  no se pasa por `IncidentService`, así que la validación es del cargador (FR-006).
- `INC-1006` e `INC-1008` **no** se siembran. Siguen en el fixture porque la auditoría de
  triaje los usa; el cargador exige que estén presentes y los descarta explícitamente.
- Las claves `eval-<ID>` y la clave `payments-gateway:http-502-outage` de `INC-1001` son
  únicas y no las produce el clasificador de dominio. Esto evita que `find_open_duplicates`
  encuentre un duplicado exacto antes de la búsqueda semántica.

---

## 5. Escenarios de usuario y pruebas

### 5.1 Adaptación del formato BDD

Este corte no expone REST, CLI ni MCP. El borde observable es la **API pública del módulo**
(`resolve_eval_database_url`, `reset_eval_tables`, `load_eval_corpus`, `seed_eval_corpus`,
`prepare_eval_environment`) y el **comando** `python -m evals.seed_corpus`. Se conserva la
correspondencia estricta del Art. 3.4 y de la guía de aceptación BDD:

```
un escenario de este archivo  ⇄  una función test_bdd_* en tests/
```

- Las pruebas offline usan un repositorio en memoria y una tienda semántica falsa, sin
  PostgreSQL, sin red y sin clave. Nunca escriben en `data/`.
- Las pruebas de integración se marcan `@pytest.mark.eval`, requieren `db-eval` y
  `GEMINI_API_KEY`, y se saltan si faltan. No forman parte de la suite obligatoria sin
  infraestructura.
- El docstring de cada prueba reproduce el `Given / When / Then` del escenario.

### 5.2 Historia 1 — La evaluación nunca toca el runtime (Prioridad: P1)

Un operador quiere preparar la base de evaluación sin riesgo de truncar la base operativa.

- **E1 — Sin `EVAL_DATABASE_URL` el comando no abre ninguna conexión**
  > **Given** un entorno sin `EVAL_DATABASE_URL` y con `DATABASE_URL` apuntando al runtime
  > **When** se ejecuta el comando de siembra
  > **Then** termina con código `1`
  > **And** el diagnóstico nombra la variable que falta y no la URL
  > **And** no se abre ninguna conexión a base de datos

- **E2 — Un esquema que no es PostgreSQL se rechaza**
  > **Given** una `EVAL_DATABASE_URL` `sqlite:///evaluacion.db` o `postgres://…`
  > **When** se resuelve la URL de evaluación
  > **Then** falla con el código `eval_database_url_scheme`
  > **And** no se abre ninguna conexión

- **E3 — Una base sin sufijo `_eval` se rechaza**
  > **Given** una `EVAL_DATABASE_URL` que apunta a la base `incidentops`
  > **When** se resuelve la URL de evaluación
  > **Then** falla con el código `eval_database_name`
  > **And** el mensaje no contiene la URL ni la contraseña

- **E4 — Una URL de evaluación igual a la del runtime se rechaza**
  > **Given** `EVAL_DATABASE_URL` y `DATABASE_URL` con la misma URL
  > **When** se resuelve la URL de evaluación
  > **Then** falla con el código `eval_database_is_runtime`
  > **And** el reinicio de tablas tampoco se ejecuta

- **E5 — Una URL mal formada se rechaza sin revelar credenciales**
  > **Given** una `EVAL_DATABASE_URL` con esquema PostgreSQL y sintaxis inválida que incluye
  > una contraseña
  > **When** se resuelve la URL de evaluación
  > **Then** falla con el código `eval_database_url_malformed`
  > **And** ni el mensaje ni la salida contienen la URL ni la contraseña

- **E6 — El reinicio revalida la guarda antes de truncar**
  > **Given** una URL de evaluación que no cumple la guarda
  > **When** se pide reiniciar las tablas de evaluación
  > **Then** falla con la guarda y no se ejecuta ningún `TRUNCATE`

### 5.3 Historia 2 — Cada corrida parte del mismo estado (Prioridad: P1)

La evaluación debe medir siempre sobre el mismo corpus, aunque la corrida anterior fallara
a medias.

- **E7 — La primera corrida tolera que las tablas no existan**
  > **Given** una base de evaluación recién creada, sin tablas de incidentes ni de
  > incrustaciones
  > **When** se reinician las tablas de evaluación
  > **Then** la operación termina sin error
  > **And** no se crea ninguna tabla

- **E8 — El reinicio elimina incidentes e incrustaciones previos**
  > **Given** una base de evaluación con incidentes y vectores de una corrida anterior
  > **When** se reinician las tablas de evaluación
  > **Then** `incidents` e `incident_embeddings` quedan vacías
  > **And** la operación informa las dos tablas reiniciadas

- **E9 — El reinicio conserva las políticas SLA**
  > **Given** una base de evaluación inicializada con las cuatro políticas SLA
  > **When** se reinician las tablas de evaluación
  > **Then** las cuatro políticas siguen presentes
  > **And** ninguna tabla fuera de la lista blanca cambia

- **E10 — La demo del runtime no contamina el corpus**
  > **Given** una base de evaluación vacía, donde la inicialización siembra
  > `INC-2001…INC-2008`
  > **When** se prepara el entorno de evaluación
  > **Then** la base contiene exactamente los ocho incidentes canónicos
  > **And** ningún `INC-2001…INC-2008` sobrevive

- **E11 — Dos corridas seguidas producen el mismo corpus**
  > **Given** una base de evaluación preparada
  > **When** se prepara de nuevo el entorno de evaluación
  > **Then** vuelve a haber exactamente ocho incidentes y ocho incrustaciones
  > **And** los identificadores coinciden con los de la corrida anterior

### 5.4 Historia 3 — El corpus canónico es exacto y verificable (Prioridad: P1)

- **E12 — Se siembran exactamente los ocho canónicos, en orden**
  > **Given** el fixture graduado de diez reportes
  > **When** se carga el corpus de evaluación
  > **Then** devuelve `INC-1001`, `INC-1002`, `INC-1003`, `INC-1004`, `INC-1005`,
  > `INC-1007`, `INC-1009` e `INC-1010`, en ese orden
  > **And** todos tienen estado `OPEN` y sin fecha de resolución

- **E13 — Las consultas reservadas no se siembran**
  > **Given** el fixture con `INC-1006` e `INC-1008`
  > **When** se carga y se siembra el corpus
  > **Then** ninguno de los dos aparece en el corpus
  > **And** el cargador no falla por su presencia

- **E14 — Los metadatos canónicos son los fijados por la especificación**
  > **Given** el corpus cargado
  > **When** se compara cada incidente con la tabla canónica
  > **Then** el título, el componente, la severidad, el equipo y la clave coinciden
  > **And** las ocho claves son únicas: `INC-1001` lleva `payments-gateway:http-502-outage`
  > y las otras siete tienen la forma `eval-<ID>`
  > **And** ningún componente, severidad o equipo sale del vocabulario del dominio

- **E15 — Cada incidente se indexa exactamente una vez**
  > **Given** un almacén semántico que cuenta sus llamadas
  > **When** se siembra el corpus
  > **Then** se indexan los ocho identificadores, una vez cada uno
  > **And** el texto indexado incluye el título canónico y el relato del fixture

- **E16 — Un fixture alterado se detecta y no se siembra nada**
  > **Given** un fixture al que le falta un identificador, lo repite o no trae
  > `raw_text`/`created_at`
  > **When** se carga el corpus
  > **Then** falla con el código `eval_fixture_invalid`
  > **And** el mensaje nombra el identificador o el campo problemático, nunca la ruta
  > completa ni una credencial

- **E17 — Sembrar dos veces sin reiniciar no duplica**
  > **Given** un repositorio con los ocho canónicos ya guardados
  > **When** se vuelve a sembrar el corpus
  > **Then** siguen existiendo exactamente ocho incidentes
  > **And** la segunda siembra no falla por identificador duplicado

- **E18 — Un fallo de indexación aborta la siembra**
  > **Given** un almacén semántico que falla al indexar el quinto incidente
  > **When** se siembra el corpus
  > **Then** la siembra termina con error
  > **And** el comando no imprime la lista de identificadores como si hubiera terminado
  > **And** una corrida posterior puede reiniciar y volver a sembrar

### 5.5 Historia 4 — Operación y secretos (Prioridad: P2)

- **E19 — Sin `GEMINI_API_KEY` el comando falla antes de conectar**
  > **Given** un entorno con `EVAL_DATABASE_URL` válida pero sin `GEMINI_API_KEY`
  > **When** se ejecuta el comando de siembra
  > **Then** termina con código `1`
  > **And** el diagnóstico nombra la variable que falta y no la clave
  > **And** no se abre ninguna conexión a base de datos

- **E20 — La corrida completa imprime solo los ocho identificadores**
  > **Given** `db-eval` disponible y una `GEMINI_API_KEY` válida
  > **When** se ejecuta el comando de siembra
  > **Then** termina con código `0`
  > **And** la salida lista los ocho identificadores canónicos, en orden
  > **And** no imprime la URL, la contraseña, la clave ni el texto de los incidentes

- **E21 — Ningún mensaje de error filtra secretos**
  > **Given** cada una de las fallas de configuración de esta especificación
  > **When** se produce el error
  > **Then** el mensaje contiene el código estable y el nombre del campo o variable
  > **And** no contiene la `EVAL_DATABASE_URL`, la `DATABASE_URL`, la contraseña ni la
  > `GEMINI_API_KEY`

- **E22 — La siembra inyectada no lee el entorno ni toca la base real**
  > **Given** un repositorio y una tienda semántica en memoria
  > **And** variables `EVAL_DATABASE_URL` y `DATABASE_URL` que apuntan a bases reales
  > **When** se siembra el corpus con los dobles
  > **Then** los ocho incidentes quedan solo en el doble
  > **And** no se abre ninguna conexión a PostgreSQL

### 5.6 Trazabilidad de escenarios

| Escenario | Prueba (`tests/test_spec_008_eval_seed_corpus.py`) | Requisitos | Infraestructura |
|---|---|---|---|
| E1 | `test_bdd_e1_sin_variable_no_conecta` | FR-002, FR-009 | Offline |
| E2 | `test_bdd_e2_esquema_no_postgres` | FR-003 | Offline |
| E3 | `test_bdd_e3_base_sin_sufijo` | FR-003 | Offline |
| E4 | `test_bdd_e4_url_igual_runtime` | FR-003 | Offline |
| E5 | `test_bdd_e5_url_mal_formada_sin_secretos` | FR-003, RNF-002 | Offline |
| E6 | `test_bdd_e6_reset_revalida_guarda` | FR-004, RNF-006 | Offline |
| E7 | `test_bdd_e7_primera_corrida_tablas_ausentes` | FR-004 | `eval` |
| E8 | `test_bdd_e8_reset_limpia_incidentes_e_incrustaciones` | FR-004 | `eval` |
| E9 | `test_bdd_e9_reset_conserva_politicas` | FR-004, RNF-006 | `eval` |
| E10 | `test_bdd_e10_demo_no_contamina` | FR-008 | `eval` |
| E11 | `test_bdd_e11_dos_corridas_identicas` | FR-008, FR-011, RNF-005 | `eval` |
| E12 | `test_bdd_e12_ocho_canonicos_en_orden` | FR-005, FR-006 | Offline |
| E13 | `test_bdd_e13_reservados_no_sembrados` | FR-005, FR-006 | Offline |
| E14 | `test_bdd_e14_metadatos_canonicos` | FR-005 | Offline |
| E15 | `test_bdd_e15_indexacion_unica` | FR-007 | Offline |
| E16 | `test_bdd_e16_fixture_alterado` | FR-006 | Offline |
| E17 | `test_bdd_e17_siembra_idempotente` | FR-007, FR-011 | Offline |
| E18 | `test_bdd_e18_fallo_indexacion_aborta` | FR-007, FR-008 | Offline |
| E19 | `test_bdd_e19_sin_clave_no_conecta` | FR-008 | Offline |
| E20 | `test_bdd_e20_comando_imprime_ocho` | FR-009, RNF-002 | `eval` |
| E21 | `test_bdd_e21_sin_secretos` | FR-003, RNF-002 | Offline |
| E22 | `test_bdd_e22_siembra_inyectada_sin_entorno` | FR-007, RNF-003 | Offline |

Pruebas de requisito sin escenario:

| Prueba | Requisito |
|---|---|
| `test_fr001_paquete_fuera_de_src` | FR-001, FR-010 |
| `test_fr003_identidad_host_puerto_base` | FR-003 |
| `test_fr010_sin_cambios_en_src` (revisión de `git diff`, manual) | FR-010, RNF-007 |
| Revisión de RNF-001: `pyproject.toml` no gana dependencias | RNF-001 |
| Revisión de RNF-004: tiempos de espera en la conexión de reinicio | RNF-004 |

### 5.7 Casos borde

- **`incidents` existe pero `incident_embeddings` no**: el reinicio trunca solo la primera y
  devuelve una tupla de un elemento.
- **`incident_embeddings` existe y está vacía**: el `TRUNCATE` es válido y no falla.
- **Base recién creada sin esquema**: `reset_eval_tables` no crea tablas; la inicialización
  la hace el repositorio en `prepare_eval_environment`.
- **Demo sembrada por la inicialización**: se borra en el reinicio posterior (E10); no
  aparece en `incident_embeddings` porque nunca se indexa.
- **Clave de Gemini inválida**: la primera indexación falla, `prepare_eval_environment`
  aborta y la corrida siguiente reinicia. No se deja una corrida «a medias» como exitosa.
- **Dimensiones de embedding distintas de 768**: el adaptador existente lo rechaza; la
  siembra aborta con el mismo tratamiento que E18.
- **Fixture con un `created_at` en formato `Z`**: el cargador lo acepta con el mismo parser
  del servicio (`parse_instant`), que entiende `Z` en CPython 3.10.
- **Sufijo `_EVAL` en mayúsculas**: se rechaza; el nombre de base es sensible a mayúsculas
  en PostgreSQL y el contrato exige `_eval` en minúsculas.
- **Dos corridas concurrentes**: no están soportadas; el comando es de un solo operador. El
  `lock_timeout` evita que una corrida quede colgada esperando a la otra, pero no serializa
  la siembra.
- **`db-eval` reiniciado a mitad de una corrida**: la conexión perezosa se descarta y la
  siguiente operación reconecta; si no puede, el comando falla sin filtrar la URL.

---

## 6. Requisitos

### 6.1 Contrato del módulo

```python
# evals/seed_corpus.py
EVAL_DATABASE_URL_ENV = "EVAL_DATABASE_URL"
EVAL_DB_SUFFIX = "_eval"

CANONICAL_IDS: tuple[str, ...] = (
    "INC-1001", "INC-1002", "INC-1003", "INC-1004",
    "INC-1005", "INC-1007", "INC-1009", "INC-1010",
)
EXCLUDED_IDS: tuple[str, ...] = ("INC-1006", "INC-1008")
DEFAULT_SAMPLE_PATH: Path  # <repo>/data/sample_incidents.json, resuelto desde el módulo

class EvalSeedError(RuntimeError, ValueError):  # ValueError: enmienda de spec 011 FR-004
    """Fallo de configuración o infraestructura del corpus. Nunca cita el DSN ni la clave."""

@dataclass(frozen=True)
class CorpusIncident:
    incident: Incident      # dominio, sin raw_text
    raw_text: str           # solo para indexar

def resolve_eval_database_url(environ: Mapping[str, str] | None = None) -> str: ...
def assert_safe_eval_dsn(eval_dsn: str, *, database_url: str | None = None) -> None: ...
def reset_eval_tables(eval_dsn: str) -> tuple[str, ...]: ...
def load_eval_corpus(sample_path: Path = DEFAULT_SAMPLE_PATH) -> tuple[CorpusIncident, ...]: ...
load_seed_corpus = load_eval_corpus  # alias, enmienda de spec 011 FR-003 (2026-12-08)
def seed_eval_corpus(
    repository: IncidentRepositoryPort,
    semantic_store: IncidentSemanticSearchPort | None = None,
    sample_path: Path = DEFAULT_SAMPLE_PATH,
) -> list[str]: ...
def prepare_eval_environment(
    *,
    sample_path: Path = DEFAULT_SAMPLE_PATH,
    api_key: str | None = None,
) -> list[str]: ...
def main() -> int: ...

if __name__ == "__main__":
    raise SystemExit(main())
```

### 6.2 Requisitos funcionales

- **FR-001**: DEBE existir el paquete `evals/` con `__init__.py` (docstring, sin efectos
  secundarios) y `seed_corpus.py`. Vive **fuera** de `src/`, no se instala (`package =
  false`) y se ejecuta desde la raíz del repositorio con
  `uv run --env-file .env python -X utf8 -m evals.seed_corpus`. Solo importa superficies
  públicas de `src/`: `Incident`, los puertos de la aplicación, `create_repository` y
  `PgVectorIncidentSemanticStore`/`DEFAULT_EMBEDDING_MODEL`.

- **FR-002**: `resolve_eval_database_url(environ=None)` DEBE leer **solo**
  `EVAL_DATABASE_URL` (recortando espacios) y llamar a `assert_safe_eval_dsn`. Si la
  variable falta o está vacía DEBE fallar con `eval_database_url_missing`. **Nunca** cae a
  `DATABASE_URL` ni a un valor por defecto. Devuelve la URL recortada y no la imprime.

- **FR-003**: `assert_safe_eval_dsn(eval_dsn, *, database_url=None)` DEBE aplicar, en este
  orden:
  1. La cadena no está vacía.
  2. Prefijo literal `postgresql://` (se rechazan `postgres://`, `sqlite:///…` y los DSN
     por palabras clave).
  3. La URL se parsea con `psycopg.conninfo.conninfo_to_dict` sin abrir red y trae
     `dbname`.
  4. `dbname` termina en `_eval` (sensible a mayúsculas).
  5. No coincide con `DATABASE_URL`: igualdad de cadena recortada o, si `DATABASE_URL`
     empieza por `postgresql://` y parsea, igualdad de `(host, port, dbname)`.

  `database_url=None` DEBE tomar `os.environ.get("DATABASE_URL")`; el parámetro existe para
  las pruebas. Cada fallo usa un código estable (`eval_database_url_missing`,
  `eval_database_url_scheme`, `eval_database_url_malformed`, `eval_database_name`,
  `eval_database_is_runtime`) y un mensaje que nombra la regla o la variable, **nunca** la
  URL, la contraseña ni la identidad del host.

- **FR-004**: `reset_eval_tables(eval_dsn)` DEBE:
  1. Revalidar con `assert_safe_eval_dsn` (defensa en profundidad; no confía en el
     llamador).
  2. Abrir una conexión propia y efímera con `connect_timeout=2`, `statement_timeout=5000`
     y `lock_timeout=5000`, en modo transaccional.
  3. Para `incidents` e `incident_embeddings`, comprobar `to_regclass` y ejecutar una
     sentencia constante `TRUNCATE TABLE <tabla>` solo si la tabla existe. No usa `CASCADE`,
     no crea tablas y no toca `sla_policies` ni ninguna otra tabla.
  4. Confirmar una sola vez; ante cualquier fallo, revertir y fallar con `eval_reset_failed`
     sin encadenar el mensaje del driver.
  5. Devolver la tupla de tablas realmente truncadas, en el orden de comprobación.

- **FR-005**: El corpus canónico DEBE ser exactamente el de la §4: ocho identificadores en
  el orden fijado, títulos y metadatos de la tabla, `status="OPEN"`, `resolved_at=None`,
  `created_at` y `raw_text` del fixture. `duplicate_group_key` DEBE ser
  `payments-gateway:http-502-outage` para `INC-1001` y `eval-<ID>` para los otros siete,
  único por incidente. `INC-1006` e `INC-1008` DEBEN quedar excluidos de forma explícita.

- **FR-006**: `load_eval_corpus(sample_path)` DEBE leer el JSON, exigir una lista de
  objetos con `id`, `raw_text` y `created_at`, identificadores únicos y el conjunto exacto
  `CANONICAL_IDS ∪ EXCLUDED_IDS` (10). Cualquier desviación (falta, sobra, se repite, campo
  vacío) DEBE fallar con `eval_fixture_invalid` antes de devolver elementos, nombrando el
  identificador o el campo. `created_at` se parsea con `parse_instant` del servicio
  (acepta `Z`). La ruta por defecto se resuelve desde la ubicación del módulo, no desde el
  directorio de trabajo.

- **FR-007**: `seed_eval_corpus(repository, semantic_store=None, sample_path=…)` DEBE
  cargar el corpus y, en orden canónico, llamar a `repository.save_incident(incident)`
  (upsert, no `add_incident`) y, si `semantic_store` no es `None`, a
  `semantic_store.index_incident(incident_id, title, raw_text, component, status)`.
  Devuelve la lista de los ocho identificadores. NO lee el entorno, NO reinicia tablas y NO
  usa el reloj. Un fallo del repositorio o de la tienda DEBE propagarse (la siembra no
  oculta errores semánticos) y el comando los traduce sin mensaje del driver.

- **FR-008**: `prepare_eval_environment(*, sample_path=…, api_key=None)` DEBE ejecutar, en
  este orden:
  1. `resolve_eval_database_url()`.
  2. Resolver la clave: `api_key` si se inyecta; si no, `GEMINI_API_KEY` recortada. Vacía →
     `eval_gemini_key_missing`, **antes** de abrir conexiones.
  3. `repository = create_repository(eval_dsn)`.
  4. `repository.check_health()`; si es `False`, `eval_store_unavailable`. Esta sonda fuerza
     la inicialización perezosa (DDL, políticas y siembra de la demo si `incidents` estaba
     vacía).
  5. `reset_eval_tables(eval_dsn)` **después** de la inicialización, para borrar la demo y
     cualquier corrida anterior.
  6. `PgVectorIncidentSemanticStore(eval_dsn, api_key=clave, model=modelo)`, con
     `modelo = GEMINI_EMBEDDING_MODEL` no vacío o `DEFAULT_EMBEDDING_MODEL`. La clave se
     pasa explícitamente; el constructor sin clave dejaría el proveedor vacío.
  7. `seed_eval_corpus(repository, store, sample_path)`.
  8. En un `finally`, cerrar la tienda (`close`) y el repositorio si expone `close` (el
     puerto no lo declara).

  Devuelve los ocho identificadores. No compone `IncidentService`, detectores ni agentes.

- **FR-009**: `main()` DEBE validar la URL y la clave (delegando en FR-002 y FR-008), llamar
  a `prepare_eval_environment()` e imprimir:
  - una línea de resumen con el número de incidentes;
  - una línea `- <ID>` por cada identificador, en orden canónico.

  Éxito → `0`. `EvalSeedError` → `error [<código>] <campo>: <mensaje>` (RNF-009) por
  `stderr` y `1`. Cualquier
  excepción inesperada → `error [eval_seed_failed]: fallo inesperado (<tipo>)` por `stderr`
  y `1`, sin traza, sin mensaje del driver y sin causa encadenada. Nunca imprime la URL, la
  contraseña, la clave, los títulos ni los `raw_text`.

- **FR-010**: NO DEBE modificarse ningún archivo de `src/`. El paquete `evals/` no añade
  capas, puertos, rutas, subcomandos ni herramientas MCP, y no altera los contratos
  existentes. La única configuración compartida que toca es el marcador `eval` de
  `pyproject.toml` (RNF-003).

- **FR-011**: La preparación DEBE ser idempotente: dos `prepare_eval_environment()` seguidos
  dejan exactamente ocho incidentes y ocho incrustaciones, con los mismos identificadores.
  `seed_eval_corpus` sin reinicio previo tampoco duplica (upsert).

- **FR-012**: El módulo NO fija host, puerto ni nombre de base. La referencia operativa es
  `docker compose --profile eval up -d --wait db-eval` (contenedor `incidentops-db-eval`,
  `127.0.0.1:5434`, base `incidentops_eval`) y `EVAL_DATABASE_URL` en `.env.example`. Un
  cambio de topología solo exige cambiar el entorno.

- **FR-013**: Las conexiones DEBEN cerrarse: la del reinicio al terminar su transacción, la
  de la tienda semántica con `close()` y la del repositorio si existe. Ninguna conexión
  queda abierta al volver de `prepare_eval_environment`.

- **FR-014**: `prepare_eval_environment` DEBE dejar `db-eval` en un estado conocido y
  consumible por las evaluaciones posteriores: ocho incidentes, ocho incrustaciones, las
  cuatro políticas SLA y ninguna fila de la demo. Devuelve los identificadores para que el
  siguiente paso no tenga que consultarlos.

### 6.3 Requisitos no funcionales

- **RNF-001 (sin dependencias nuevas)**: `evals/` usa solo la biblioteca estándar,
  `psycopg[binary]`, `pgvector` y las superficies públicas de `src/`, todas ya declaradas.
  No añade paquetes a `pyproject.toml` ni importa `mlflow` en este corte.

- **RNF-002 (secretos y datos personales)**: ningún mensaje, log o salida DEBE contener
  `EVAL_DATABASE_URL`, `DATABASE_URL`, la contraseña, `GEMINI_API_KEY`, títulos, `raw_text`
  ni vectores. El comando imprime solo el resumen y los identificadores. Los errores de
  driver se descartan (`from None`) y solo se conserva el código estable.

- **RNF-003 (pruebas offline)**: la suite por defecto (`pytest`) NO DEBE abrir red,
  PostgreSQL ni llamar a Gemini. Las pruebas de integración se marcan `eval`, requieren
  `EVAL_DATABASE_URL` y `GEMINI_API_KEY`, y se saltan si faltan. `pyproject.toml` DEBE
  declarar el marcador `eval` con una descripción que lo diga. Las pruebas offline usan un
  repositorio en memoria y una tienda semántica falsa; nunca escriben en `data/`.

- **RNF-004 (tiempos de espera)**: las conexiones de la guarda y del reinicio usan
  `connect_timeout=2`; el reinicio usa `statement_timeout=5000` y `lock_timeout=5000`. La
  indexación conserva el límite de 5 s por llamada del adaptador pgvector. Una base caída o
  bloqueada falla en segundos, no cuelga el comando.

- **RNF-005 (determinismo)**: el corpus, los metadatos y el orden son constantes; no se lee
  el reloj, no se generan identificadores y no se depende del estado previo. La misma
  entrada produce el mismo corpus.

- **RNF-006 (aislamiento)**: solo se truncan tablas de `db-eval`. La guarda de FR-003 se
  aplica dos veces (resolución y reinicio) y la lista blanca de tablas es constante. `db`,
  `db-test` y `mlflow` son inalcanzables por construcción.

- **RNF-007 (sin regresión)**: `src/` no cambia; la suite existente, la auditoría de triaje
  y `_run_demo()` conservan su salida. `uv run ruff check src/` y `pytest` siguen verdes.

- **RNF-008 (egreso de datos ya registrado)**: indexar envía `semantic_text(title,
  raw_text)` de los ocho incidentes a la API de embeddings de Google. Es el mismo egreso que
  ya cubren las desviaciones D-G2/D-G4 de spec 006/007; este corte no lo amplía a nuevos
  campos ni a nuevos destinatarios.

- **RNF-009 (idioma y estilo)**: docstrings, mensajes, salida y documentación en español,
  con el formato de errores `error [<código>] <campo>: <mensaje>` cuando aplique.

### 6.4 Contrato observable del comando

Códigos estables (`EvalSeedError.code`):

| Código | Cuándo |
|---|---|
| `eval_database_url_missing` | `EVAL_DATABASE_URL` ausente o vacía |
| `eval_database_url_scheme` | La URL no empieza por `postgresql://` |
| `eval_database_url_malformed` | `conninfo_to_dict` no la entiende o falta `dbname` |
| `eval_database_name` | La base no termina en `_eval` |
| `eval_database_is_runtime` | Coincide con `DATABASE_URL` |
| `eval_gemini_key_missing` | `GEMINI_API_KEY` ausente o vacía |
| `eval_store_unavailable` | `db-eval` no responde a la sonda |
| `eval_reset_failed` | El `TRUNCATE` falla o la conexión no responde |
| `eval_fixture_invalid` | El fixture no tiene los 10 ids esperados o un campo obligatorio |
| `eval_seed_failed` | Fallo inesperado del comando (solo el tipo, sin causa) |

Salida de éxito (`stdout`):

```text
db-eval listo: 8 incidentes sembrados e indexados.
- INC-1001
- INC-1002
- INC-1003
- INC-1004
- INC-1005
- INC-1007
- INC-1009
- INC-1010
```

Salida de error (`stderr`, código `1`):

```text
error [eval_database_url_missing] EVAL_DATABASE_URL: falta la variable (db-eval, base *_eval).
```

El comando no es un canal de entrada del producto: no tiene códigos `0/1/2/4` del CLI ni
proyección de contrato HTTP.

### 6.5 Decisiones de alcance

- **Solo `db-eval`.** La guarda no es una convención: es la condición para que un truncado
  sea seguro. El sufijo `_eval` y la desigualdad con `DATABASE_URL` se comprueban dos veces.
- **Claves de corpus (`eval-<ID>` y `payments-gateway:http-502-outage`).** Se prefiere un corpus que fuerce la vía semántica a uno
  que se parezca al clasificador pero cortocircuite el eval. La tabla de §4 documenta las
  claves de dominio para quien quiera cambiarlas en una revisión posterior.
- **Ocho canónicos, dos consultas.** Se conserva el fixture graduado completo (la auditoría
  de triaje lo usa) y se selecciona en el cargador; no se crea un segundo JSON.
- **Reinicio en el módulo.** El `TRUNCATE` es mantenimiento de evaluación, no persistencia
  de negocio. Vive en `evals/`, es constante, no acepta nombres de tabla del usuario y
  revalida la guarda.
- **La demo se borra, no se evita.** `create_repository` siembra la demo al inicializar; en
  lugar de duplicar la fábrica o construir el adaptador a mano, se inicializa y se reinicia.
  Así se sigue usando la misma composición que el resto del sistema.
- **Sin MLflow en este corte.** La preparación del corpus es un paso previo y determinista;
  el seguimiento de experimentos se especificará con las métricas.

---

## 7. Gobernanza

| Id | Desviación | Alcance | Norma afectada |
|---|---|---|---|
| D-G9 | `evals/seed_corpus.py` compone `PostgresIncidentRepository` + `PgVectorIncidentSemanticStore` fuera de `src/main.py` | Este corte | Art. 2.8, III.5 |
| D-G10 | `mlflow` en `pyproject.toml` y el servicio `mlflow` de `docker-compose.yml` sin ADR de stack; este corte no lo importa, pero la suite de evaluación lo usará | Suite de evaluación (corte posterior) | Art. 3.2, T5 |

- **D-G9** es análoga a D-G5 de spec 007: la raíz de composición del producto sigue siendo
  `src/main.py`; `evals/` es una herramienta de desarrollo que necesita su propia
  composición para inyectar el repositorio y la tienda en `db-eval`. Debe quedar registrada
  en el ADR de stack o mover la composición a una fábrica aprobada.
- **D-G2**, **D-G3** y **D-G4** (spec 006/007) siguen abiertas y cubren el egreso de texto a
  Google, la imagen `pgvector/pgvector:pg16` de `db-eval` y el uso de modelos de chat. Este
  corte solo reutiliza la infraestructura y el egreso de embeddings ya registrados.
- **D-G10** es heredada: la dependencia y el servicio ya existían al escribir esta
  especificación. Se declara para que el ADR de stack la cubra antes de usar MLflow en la
  suite de evaluación.
- Mientras no exista el ADR de stack, el criterio F4 (f) no se cumple para esta
  especificación y `AGENTS.md` debe registrar la desviación al implementar.

---

## 8. Dependencias técnicas

- `psycopg[binary]` (ya declarada): conexión del reinicio y `conninfo_to_dict` para validar
  la URL sin red.
- `pgvector` (ya declarada): la usa el adaptador semántico existente; este corte no la
  importa directamente.
- `uv` 0.13.8 con `--env-file .env` (ya usado por el proyecto).
- Docker Compose v2 con el perfil `eval` (`db-eval` en `127.0.0.1:5434`, base
  `incidentops_eval`, imagen `pgvector/pgvector:pg16`).
- `GEMINI_API_KEY`, `GEMINI_EMBEDDING_MODEL` y `EVAL_DATABASE_URL` en `.env` (no
  versionado); `.env.example` es la referencia.
- `data/sample_incidents.json` con los diez identificadores `INC-1001…INC-1010`.

---

## 9. Criterios de éxito

- **SC-001**: E1–E6, E12–E19, E21 y E22 pasan **sin red, sin PostgreSQL y sin clave**.
- **SC-002**: `uv run python -X utf8 -m pytest -q` sigue verde y la suite nueva no abre
  conexiones ni llama a Gemini en la corrida por defecto.
- **SC-003**: con `db-eval` y una clave válida, `python -m evals.seed_corpus` deja exactamente
  ocho incidentes y ocho incrustaciones; una segunda corrida deja el mismo estado (E10,
  E11, E20).
- **SC-004**: ninguna fila de `db` cambia. Si `DATABASE_URL` es PostgreSQL y responde, se
  comprueba un canario (`INC-2001` sigue existiendo) antes y después; si no, las pruebas de
  la guarda son la garantía estructural.
- **SC-005**: `git diff -- src/` está vacío y `data/sample_incidents.json` no cambia.
- **SC-006**: ni la salida del comando ni los mensajes de error contienen la URL, la
  contraseña, la clave, títulos ni `raw_text` (E5, E20, E21).
- **SC-007**: `uv run ruff check src/ evals/`, `pytest`, `-m src.sla_calculator` y la
  auditoría de triaje pasan y conservan su salida.

---

## 10. Supuestos

- `db-eval` se levanta con `docker compose --profile eval up -d --wait db-eval`; el runtime
  normal (`docker compose up -d`) no lo levanta.
- `.env` existe con `EVAL_DATABASE_URL=postgresql://…@localhost:5434/incidentops_eval`,
  `GEMINI_API_KEY` y `SSL_CERT_FILE`; `uv run --env-file .env` los carga.
- `gemini-embedding-001` está disponible para la clave y devuelve 768 dimensiones.
- El fixture graduado se mantiene con los diez identificadores; cambiarlo exige revisar
  esta especificación y la auditoría de triaje.
- La preparación la ejecuta un solo operador; no hay control de concurrencia entre dos
  corridas.
- Las consultas `INC-1006`/`INC-1008` y las métricas se especifican en un corte posterior y
  consumirán el estado que deja `prepare_eval_environment()`.

---

## 11. Preguntas abiertas

- ¿Debe `seed_eval_corpus` aceptar un corpus distinto del fixture (por ejemplo, para
  escenarios negativos), o se mantiene un único corpus canónico?
- ¿Conviene que `prepare_eval_environment` registre en MLflow el identificador de la corrida
  y el recuento sembrado, o eso pertenece al siguiente corte?
- ¿Las claves de corpus deben quedarse para siempre o cambiar a claves de dominio cuando
  el eval distinga explícitamente el camino por clave del semántico?
- ¿Hace falta un `--dry-run`/`--no-reset` para inspeccionar la configuración sin truncar?
- ¿El comando debe aceptar una ruta de fixture por argumento o mantener la constante del
  módulo?
- ¿La guarda debe exigir además que el host/puerto no coincidan con `DATABASE_URL` aunque la
  base sea distinta? Hoy solo se exige identidad de `(host, port, dbname)`.

---

## 12. Entidades clave

- **Corpus canónico**: los ocho incidentes de referencia con metadatos fijados, estado
  `OPEN`, sin resolución y claves de corpus (`payments-gateway:http-502-outage` para
  `INC-1001`, `eval-<ID>` para el resto).
- **Consulta reservada**: `INC-1006` e `INC-1008`; permanecen en el fixture, no se siembran
  y se usarán para medir la recuperación de duplicados.
- **Entorno de evaluación**: la base `db-eval` (contenedor `incidentops-db-eval`,
  `127.0.0.1:5434`, base `incidentops_eval`), aislada de `db` y de `db-test`.
- **Guarda de evaluación**: la validación de `EVAL_DATABASE_URL` que garantiza esquema
  PostgreSQL, sufijo `_eval` e identidad distinta de `DATABASE_URL`.
- **Reinicio reproducible**: el truncado atómico de `incidents` e `incident_embeddings` que
  deja la base en un estado conocido sin tocar políticas ni otras tablas.
- **Siembra indexada**: el par de operaciones guardar e indexar que deja los ocho incidentes
  consultables por similitud.
- **Fallo de evaluación**: `EvalSeedError` con un código estable y un mensaje sin secretos,
  que el comando traduce a `stderr` y código de salida `1`.
