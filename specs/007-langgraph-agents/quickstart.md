# Quickstart de validación: Agentes LangGraph con respaldo determinista (H005)

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **Contratos**: [contracts/](contracts/)

Guía para comprobar que la Parte II funciona de extremo a extremo sin red (suite obligatoria)
y, opcionalmente, con PostgreSQL + pgvector + credenciales (validación manual). No contiene
código de implementación.

## Prerrequisitos

- Python ≥ 3.10 con `uv` sincronizado: `uv sync` (detrás del proxy TLS local:
  `uv sync --system-certs`).
- En Windows, conservar `-X utf8` para evitar `UnicodeEncodeError` con la salida acentuada.
- Para la validación manual del agente: Docker + Compose v2, o una base PostgreSQL accesible,
  con la extensión `vector`, y `GEMINI_API_KEY` válida.
- La suite rápida **no** necesita clave, Docker ni PostgreSQL.

## Nivel 1 — Suite offline (obligatoria)

```bash
uv run ruff check src/
uv run python -X utf8 -m pytest -v
uv run python -X utf8 -m pytest -v -k langgraph_triage
```

Esperado:

- `ruff` termina con código 0 y las fronteras TID251 siguen vigentes.
- La suite completa incluye la Parte I (`test_spec_007_langgraph_duplicates.py`) y la Parte II
  (`test_spec_007_langgraph_triage.py`); todas en verde.
- Ninguna prueba abre red ni usa credenciales reales (RNF-011, Art. 6.5).
- Los casos `postgres`/`docker` aparecen como `SKIPPED` si falta su infraestructura.

Verificación puntual de los escenarios:

```bash
uv run python -X utf8 -m pytest -v -k "e19 or e20 or e21 or e22 or e23"
uv run python -X utf8 -m pytest -v -k "e24 or e25 or e26 or e27"
uv run python -X utf8 -m pytest -v -k "e28 or e29 or e30 or e31 or e32 or e33"
uv run python -X utf8 -m pytest -v -k "e34 or e35 or e36 or e37 or e38 or e39"
```

## Nivel 2 — No regresión del núcleo

```bash
uv run python -X utf8 -m src.sla_calculator
uv run python -X utf8 -m src.triage_rules
```

Esperado:

- `src.sla_calculator` ejecuta sus 12 aserciones y sale con `0`.
- La auditoría de `data/sample_incidents.json` produce **exactamente** la salida actual
  (Art. 1.5, 1.12, 1.13; RNF-007).
- La línea base sigue disponible sin red ni credenciales.

## Nivel 3 — Línea base por los canales (sin clave)

```bash
# REST
uv run uvicorn src.main:app --host 127.0.0.1 --port 8080
curl.exe -s http://127.0.0.1:8080/v1/triage `
  -H "Content-Type: application/json" `
  -d '{\"reports\":[{\"raw_text\":\"La pasarela de pagos está caída, ningún cliente puede pagar\"}]}'

# Alias exacto
curl.exe -s http://127.0.0.1:8080/api/v1/incidents/triage `
  -H "Content-Type: application/json" `
  -d '{\"reports\":[{\"raw_text\":\"La pasarela de pagos está caída, ningún cliente puede pagar\"}]}'

# CLI
uv run python -X utf8 -m src.adapters.inbound.cli triage \
  --raw-text "La pasarela de pagos está caída, ningún cliente puede pagar" --format json

# MCP (stdio)
uv run python -X utf8 -m src.adapters.inbound.mcp_server
```

Esperado con `sqlite:///:memory:` y sin `GEMINI_API_KEY`:

- severidad `P0`, componente `payment-gateway`, equipo `Backend-Core`, acción
  `escalate_24x7`, clave `payment-availability`;
- `strategy: "heuristic"` y `similar_incident_ids: []`;
- los cuatro cuerpos de triaje son idénticos (E34).

Prueba del alias de componente:

```bash
uv run python -X utf8 -m src.adapters.inbound.cli triage \
  --raw-text "La pasarela payments-gateway está caída" --format json
```

Esperado: se publica `payment-gateway`, nunca `payments-gateway`.

La creación debe seguir sin los campos nuevos:

```bash
uv run python -X utf8 -m src.adapters.inbound.cli create \
  --title "Cobros caídos" \
  --raw-text "La pasarela de pagos está caída, ningún cliente puede pagar" \
  --format json
```

Esperado: cuerpo de spec 003 + spec 006, sin `strategy`, `triage_strategy` ni
`similar_incident_ids`.

## Nivel 4 — Agente compuesto (manual, opcional)

Requiere PostgreSQL con `pgvector`, el índice con incidentes y una clave válida.

```bash
# Base de runtime y API en contenedores (loopback)
docker compose up -d --build --wait

# Variables del proceso que compone el agente (PowerShell)
$env:DATABASE_URL = "postgresql://incidentops:incidentops@127.0.0.1:5433/incidentops"
$env:GEMINI_API_KEY = "..."
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
uv run python -X utf8 -m src.adapters.inbound.cli triage `
  --raw-text "nadie en ninguna empresa está pudiendo pagar desde la aplicación" --format json
```

Esperado:

- `strategy: "langgraph_agent"` cuando el proveedor responde con un veredicto válido;
- `similar_incident_ids` con 0–3 ids realmente presentes en el índice (nunca inventados);
- severidad final nunca inferior a la de la línea base (suelo de criticidad);
- la última nota de `analysis` empieza por «Lectura semántica:»;
- el cuerpo por REST, CLI y MCP coincide para el mismo reporte y la misma composición.

Comportamiento ante fallos (se puede simular apagando la base o usando una clave inválida):

- el canal **siempre** responde con severidad, componente y acción;
- `strategy: "heuristic_fallback"` y `similar_incident_ids: []`;
- ningún mensaje de error contiene títulos, `raw_text`, snippets, la clave ni la URL.

## Nivel 5 — PostgreSQL de pruebas (si está disponible)

```bash
docker compose --profile test up -d --wait db-test
$env:INCIDENTOPS_TEST_POSTGRES_URL = "postgresql://incidentops:incidentops@127.0.0.1:55432/incidentops"
$env:INCIDENTOPS_TEST_PGVECTOR_URL = "postgresql://incidentops:incidentops@127.0.0.1:55432/incidentops"
uv run python -X utf8 -m pytest -v -m postgres
```

Esperado: la Parte I y los casos PostgreSQL de la Parte II en verde, incluida la paridad del
`snippet`. Un caso omitido no cuenta como verde (Constitución 3.6).

## Criterios de aceptación rápida

| Comprobación | Resultado esperado |
|---|---|
| `pytest -k langgraph_triage` | 21 escenarios E19–E39 + requisitos, todos verdes y offline. |
| `strategy` sin agente | `heuristic`; con agente válido, `langgraph_agent`; con fallo, `heuristic_fallback`. |
| `similar_incident_ids` | Lista de 0–3 ids del contexto; `[]` sin agente o con respaldo. |
| Creación | Cuerpo sin los campos nuevos. |
| Alias de componente | Se acepta `payments-gateway` y se publica `payment-gateway`. |
| Alias REST | Mismo cuerpo y códigos que `/v1/triage`. |
| Auditoría y `_run_demo()` | Salida idéntica a la actual. |
| `ruff check src/` | Código 0, sin `noqa` nuevos. |

## Problemas frecuentes

| Síntoma | Causa probable | Acción |
|---|---|---|
| `strategy` siempre `heuristic` con clave | `DATABASE_URL` no es `postgresql://…` | El contexto requiere el índice vectorial; usar PostgreSQL (FR-026). |
| `heuristic_fallback` constante | Clave inválida, cuota agotada o modelo no disponible | Revisar la clave y `GEMINI_MODEL`; el respaldo es el comportamiento esperado. |
| `similar_incident_ids` vacío con agente | Índice sin incidentes por encima de 0.45 o almacén caído | Indexar incidentes; un fallo de contexto no es un error del canal (E33). |
| El cuerpo de creación trae campos nuevos | Se publicó por error en `creation_to_contract` | La creación no debe cambiar (FR-025). |
| `pytest` intenta red | Se inyectó un proveedor real | Usar `FakeVerdictProvider` y `InMemorySemanticSearch`. |
| `ruff` con hallazgo TID251 | Un import de `langgraph`/`langchain` en dominio o aplicación | Moverlo a `src/adapters/outbound/`. |
