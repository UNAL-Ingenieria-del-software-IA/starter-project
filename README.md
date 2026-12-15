# IncidentOps — Proyecto Semilla (Semana 1)

**IncidentOps** es un sistema backend en Python gestionado con [`uv`](https://docs.astral.sh/uv/) que administra reportes de incidentes de software, evalúa acuerdos de nivel de servicio (**SLA**) sobre SQLite y ejecuta reglas de **triaje y enrutamiento de tickets**.

Este repositorio sirve como banco de pruebas práctico para la **Semana 1** de *Ingeniería de Software Asistida por Inteligencia Artificial (ISIA)* bajo un enfoque **100% *AI for Software Engineering***.

---

## Requisitos e Instalación con `uv`

- **Python 3.10+** y **[`uv`](https://docs.astral.sh/uv/)**.
- Dependencias declaradas en [`pyproject.toml`](pyproject.toml):
  - `tiktoken`: Para medir con precisión matemática el consumo de tokens BPE (`o200k_base` / `cl100k_base`) en las distintas estrategias de recolección de contexto.

Además, `fastapi`, `uvicorn`, `pydantic` y `typer` (canales REST y CLI), `psycopg[binary]` (PostgreSQL), `mcp[cli]` (canal MCP), `pgvector`, `langchain-google-genai` y `langgraph` (búsqueda semántica y agentes) y, en desarrollo, `pytest`, `ruff` y `mlflow` (evaluación de agentes).

Para inicializar el entorno virtual (desde la raíz del repositorio):

```bash
uv sync            # detrás de un proxy TLS local: uv sync --system-certs
```

---

## Comandos Principales para la Práctica

Ejecuta todos los comandos desde la raíz del repositorio usando `uv run`:

### 1. Fase 1 — Auditoría de Tokens con `tiktoken`: Fuerza Bruta vs. `grep` vs. LSP
Compara cuántos tokens reales consume leer todos los archivos del repositorio (`glob` + `read`), leer los archivos `.py` coincidentes (`grep` + `read`) o extraer únicamente la definición, firmas de tipos y referencias de un símbolo como lo hace un servidor **LSP**:

```bash
uv run python -m src.context_audit --symbol evaluate_sla_status
uv run python -m src.context_audit --symbol get_active_incidents_summary
uv run python -m src.context_audit --symbol classify_incident_report
```

Para comparar el impacto en tokens de distintos formatos de serialización de datos (JSON indentado, JSON compacto, YAML, CSV):

```bash
uv run python -m src.context_audit --compare-formats
```

### 2. Fase 2 — Benchmark del resumen de incidentes activos
La deuda original (escaneo completo y consultas N+1) ya se corrigió (ADR-001, ADR-005, ADR-006). El arnés siembra incidentes sintéticos en SQLite en memoria y mide el resumen con y sin filtro de componente (promedio y p95; objetivo SC-001: < 1 000 ms con ≥ 10 000 activos):

```bash
uv run python -X utf8 -m src.incident_repository --records 20000 --iterations 20
```

### Consulta del resumen de incidentes activos (H002)
El mismo resumen por HTTP y por CLI. Sin `DATABASE_URL`, el almacén es `sqlite:///:memory:` con incidentes de demostración (`INC-2001`…`INC-2008`):

```bash
uv run uvicorn src.main:app --host 127.0.0.1 --port 8080
curl -s "http://127.0.0.1:8080/api/v1/incidents/summary?reference_time=2026-11-24T09:00:00"
curl -s "http://127.0.0.1:8080/api/v1/incidents/summary?component=payment-gateway"

uv run python -X utf8 -m src.adapters.inbound.cli summary --reference-time 2026-11-24T09:00:00
uv run python -X utf8 -m src.adapters.inbound.cli summary --component payment-gateway --format json
```

Con `DATABASE_URL="sqlite:///./incidentes.db"` se usa un archivo (sin datos de demostración). `--format json` imprime exactamente el cuerpo de la respuesta HTTP.

### Creación de incidentes y auditoría de SLA (H003)
Crear un incidente lo clasifica con el triaje canónico, lo guarda y avisa si duplica uno abierto con la misma clave de grupo (`is_duplicate`, `duplicate_of`). La auditoría devuelve la evaluación de SLA en cualquier instante, incluso antes de una resolución ya registrada. Con el almacén de demostración, una caída de pagos duplica `INC-2001`:

```bash
uv run uvicorn src.main:app --host 127.0.0.1 --port 8080
curl -s -X POST http://127.0.0.1:8080/api/v1/incidents -H "Content-Type: application/json" \
  -d '{"title":"Caída de la pasarela de pagos","raw_text":"La pasarela de pagos está caída, ningún cliente puede pagar"}'
curl -s "http://127.0.0.1:8080/api/v1/incidents/INC-2001/sla?reference_time=2026-11-24T08:15:00"
```

Por CLI, cada invocación es un proceso nuevo: con el almacén en memoria por defecto, un `sla` no ve lo que creó un `create` anterior. Para encadenarlos, usa un archivo:

```bash
export DATABASE_URL="sqlite:///./incidentes.db"   # PowerShell: $env:DATABASE_URL = "sqlite:///./incidentes.db"
uv run python -X utf8 -m src.adapters.inbound.cli create --title "Caída de la pasarela de pagos" --raw-text "La pasarela de pagos está caída" --incident-id INC-DEMO-01 --created-at 2026-11-06T17:00:00 --format json
uv run python -X utf8 -m src.adapters.inbound.cli sla INC-DEMO-01 --reference-time 2026-11-09T09:00:00 --format json
```

El segundo comando devuelve 120 minutos hábiles transcurridos de 480 (el fin de semana no cuenta). Códigos de salida del CLI: `0` correcto, `1` entrada inválida, incidente inexistente o identificador repetido, `2` error de uso y `4` error interno. Detalle: [`specs/003-incident-lifecycle-sla/quickstart.md`](specs/003-incident-lifecycle-sla/quickstart.md).

### Runtime en contenedores y sonda de salud (H004)
`DATABASE_URL` elige el motor: sin definir (o `sqlite:///…`) se usa SQLite en proceso, como hasta ahora; con `postgresql://…` se usa PostgreSQL (ADR-004). La sonda `GET /health` y el subcomando `health` consultan de verdad el almacén configurado: `{"status": "ok", "database": "connected"}` (HTTP `200`, código `0`) o `{"status": "error", "database": "unavailable"}` (HTTP `503`, código `4`).

```bash
uv run python -X utf8 -m src.adapters.inbound.cli health --format json
docker compose up -d --build --wait        # db (pgvector/pgvector:pg16) + api, sin pasos previos
curl -s http://127.0.0.1:8080/health
docker compose down                        # los datos quedan en el volumen pgdata; `down -v` los borra
```

La API y la base solo se publican en el loopback del host (`127.0.0.1:8080` y `127.0.0.1:5433`). Las pruebas contra PostgreSQL (`pytest -m postgres`) y contra contenedores (`pytest -m docker`) se omiten de forma visible si no hay base de pruebas o Docker. Detalle: [`specs/004-postgres-container-runtime/quickstart.md`](specs/004-postgres-container-runtime/quickstart.md).

### Canal MCP (spec 005)
El mismo servicio se expone como servidor MCP por stdio, con seis herramientas: `triage_incident`, `create_incident`, `get_active_incidents_summary`, `evaluate_incident_sla`, `check_health` y `search_similar_incidents`. Cada una devuelve la misma proyección que `--format json` del CLI.

El resumen de activos y cada coincidencia de la búsqueda llevan además `untrusted_content_warning`: los textos de incidentes los escribieron terceros y el asistente debe tratarlos como datos. Con `INCIDENTOPS_MCP_READONLY=true` (por defecto `false`), `create_incident` se rechaza con `error [mcp_readonly]` y las consultas siguen disponibles.

```bash
uv run python -X utf8 -m src.adapters.inbound.mcp_server
```

### Búsqueda semántica y agentes LangGraph (specs 006–007, ADR-007)
Con `DATABASE_URL=postgresql://…` **y** una `GEMINI_API_KEY` no vacía se activan tres piezas:

- **Búsqueda semántica:** índice pgvector con `gemini-embedding-001`, cambiable con `GEMINI_EMBEDDING_MODEL`.
- **Verificador LangGraph de duplicados:** la creación añade `possible_duplicates` y `semantic_search`.
- **Agente LangGraph de triaje:** usa `GEMINI_MODEL`, por defecto `gemini-3.5-flash-lite`, y recupera hasta 3 incidentes similares como contexto. Su severidad nunca queda por debajo de la de las reglas.

Si el proveedor falla o tarda, el agente vuelve al motor de reglas, y el resultado publica `"strategy": "heuristic_fallback"`. Sin base PostgreSQL o sin clave, todo funciona con las reglas deterministas (`"strategy": "heuristic"`). Las respuestas de triaje incluyen `strategy` y `similar_incident_ids`, y `POST /api/v1/incidents/triage` es un alias de `POST /v1/triage`.

```bash
curl -s -X POST http://127.0.0.1:8080/api/v1/incidents/triage -H "Content-Type: application/json"   -d '{"reports":[{"raw_text":"Nadie puede pagar desde la aplicación"}]}'
```

### Evaluación de agentes con MLflow 3 (Semana 4, specs 008–012, ADR-008)
El paquete `evals/` compara las estrategias deterministas con los agentes LangGraph sobre corpus fijos. Las corridas se registran en un servidor MLflow 3 autohospedado. Todo corre en el perfil `eval` de Compose, aislado de la base operativa:

- `db-eval`, en `127.0.0.1:5434`, con la base `incidentops_eval`;
- `mlflow`, en `127.0.0.1:5000`.

Copia `.env.example` a `.env` y completa `EVAL_DATABASE_URL` y `GEMINI_API_KEY`. `GEMINI_JUDGE_MODEL` elige el modelo del juez: conviene que sea distinto de `GEMINI_MODEL` y que acepte instrucciones de sistema (no uses modelos de voz `*-tts`). Con `MLFLOW_TRACING_ENABLED=true`, los agentes LangGraph registran además sus trazas en MLflow (apagado por defecto). Esas trazas guardan el texto de los incidentes: úsalo solo con un servidor local.

```bash
docker compose --profile eval up -d --wait db-eval mlflow
uv run --env-file .env python -X utf8 -m evals.seed_corpus                       # reinicia db-eval y siembra el corpus
uv run --env-file .env python -X utf8 -m evals.run_dedup_eval [--skip-judge]     # experimento incidentops-dedup-evals
uv run --env-file .env python -X utf8 -m evals.run_triage_eval [--skip-judge]    # experimento incidentops-triage-evals
uv run --env-file .env python -X utf8 -m evals.inspect_eval --experiment incidentops-triage-evals --run-name triage_langgraph_agent --output evals/reports/reporte.md
```

| Experimento | Corridas | Métricas |
|---|---|---|
| `incidentops-dedup-evals` (8 casos) | `dedup_heuristic_baseline`, `dedup_langgraph_agent` | `duplicate_decision_exact`, `short_circuit_strategy`, juez `dedup_rationale_groundedness` |
| `incidentops-triage-evals` (10 casos) | `triage_rules_baseline`, `triage_langgraph_agent` | `severity_exact_match`, `team_exact_match`, `domain_contract_and_strategy`, juez `triage_rationale_quality` |

Las métricas exactas son la referencia. El juez LLM es informativo hasta que una persona lo audita: la auditoría se registra en `evals/datasets/triage_judge_audit.json` y en §7 de la spec 012. Las evaluaciones miden, no bloquean. La UI está en `http://localhost:5000`: en cada traza, el span `predict_fn` muestra las entradas, las salidas (incluido `rationale`) y las evaluaciones. Los resultados y la auditoría humano-vs-juez se registran en [`EVALS_LOG.md`](EVALS_LOG.md).

### Verificación

```bash
uv run ruff check src/ evals/ tests/                                  # fronteras hexagonales (TID251: mlflow vetado en el núcleo)
uv run python -X utf8 -m pytest -v                                    # suite offline; postgres, docker y eval se omiten sin su infraestructura
uv run python -X utf8 -m pytest -v tests/test_week4_triage_evals.py   # solo la evaluación de triaje (spec 012)
```

### 3. Fase 3 — Auditoría del Motor de Triaje (`src/triage_rules.py`)
Evalúa cómo el motor heurístico actual clasifica los 10 incidentes de [`data/sample_incidents.json`](data/sample_incidents.json) e identifica sus fallos de diseño:

```bash
uv run python -m src.triage_rules
```

### 4. Verificación del Cálculo Determinista de SLA (`src/sla_calculator.py`)
Ejecuta la demostración del cálculo de SLA actual (donde se evidencia el bug de horario hábil en tickets `P2`/`P3`):

```bash
uv run python -m src.sla_calculator
```
