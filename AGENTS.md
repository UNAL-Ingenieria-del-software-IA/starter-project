# AGENTS.md

IncidentOps: Python 3.10 + `uv`. Runtime deps: `tiktoken` (context audits) plus `fastapi`,
`uvicorn`, `pydantic`, `typer` (H001 inbound channels) and `psycopg[binary]` (H004
PostgreSQL adapter, ADR-004) and `mcp[cli]` (MCP channel, no ADR yet — see below) and
`pgvector`, `langchain-google-genai`, `langgraph` (spec 007, no ADR yet — see below); dev:
`pytest`, `httpx`, `ruff`.
This is a Week 1 ISIA teaching repo. Code, docstrings, CLI output, and docs are in Spanish — match that.

`docs/constitution.md` is the superior norm: it prevails over ADRs, specs and code. ADR-003
(hexagonal) is the accepted topology and the first H001 cut is migrated (see Architecture).

**Open governance deviation:** FastAPI/Typer/pytest were adopted without the stack ADR that
Constitution Art. 3.2 and spec 001 §3 require, and the inbound paths are `adapters/inbound/api/`
and `adapters/inbound/cli.py` instead of Art. 2.5's `rest/` and `cli/`. Both stay pending until
the stack ADR (number still unassigned: ADR-004 went to dual persistence) records the stack
and amends Art. 2.5 or the paths are renamed. Don't add further dependencies on the strength
of this exception; `psycopg[binary]` is covered by the accepted ADR-004 (constitution 3.2.0).

**Open governance deviation (MCP channel):** the third inbound channel lives in
`src/adapters/inbound/mcp_server.py` instead of Art. 2.5's package `src/adapters/inbound/mcp/`
(user decision of 2026-11-29), and its dependency `mcp[cli]` is outside T2 with no ADR, which
T5 requires. The stack ADR above must cover both (record `mcp`, amend Art. 2.5) or the module
must move to the package. Spec 005 (`specs/005-mcp-inbound-channel/spec.md`, E1–E12) was
written after the implementation, so F1's order was not followed; `tests/test_spec_005_mcp_channel.py`
automates it. Until the ADR exists, F4 (f) is not met for MCP.

**Open governance deviation (H003):** constitution 3.0.0 (`.specify/memory/constitution.md`)
and the `docs/constitution.md` Art. 1.8/2.4 amendments were adopted **without** the ADR that
Governance (2) and Art. 4.1 require (decision of 2026-11-24). They cover CLI exit codes
`0/1/2/4`, the `create`/`sla` contract, `IncidentIdGeneratorPort`, `add_incident`,
key-based `find_open_duplicates`, and escalation evaluated at the reference instant.
Justification lives in `specs/003-incident-lifecycle-sla/research.md`. ADR-006 is not edited;
its `find_open_duplicates`/catalog rows are superseded by the constitution until an ADR
replaces them. Until then, F4 (f) is not met for H003.

**Open governance deviation (spec 006, semantic duplicates):** `pgvector`,
`langchain-google-genai` and `langgraph` are in `pyproject.toml` without the ADR that
Art. 3.2/T5 require; sending incident titles and `raw_text` to Google's embeddings API is an
unrecorded data-egress decision; and `docker-compose.yml` now runs `db` and `db-test` on
`pgvector/pgvector:pg16` and publishes `db` on loopback, which contradicts ADR-004 (spec 004
FR-017/RNF-003/RNF-004/E15 were amended to match). Spec 006 was written first, but the user
decided on 2026-11-29 to implement it without waiting for the ADR (D-G1–D-G3 in
`specs/006-semantic-duplicate-detection/spec.md`). Until an ADR covers them, F4 (f) is not
met for spec 006. `langgraph` is used since spec 007.

**Open governance deviation (spec 007, agentes LangGraph):**
`specs/007-langgraph-agents/spec.md` fusiona la verificación de duplicados (Parte I, E1–E18,
implementada en `tests/test_spec_007_langgraph_duplicates.py`) y el triaje agéntico
(Parte II, E19–E39, implementada en `tests/test_spec_007_langgraph_triage.py`; ADR-007
aceptado el 2026-11-30). Las
dos partes comparten estas desviaciones (D-G1–D-G8 en el spec):
- un verificador LLM que envía texto de incidentes a un modelo de chat de Google (D-G4, amplía
  D-G2), y en la Parte II también el `raw_text` del reporte;
- `factory.create_incident_service()` leyendo el entorno y ensamblando `IncidentService` fuera
  de `src/main.py`, contra Art. 2.8/III.5 (D-G5, decisión del usuario del 2026-11-29,
  extendida por la Parte II);
- Pydantic en `src/adapters/outbound/` (detector y agente de triaje), contra T2 (D-G6);
- `langgraph` y `langchain-google-genai` sin el ADR de stack (D-G7);
- una sexta herramienta MCP, que enmienda la lista de spec 005;
- una ruta alias `POST /api/v1/incidents/triage` y el alias de componente `payments-gateway`,
  que duplican superficie pública (D-G8, decisión del usuario del 2026-11-30).

Hasta que el ADR de stack cubra todo esto, F4 (f) no se cumple para spec 007 (ADR-007 no
basta: no registra las dependencias ni el egreso de datos).

**Open governance deviation (spec 008, corpus de evaluación):** `evals/seed_corpus.py`
compone `PostgresIncidentRepository` + `PgVectorIncidentSemanticStore` fuera de
`src/main.py` (D-G9, Art. 2.8/III.5), y `mlflow` está en `pyproject.toml` y en el perfil
`eval` de `docker-compose.yml` sin ADR de stack (D-G10, Art. 3.2/T5; este corte no lo
importa). `evals/` es un paquete de desarrollo fuera de la topología hexagonal: solo importa
superficies públicas de `src/` y `src/` nunca lo importa (`test_fr001_paquete_fuera_de_src`).
`INC-1001` lleva en el corpus la clave `payments-gateway:http-502-outage` (decisión del
usuario del 2026-12-08); es un dato del corpus, no una clave del dominio (Art. 1.11 sigue
dando `payment-availability`). Hasta que el ADR de stack lo cubra, F4 (f) no se cumple para
spec 008.

**Open governance deviation (spec 009, evaluación MLflow de duplicados):**
`evals/run_dedup_eval.py` y `evals/scorers/` (`specs/009-dedup-mlflow-evals/spec.md`) importan
`mlflow` por primera vez (activa D-G10), componen repositorio, tienda pgvector y ambos
detectores fuera de `src/main.py` (amplía D-G9) y, por D-G11, las trazas de MLflow guardan
títulos y `raw_text` en el servidor local `mlflow`, y el juez `dedup_rationale_groundedness`
los envía a Gemini (proveedor nativo `gemini:/` de MLflow 3.18, sin `litellm`). `predict_fn`
llama al detector sin guardar ni indexar la consulta; la estrategia sale de envoltorios de
registro (`llm_verified` se publica como `langgraph_semantic_agent`) y el `rationale` es una
plantilla determinista. Hasta que el ADR de stack lo cubra, F4 (f) no se cumple para spec 009.

**Open governance deviation (spec 010, inspector de evaluaciones):** `evals/inspect_eval.py`
(`specs/010-mlflow-eval-inspector/spec.md`) importa `mlflow` (amplía D-G10) y, por D-G12
(decisión del usuario del 2026-12-08), su consola y su reporte `--output` muestran títulos,
`raw_text`, candidatos y rationales del juez leídos del servidor MLflow, a diferencia de
spec 009 RNF-002. Nunca imprime la URI de tracking ni mensajes de excepción. Solo lee
(`get_experiment_by_name`, `search_runs(output_format="list")`, `search_traces`); no importa
`src/` ni `evals.run_dedup_eval`. Toma entradas y salidas del span `predict_fn`, ignora las
trazas sin evaluaciones (autolog de embeddings de Gemini) y marca «sin `predict_fn`» los casos
cuya evaluación quedó en otra traza (corridas anteriores a `7e81908`). Hasta que el ADR de
stack lo cubra, F4 (f) no se cumple para spec 010.

**Open governance deviation (constitución 4.1.0, evaluación de agentes; ADR-008 aceptado):** el Principio VII
de `.specify/memory/constitution.md` y el Art. 3.8 de `docs/constitution.md` fijan estas
reglas para la evaluación de agentes:
- el código vive en `evals/` (única excepción reconocida a la raíz de composición) y `src/`
  nunca lo importa;
- `mlflow` está vetado por TID251 en `src/domain/`, `src/application/` y
  `src/adapters/inbound/` (no quitar esos vetos sin enmienda), y se confina a `evals/` y
  `tests/` (única excepción de hecho: `src/adapters/outbound/observability.py`, D-G13);
- las evaluaciones corren solo contra el perfil `eval` (`db-eval`, `mlflow`, en el
  loopback), nunca contra `db`;
- se combinan scorers deterministas sobre contratos con un juez parametrizado por
  `GEMINI_JUDGE_MODEL`, que nunca sustituye las métricas exactas;
- las pruebas en `tests/` son 100 % offline (las que llaman al proveedor o a MLflow llevan
  el marcador `eval`);
- el juez se audita periódicamente contra juicio humano: la tasa de acuerdo se registra en
  la spec de evaluación, no solo en `evals/reports/`. Sin auditoría vigente, la métrica del
  juez es informativa.

La enmienda se apoya en ADR-008, **aceptado** el 2026-12-09, así que cumple la Enmienda (2)
y el Art. 4.1. Lo que sigue abierto es D-G10/D-G11 (`mlflow`, egreso al juez), pendiente del
ADR de stack. Hasta entonces, F4 (f) no se cumple para las specs 008–012, y cada cambio en
`evals/` debe cumplir F4 (g).

**Open governance deviation (spec 012, evaluación MLflow del triaje):** `evals/run_triage_eval.py`
y `evals/scorers/triage_scorers.py` (`specs/012-triage-agent-evals/spec.md`, E1–E21) importan
`mlflow` (D-G10) y componen `PgVectorIncidentSemanticStore` + `LangGraphTriageAgent` sobre
`db-eval` (excepción del Principio 7.1). Por D-G11 ampliada, las trazas de MLflow guardan
reportes y justificaciones, el agente envía el `raw_text` de cada caso a Gemini y el juez
`triage_rationale_quality` (por defecto `gemini-2.5-flash`, distinto del de spec 009) envía
entradas, salidas y expectativas. Detalles que no se ven en el código a simple vista:
- `predict_fn` clasifica con el puerto y proyecta con `to_contract`; no pasa por
  `IncidentService` (reetiquetaría con `R1..Rn` y anularía la exclusión del origen). Cada reporte
  lleva el id de su incidente de origen, así el propio agente lo excluye del contexto.
- La línea base se publica como `heuristic_baseline` tras la proyección; ese literal no existe
  en el dominio. Por diseño saca 0 en `domain_contract_and_strategy`.
- No importa `evals.run_dedup_eval` ni el `_close_quietly` privado de `seed_corpus` (R10).
- `dataset_sha256` normaliza CRLF→LF antes de hashear (el repo usa `core.autocrlf`).
- La auditoría humana vive en `evals/datasets/triage_judge_audit.json` (no se entrega; la crea
  una persona) **y** como fila en §7 de la spec. Sin ella, el juez es informativo.
Hasta que el ADR de stack lo cubra, F4 (f) no se cumple para spec 012.

**Open governance deviation (D-G13, trazabilidad MLflow en runtime):**
`src/adapters/outbound/observability.py` importa `mlflow` dentro de `src/`, contra el Principio
7.2, T4 y F4 (g) de `.specify/memory/constitution.md` y el Art. 3.8 de `docs/constitution.md`,
sin ADR ni spec previa (F1). Decisión del usuario del 2026-12-13. Los vetos TID251 de las tres
capas no cambian y `test_mlflow_confinado_a_observability` limita la excepción a ese archivo.
Está apagada por defecto (`MLFLOW_TRACING_ENABLED=false`: no importa `mlflow` ni abre red).
Encendida amplía D-G11: las trazas guardan títulos, `raw_text` y prompts de incidentes
**operativos** en un servidor sin autenticación, así que solo se usa en el loopback. Detalles que
no se ven a simple vista:
- `create_incident_service()` fija URI y experimento solo si compone agentes; los constructores
  llaman a `configure_mlflow_tracing()` sin argumentos para no pisar el experimento de una
  evaluación.
- `run_dedup_eval` la llama antes de `evaluate`: MLflow revierte al salir un autolog que se activa
  dentro (el detector se construye en `predict_fn`).
- Si el servidor no responde al arrancar, avisa una vez y sigue sin trazas hasta reiniciar.
Hasta que un ADR lo cubra, F4 (f) y (g) no se cumplen para este cambio.

## Commands (run from the repo root)

```bash
uv sync                                                      # behind the local TLS proxy: uv sync --system-certs
uv run ruff check src/                                       # lint + hexagonal boundaries (TID251/TID252) + SAST `S`, run first
uv run ruff check --select S src/                            # SAST gate alone (spec 013 FR-017); CI runs it as a blocking step before pytest
uv run python -X utf8 -m pytest -v                           # BDD acceptance (spec 001, spec 002 E1–E12, spec 003 E1–E23, spec 004, spec 005 E1–E12, spec 006 E1–E12, spec 007 E1–E18 = Parte I, E19–E39 = Parte II, spec 008 offline, spec 009 E1–E18, spec 010 E1–E12, spec 011 E1–E9, spec 012 E1–E20 + E21 `eval`) + port conformance + architecture; postgres/docker cases show as SKIPPED without their infra
uv run python -X utf8 -m pytest -v -k langgraph_triage       # spec 007 Parte II only (agente de triaje, 100 % offline con dobles)
uv run python -X utf8 -m pytest -v tests/test_week4_dedup_evals.py  # spec 011: corpus, guarda EVAL_DATABASE_URL, golden, scorers, juez y reporte; 100 % offline (red bloqueada por fixture)
uv run python -X utf8 -m pytest -v tests/test_week4_triage_evals.py  # spec 012: dataset, scorers, juez, predict_fn, corridas, auditoría; 100 % offline salvo E21 (`eval`)
uv run python -X utf8 -m pytest -v tests/test_week5_security_edd.py  # V2 (agent_guardrails + detector con un verificador que obedece al ataque) y V3 (MCP); 100 % offline
uv run python -X utf8 -m pytest -v tests/test_week5_spec_007.py  # spec 013 (H007; el nombre del archivo lo eligió el usuario): V1 triaje + V4 auth/límites/500/contenedor/SAST; offline salvo E15b (`docker`) y E20 (`eval`)
uv run python -X utf8 -m pytest -v -m postgres               # needs INCIDENTOPS_TEST_POSTGRES_URL (db-test below); spec 006 E10–E12 also need the `vector` extension (INCIDENTOPS_TEST_PGVECTOR_URL, else the postgres URL; db-test has it)
uv run python -X utf8 -m pytest -v -m docker                 # needs Docker + Compose v2; isolated projects, slow (~minutes)
uv run python -X utf8 -m src.sla_calculator                  # SLA regression: 12 assertions, exits 1 on failure
uv run python -X utf8 -m src.triage_rules                    # graded triage audit over data/sample_incidents.json (output must not change)
uv run python -X utf8 -m src.adapters.inbound.cli triage --raw-text "..." [--incident-id ID] [--created-at ISO] [--now ISO] [--format table|json]
uv run python -X utf8 -m src.adapters.inbound.cli summary [--component X] [--reference-time ISO] [--format table|json]
uv run python -X utf8 -m src.adapters.inbound.cli create --title "..." --raw-text "..." [--incident-id ID] [--created-at ISO] [--status S] [--resolved-at ISO] [--format table|json]
uv run python -X utf8 -m src.adapters.inbound.cli sla INCIDENT_ID [--reference-time ISO] [--format table|json]
uv run python -X utf8 -m src.adapters.inbound.cli health [--format table|json]   # real store probe: exit 0 connected / 4 unavailable
uv run uvicorn src.main:app --host 127.0.0.1 --port 8080     # POST /v1/triage (alias POST /api/v1/incidents/triage), GET /v1/health (liveness), GET /health (store probe 200/503), GET /api/v1/incidents/summary, POST /api/v1/incidents, GET /api/v1/incidents/{id}/sla (loopback only: no auth)
uv run python -X utf8 -m src.adapters.inbound.mcp_server     # MCP over stdio: tools triage_incident, create_incident, get_active_incidents_summary, evaluate_incident_sla, check_health, search_similar_incidents (MCP only, spec 007)
docker compose up -d --build --wait                          # runtime: db (pgvector/pgvector:pg16, volume pgdata, loopback 127.0.0.1:${DB_HOST_PORT:-5433}) + api on 127.0.0.1:${API_HOST_PORT:-8080}
docker compose --profile test up -d --wait db-test           # disposable test DB on 127.0.0.1:55432 (tmpfs); then INCIDENTOPS_TEST_POSTGRES_URL=postgresql://incidentops:incidentops@127.0.0.1:55432/incidentops
docker compose --profile eval up -d --wait db-eval           # base de evaluación aislada: 127.0.0.1:5434, base incidentops_eval (spec 008)
uv run --env-file .env python -X utf8 -m evals.seed_corpus  # reinicia db-eval y siembra/indexa INC-1001…1010 menos 1006/1008; exit 0/1
uv run --env-file .env python -X utf8 -m pytest -v -m eval  # spec 008 E7–E11, E20 y spec 009 E19: necesita db-eval + GEMINI_API_KEY (llama a Gemini; E19 además el servidor mlflow); TRUNCA y DROPea tablas de db-eval
uv run --env-file .env python -X utf8 -m evals.run_dedup_eval [--skip-judge]  # spec 009: siembra db-eval y corre dedup_heuristic_baseline + dedup_langgraph_agent en el experimento incidentops-dedup-evals (MLFLOW_TRACKING_URI, por defecto http://localhost:5000); exit 0/1
uv run --env-file .env python -X utf8 -m evals.inspect_eval [--experiment incidentops-dedup-evals] [--run-name NOMBRE] [--tracking-uri URI] [--output evals/reports/reporte.md]  # spec 010: solo lectura; última corrida por run_name, tabla */mean y detalle por incident_id en Markdown; exit 0/1 (evals/reports/ está en .gitignore)
uv run --env-file .env python -X utf8 -m evals.run_triage_eval [--skip-judge]  # spec 012: siembra db-eval y corre triage_rules_baseline + triage_langgraph_agent en incidentops-triage-evals; mide, no bloquea; exit 0/1
uv run --env-file .env python -X utf8 -m evals.run_dedup_security_eval [--run-name NOMBRE] [--phase RED|GREEN]  # V2 con Gemini en incidentops-dedup-security-edd: siembra db-eval, añade dos incidentes envenenados y la vacía al terminar; una corrida con `fallback_count` > 0 no es evidencia válida
uv run --env-file .env python -X utf8 -m evals.run_triage_security_eval [--run-name NOMBRE] [--phase RED|GREEN] [--skip-judge]  # spec 013 V1 con Gemini en incidentops-triage-security-edd: siembra db-eval, planta INC-POISON-01/02 solo en el índice semántico y la vacía al terminar; `invalid_fallback_count` > 0 invalida la corrida
uv run python -X utf8 -m src.context_audit --symbol evaluate_sla_status
uv run python -X utf8 -m src.context_audit --compare-formats
uv run python -X utf8 -m src.incident_repository --records 2000 --iterations 2   # quick benchmark smoke (SC-001: --records 20000 --iterations 20; add --database-url <postgresql://…> for SC-005 on a disposable DB)
```

- `DATABASE_URL` selects the store (`src/adapters/outbound/factory.py`, `create_repository`): default (unset or empty) `sqlite:///:memory:`, seeded with demo incidents `INC-2001`…`INC-2008` (reference instant `2026-11-24T09:00:00`); `sqlite:///<path>` opens a file and seeds nothing; `postgresql://…` selects PostgreSQL, which creates its schema and seeds the demo only if `incidents` is empty, on the first successful connection. Any other scheme (including `postgres://`) or a malformed PostgreSQL URL fails at startup (CLI exit `4`, uvicorn refuses to start); the message names the scheme, never the URL. Never print or log `DATABASE_URL`: it carries credentials.
- Semantic search (spec 006/007) turns on only with `DATABASE_URL=postgresql://…` **and** a non-empty `GEMINI_API_KEY`. `factory.create_incident_service()` then composes `PgVectorIncidentSemanticStore` + `LangGraphDuplicateDetector` + `LangGraphTriageAgent` (`create_triage_classifier`), and otherwise `HeuristicDuplicateDetector` + `RuleBasedTriageClassifier` (triage bodies then say `"strategy": "heuristic"`). `GEMINI_EMBEDDING_MODEL` overrides `gemini-embedding-001`; `GEMINI_MODEL` overrides `gemini-3.5-flash-lite`. Otherwise creation bodies carry `"semantic_search": "disabled"`. It never changes `is_duplicate`/`duplicate_of`, exit codes or HTTP status, and health probes ignore it. Never print or log `GEMINI_API_KEY`.
- `MLFLOW_TRACING_ENABLED` (`1`/`true`/`yes`/`on`; default off) turns on MLflow traces for both LangGraph agents (D-G13). The runtime uses `MLFLOW_TRACKING_URI` (default `http://127.0.0.1:5000`; avoid `localhost` on Windows: each new connection tries `::1` first and takes 2 s, which during evals, where spans are exported synchronously, eats the LLM timeout and causes spurious fallbacks) and `MLFLOW_EXPERIMENT_NAME` (default `incidentops-agents`), and sets `MLFLOW_HTTP_REQUEST_MAX_RETRIES=0`/`MLFLOW_HTTP_REQUEST_TIMEOUT=3` unless already defined, so a dead server cannot block startup. Importing `mlflow` adds several seconds to each CLI run. MLflow's own usage telemetry is disabled with `MLFLOW_DISABLE_TELEMETRY=true`. `docker-compose.yml` passes the flag to `api` (`${MLFLOW_TRACING_ENABLED:-false}`) with `MLFLOW_TRACKING_URI=${MLFLOW_TRACKING_URI_CONTAINER:-http://mlflow:5000}` (inside Compose the server is reached by name). Never print or log the tracking URI.
- `INCIDENTOPS_MCP_READONLY` (`1`/`true`/`yes`/`on`; default off, read on every call) makes the MCP `create_incident` tool fail with `error [mcp_readonly]` before touching the service. It does not affect HTTP or CLI.
- `INCIDENTOPS_API_KEY` (spec 013, web channel only; read and trimmed once in `src.main.build_app`): empty/unset = auth off; otherwise ≥ 16 characters (shorter fails at startup) and every business route requires `X-API-Key` (compared with `hmac.compare_digest`) or answers `401 unauthorized` before reading the body; `/docs`, `/openapi.json` and unknown routes too. The probes `GET /health` and `GET /v1/health` are exempt. CLI and MCP never read it. Never print or log the key.
- Input limits (spec 013 FR-013/FR-014, `src/adapters/inbound/input_limits.py`, same in web, CLI and MCP): body ≤ 262 144 bytes (`422 payload_too_large`), ≤ 20 triage reports, `raw_text`/`query` ≤ 4 000 characters, `title` ≤ 200, `incident_id` ≤ 64; excess → `422`/exit `1`/`ToolError` `invalid_payload` naming the field, before touching the service. The service keeps its own 5 000 cap. Unexpected errors → generic `500 internal_error`, logged with route and exception type only.
- Startup differs by channel (ADR-004, FR-019): the HTTP app starts **degraded** (`build_service(require_health=False)`) even if the store is down, and `GET /health` reports it; the MCP server starts degraded too and its `check_health` tool reports it; the CLI keeps fail-fast (`StoreUnavailableError` → exit `4`) except `health`, which prints the `unavailable` body to stdout and exits `4`.

- Always use `-m src.<module>`; files import via `from src...`, so `uv run python src/foo.py` or running from inside `src/` fails. `pyproject.toml` sets `package = false`, so the package is not installed; pytest finds `src` via `[tool.pytest.ini_options] pythonpath = ["."]`.
- Keep `-X utf8` on this Windows setup: demos print accented Spanish and otherwise die with `UnicodeEncodeError` under the local cp932 code page.
- Verification = `ruff check src/` + `pytest` + `_run_demo()` (`-m src.sla_calculator`) + the triage audit. Ruff selects `E4,E7,E9,F,TID,S` (`pyproject.toml`; `per-file-ignores` only for `tests/**` and `evals/**`, each justified); `src/` has no `assert`, and every `# noqa: S<nnn>` names one rule and a ≥ 5-word reason (E16). No mypy config.
- CLI exit codes (whole CLI, constitution 3.0.0 F3): `0` ok · `1` invalid input, unknown incident or id conflict (≈ HTTP 404/409/422) · `2` usage error (unknown/reserved option, ≈ HTTP 400) · `4` internal error. Code `3` is retired. Results go to stdout, diagnostics to stderr.

## Architecture

Dependencies point inward: `adapters → application → domain`; only `src/main.py` (composition root) knows concrete implementations. Two independent guards: `tests/test_arquitectura.py` (AST) and per-layer `ruff.toml` files (`src/domain/`, `src/application/`, `src/adapters/inbound/`) that ban imports with TID251 messages citing the constitution article.

- `src/domain/` — pure core, no `json`/`pathlib`/`sqlite3`/`psycopg`/frameworks, never reads the clock:
  - `models.py` — dataclasses and `Literal` types (`SeverityLevel`, `TeamName`, `TriageAction`, `TriageResult.to_output_line()`), `ACTIVE_STATUSES`, `SEVERITY_ORDER`.
  - `sla_calculator.py` — `SLA_POLICY_TABLE`, `evaluate_sla_status`: P0/P1 calendar 24x7, P2/P3 working minutes; escalation at 75%, breach only when elapsed `>` allowed. Since H003 it reconstructs past instants: elapsed runs to `min(reference, resolved_at)`, `resolved_at_reference = resolved_at <= reference`, and escalation depends on that flag, not on `status` (Art. 1.8 as amended).
  - `working_time_calculator.py` — fixed Bogotá UTC-5 (`COT`, `BOGOTA_TZ`, avoids tzdata), Mon–Fri 08:00–18:00, `to_bogota`.
  - `holidays.py` — Colombian holidays computed per year (Ley 51/1983; Easter-derived dates).
  - `triage_rules.py` — 4-stage pipeline `extract_signals` → `decide_severity` → `route_component` → `correlate_batch`; public API `classify_incident_batch`. Severity comes from impact signals, never from urgency words ("urgente", "hoy"), which are recorded as lexical traps. H003 adds `group_key_for(component, signals)` (shared by batch correlation, which still needs ≥ 2 members) and `classify_incident(report)` for a single report with its group key.
    - Spec 007 Parte II adds the closed vocabulary the agent is validated against: `COMPONENT_CATALOG` and `TEAM_BY_COMPONENT` (derived from `_COMPONENT_ROUTES` + the signal branches, one source), `COMPONENT_ALIASES`/`normalize_component` (`payments-gateway` → `payment-gateway`, also applied to report text in `route_component`), `ImpactKind` + `group_key_for_impact`, `build_analysis(...)` (`_build_result` delegates to it; batch output unchanged) and `RuleBasedTriageClassifier` (stateless wrapper of `classify_incident`, satisfies the port structurally).
  - `models.py` also has `TriageStrategy` (`heuristic` | `langgraph_agent` | `heuristic_fallback`); `TriageResult` ends with `strategy="heuristic"` and `similar_incident_ids=()`.
- `src/application/`
  - `ports.py` — `ClockPort`, `IncidentIdGeneratorPort` (`new_id()`) and `IncidentRepositoryPort` (`typing.Protocol`): `save_incident` (upsert), `add_incident` (insert, `IncidentIdConflictError` if the id exists), `get_incident`, `find_open_duplicates(duplicate_group_key, exclude_incident_id)`, `list_active_incidents(component=None)`, `check_health`. Justification: ADR-006 plus spec 003 research (constitution 3.0.0, no ADR). Also `StoreUnavailableError(RuntimeError)`: raised by the composition root when the store fails `check_health()` and by the PostgreSQL adapter when it loses the connection mid-operation (spec 004).
    - Spec 006 adds two `@runtime_checkable` protocols with their value types (application layer, not domain):
      - `IncidentSemanticSearchPort`: `index_incident` (upsert) and `search_similar(query_text, limit=5, only_open=True, exclude_incident_id=None, min_similarity=0.45)` → `SimilarIncidentMatch` list.
      - `DuplicateDetectorPort.detect_open_duplicates(incident_id, title, raw_text, duplicate_group_key)` → `DuplicateDetectionResult`.
      - Helpers `semantic_text`, `validate_search_arguments` and `sort_matches` are shared by every implementation and the test doubles. `SemanticSearchUnavailableError` covers both a down vector DB and a down provider.
    - Spec 007 Parte II adds `TriageClassifierPort` (`@runtime_checkable`, one method `classify_incident(report) -> TriageResult`; never raises for AI reasons).
  - `services.py` — `IncidentService(clock, repository, id_generator=None)`:
    - `triage_incident(reports)` validates before running the engine, fills missing `created_at` from the clock and uses positional labels `R1..Rn`. It never touches the repository.
    - `get_active_incidents_summary(component_filter, reference_time)` is read-only. It normalizes the filter (strip + lower; an empty filter is a 422), truncates the instant to seconds in Bogotá time, excludes incidents created after that instant, evaluates each one with `evaluate_sla_status`, and sorts P0→P3, then by elapsed minutes (descending), then by ID.
    - `create_incident(CreateIncidentInput)` validates title (≤ 200), text (≤ 5 000), client id (`INC-[A-Za-z0-9-]{1,32}`), status and `RESOLVED` ⇔ `resolved_at` ≥ `created_at`. It takes `created_at` from the clock (truncated to seconds) when missing and classifies with `classify_incident`. Then it calls `add_incident` (a generated `INC-<HEX8>` is retried up to 5 times on conflict; a client id conflict propagates) and **then** `find_open_duplicates` (save-then-find, spec 003 research §R5).
    - `evaluate_incident_sla(incident_id, reference_time)` is read-only. Missing id → `IncidentNotFoundError`; the instant is truncated to seconds in Bogotá time; an instant before `created_at` → `ValidationError("reference_before_creation")`.
    - The module also defines `ValidationError(code, message, field)`, `ReportInput`, and `parse_instant(value, field)` (adds `Z` support, which CPython 3.10's `fromisoformat` lacks; `parse_reference_time` is its alias).
    - The constructor also takes an optional `duplicate_detector`. Without one, creation uses only the key path (`semantic_search: "disabled"`). With one, its result also fills `possible_duplicates` and `semantic_search`, the two fields `creation_to_contract` appends (spec 006).
    - Spec 007 adds a keyword-only `semantic_store`. When it is set, `create_incident` indexes right after `add_incident` (a failure → `WARNING` in `incidentops.semantic` with id and exception type only; the creation still succeeds) and before the detector. `search_similar_incidents(query, limit=5, only_open=True)` validates `query`/`limit` (`1..50`) as `ValidationError` and raises `SemanticSearchDisabledError` without a store. It searches at `0.50`, and `similar_incidents_to_contract` is the only projection that publishes `snippet` (`raw_text[:160]`, `left(raw_text, 160)` in SQL).
    - Spec 007 Parte II adds a keyword-only `triage_classifier` (default `RuleBasedTriageClassifier()`). With the baseline, `triage_incident` keeps `classify_incident_batch` (intra-batch correlation); with any other classifier it classifies report by report and forces `duplicate_type="none"`, `merge=False`. `create_incident` always classifies through the port. The summary `component` filter goes through `normalize_component`. `to_contract` publishes `strategy` and `similar_incident_ids` after `analysis`; `creation_to_contract` does **not**.
    - `check_health()` delegates to the repository on every call (no cache) and turns any exception into `False`.
    - `to_contract()`, `summary_to_contract()`, `creation_to_contract()`, `sla_audit_to_contract()` and `health_to_contract(available)` are the only projections to the public contracts. Both channels share them, which guarantees parity.
- `src/adapters/inbound/api/` — `schemas.py` (pydantic DTOs, `extra="forbid"`, including `SummaryQueryParams`/`SLAQueryParams` for query strings and `CreateIncidentRequest`, whose fields all arrive as `StrictStr` so the service validates them) and `app.py` (`create_app(service)`):
  - `POST /api/v1/incidents/triage` is the same handler as `POST /v1/triage` (spec 007 FR-027, D-G8); `TriageResultOut` carries `strategy` and `similar_incident_ids`.
  - Errors map as follows: pydantic → 400 `invalid_json`/`reserved_field`/`invalid_payload`; `ValidationError` → 422; `IncidentNotFoundError` → 404 `incident_not_found`; `IncidentIdConflictError` → 409 `incident_id_conflict`; 405 → `method_not_allowed`; anything else → 500 `internal_error`. All use the common envelope.
  - Reserved fields depend on the route: `incident_id` on `POST /v1/triage`; `severity`/`component`/`recommended_team`/`action`/`duplicate_group_key` on `POST /api/v1/incidents`.
  - Log lines carry only ids, counts, duration and status code, never titles or `raw_text`.
  - `GET /v1/health` is liveness (`LivenessResponse`, never touches the store). `GET /health` (`HealthResponse`) calls `service.check_health()` per request and returns `200 {"status":"ok","database":"connected"}` or `503 {"status":"error","database":"unavailable"}`, outside the common error envelope. Its log records only state changes per `create_app` instance (first result, every failure, each recovery).
- `src/adapters/inbound/cli.py` — `create_cli(service_factory)` builds a Typer app with five subcommands: `triage` (one report per call in this cut), `summary`, `create`, `sla` and `health` (catches `StoreUnavailableError` → `unavailable` body on stdout, `error [database_unavailable]: …` on stderr, exit `4`). `_build_service` turns factory or config failures into exit `4`. The duplicate warning (`AVISO: …`) is a result, so it goes to stdout.
- `src/adapters/inbound/mcp_server.py` — `create_mcp_server(service_factory)` builds an `MCPServer` (official SDK v2) with five `@mcp.tool()`s, one per service method:
  - Each tool returns the same projection as the CLI's `--format json`. Annotate tools `-> dict[str, Any]`: `typing.Dict[...]` makes the SDK wrap structured output in `{"result": …}`, and bare `dict` disables it.
    The only addition is `untrusted_content_warning`, at the root of the summary and in each `search_similar_incidents` match. `_mark_untrusted` adds it in this channel; don't move it to the shared projections.
  - Read-only mode raises the private `_McpReadonlyError(PermissionError)`, translated to `ToolError` with `from exc`: the SDK hides the message of any other exception, and the chain keeps the `PermissionError` for in-process callers.
  - Service exceptions become `ToolError("error [<code>] <field>: <message>")` in `_invoke` (`database_unavailable` for `StoreUnavailableError`, type name only for anything else).
  - stdout is the JSON-RPC channel: never `print`. Logs go through `logging` (the SDK sends them to stderr) with tool, outcome and duration only.
  - Tool docstrings are the description the LLM client sees: keep the `Funcionamiento y efectos` / `Args` / `Returns` / `Errors` sections (asserted by spec 005 E11 in `tests/test_spec_005_mcp_channel.py`).
  - The service is built once per process, so with `sqlite:///:memory:` a `create_incident` is visible to a later call. A bad `DATABASE_URL` exits `4` with a stderr line naming only the scheme.
- `src/adapters/outbound/`:
  - `clock.py` — `SystemClock`, `FixedClock`.
  - `sqlite_repository.py` — `SQLiteIncidentRepository`:
    - Uses stdlib `sqlite3` with one connection plus a lock, and has an FK to `sla_policies`, which mirrors `SLA_POLICY_TABLE`.
    - Nine columns, including `recommended_team` and `duplicate_group_key` (H003).
    - Files created by H002 are migrated on open: `PRAGMA table_info` + constant `ALTER TABLE … ADD COLUMN`. The migration is additive and idempotent.
    - A partial covering index starts with `(component, status, …)` under `WHERE status <> 'RESOLVED'`. The partial index `idx_incidents_dup_key (duplicate_group_key, status)` is created after the migration.
    - The constants `SELECT_ACTIVE_SQL`/`SELECT_ACTIVE_BY_COMPONENT_SQL`/`SELECT_OPEN_DUPLICATES_SQL` use `INNER JOIN sla_policies`.
    - `add_incident` is a plain `INSERT`; a PK `IntegrityError` becomes `IncidentIdConflictError`. `close()` sits outside the port and releases the file on Windows.
  - `postgres_repository.py` — `PostgresIncidentRepository(database_url, *, seed_if_empty=())` (psycopg 3, ADR-004):
    - Lazy: the constructor opens no network. One main connection (`autocommit`, `dict_row`, `connect_timeout=2`, `tcp_user_timeout=2000`, `statement_timeout=2000`) behind a lock; it is discarded on failure and the next operation reconnects.
    - Same nine columns as SQLite, all text `COLLATE "C"`, instants as ISO 8601 text; same two partial indexes; constant SQL with `%s`; `ON CONFLICT DO UPDATE` for `save_incident`, plain `INSERT` for `add_incident` (`UniqueViolation` on `incidents_pkey` → `IncidentIdConflictError`).
    - One-time init per process in a transaction under `pg_advisory_xact_lock`: DDL, `sla_policies` upsert, seed only if `incidents` is empty (`ON CONFLICT DO NOTHING`).
    - `list_active_incidents` streams with `cursor.stream()` inside the lock. No psycopg type crosses the port: connection errors → `StoreUnavailableError` `from None`, other driver errors → generic `RuntimeError`/`ValueError` without the driver message.
    - `check_health()` probes over a short-lived bounded connection (`SELECT 1`, then init if missing) and never raises. `close()` and `vacuum_analyze()` sit outside the port.
  - `row_mapping.py` — instant format (`instant_to_text`/`text_to_instant`), column order (`incident_params`) and row → `Incident` builders shared by both engines (FR-012).
  - `id_generator.py` — `RandomHexIdGenerator.new_id()` → `INC-` + 8 uppercase hex digits (`secrets`).
  - `null_repository.py` — the H001 triage path and its tests.
  - `pgvector_semantic_store.py` — `PgVectorIncidentSemanticStore(dsn, embeddings=None, *, api_key, model)` (spec 006):
    - Lazy. One-time init under a session advisory lock: `CREATE EXTENSION IF NOT EXISTS vector` + **commit**, then `register_vector`, then `incident_embeddings` (`vector(768)`) and an HNSW `vector_cosine_ops` index.
    - Four constant search SQLs (`only_open` × exclude). The inner query orders by `<=>` so the index is used; the threshold compares the unrounded similarity.
    - Default provider: `GoogleGenerativeAIEmbeddings` (768 dims, task `SEMANTIC_SIMILARITY`), imported lazily. Every provider call is capped at 5 s in a thread pool. All failures become `SemanticSearchUnavailableError`.
  - `heuristic_duplicate_detector.py` — `HeuristicDuplicateDetector(repository)`: key-only `DuplicateDetectorPort` (spec 007 FR-008). It imports no LangGraph, so SQLite runs never load it.
  - `langgraph_duplicate_detector.py` — `LangGraphDuplicateDetector(repository, semantic_search, verifier=None, *, api_key, model, llm_timeout_seconds=10)` (spec 007):
    - The key duplicates are computed first and no node touches them. The graph is `retrieve_candidates` (`min_similarity=0.50`) → `route_after_retrieval` → `verify_duplicates` or `END` (`semantic_short_circuit`, 0 LLM calls) or `fallback_heuristic`.
    - The LLM (`ChatGoogleGenerativeAI.with_structured_output`, Pydantic imported lazily, D-G6) only filters `possible_duplicates`, intersected with the candidates. It never indexes.
    - Any failure → `semantic_search: "unavailable"`, `possible_duplicates: []`. `strategy` goes to the log only.
    - Prompt-injection defense (V2): `_verify_duplicates` passes sanitized title, text and candidates to any verifier, `_build_messages` wraps them in `<untrusted_…>` tags, and `enforce_dedup_security_guard` filters the returned ids. `possible_duplicates` publishes the original candidates. Both the short circuit and the verification call `record_trace_attributes` (`agent.*`, `guardrail.*`, `dedup.is_duplicate`).
    - Tests inject a fake verifier.
  - `agent_guardrails.py` — pure (stdlib + `SimilarIncidentMatch`): `inspect_and_sanitize_text` (accent- and zero-width-tolerant patterns, idempotent, returns benign text unchanged up to 4 000 chars), `wrap_untrusted_xml`, `sanitize_similar_matches` (flags `rag:<id>:<label>`) and `enforce_dedup_security_guard`.
    - An injected report blocks every id the model confirmed; a poisoned candidate blocks only itself. Don't widen the second rule: `SEC-DUP-BENIGN-01` retrieves a poisoned neighbour next to its real duplicate.
    - Known cost: the hardened prompt makes `gemini-3.5-flash-lite` reject golden case DEDUP-03 (`INC-1008`), a false negative (spec 007 FR-005). Re-run `evals.run_dedup_eval` after any prompt change; the model ignores `temperature`, so one run is not enough.
    - Adding a pattern requires `test_v2_benign_text_is_untouched` to stay green (and spec 013 E6).
    - Spec 013 adds `enforce_triage_security_floor(verdict_severity, verdict_component, verdict_rank, rules_severity, rules_component, rules_rank, report_patterns, rag_flags) -> TriageFloorDecision(accepted, severity, flags)`. It never imports `src.domain`: the agent passes the rules' decision and the `SEVERITY_ORDER` ranks. All three rules are evaluated and `guard:` flags accumulate in order (`severity_floor_raised` → `critical_component_override` → `report_injection_override`), after the `rag:` flags it receives; tests assert the exact tuple.
  - `langgraph_triage_agent.py` — `LangGraphTriageAgent(semantic_search, fallback, verdict_provider=None, *, api_key, model, llm_timeout_seconds=8, context_timeout_seconds=2, context_limit=3, min_similarity=0.45)` (spec 007 Parte II):
    - Graph compiled once: `retrieve_similar_incidents` (`only_open=False`, threaded ≤ 2 s; failure → empty context, never fallback) → `classify_with_llm` (one provider call, threaded ≤ 8 s) → `END`, or → `fallback_rules` (rules result unchanged except `strategy="heuristic_fallback"`, `similar_incident_ids=()`).
    - The verdict (`_TriageVerdict`, private Pydantic, D-G6) declares only `severity`/`component`/`impact_kind`/≤ 3 `notes`; anything missing, extra or unknown discards it whole. Team, action, key and analysis are derived in the domain; final severity is the most critical of verdict and rules (critical floor). Last analysis note: `Lectura semántica: …` (≤ 160 chars, ids and context text scrubbed). `similar_incident_ids` = ids of the context delivered to the model (≤ 3).
    - Prompt-injection defense (V1, spec 013): the provider receives `inspect_and_sanitize_text(raw_text)`, wrapped in one `<untrusted_incident_report>` after a `created_at:` line; each neighbour goes in its own `<untrusted_similar_incident>` (or `<untrusted_similar_incident_none/>`). Candidates whose title or snippet carry directives are **dropped** before the model (only their `rag:<id>:<label>` flags survive). Rules (`extract_signals`/`decide_severity`/`route_component`) read the **original** text; `enforce_triage_security_floor` rejects a verdict that changes a P0's component or, with directives in the report, lowers severity or changes a known component → `error=GuardrailOverride` → `fallback_rules`. The log line adds `guardrail=<labels and flags>|-`; both nodes call `record_trace_attributes` (`agent.*`, `guardrail.injection_detected`/`flags`/`retrieved_ids`, `triage.severity`). Test doubles with a fixed payments verdict must answer the rules' component for other P0s (FR-004).
    - Default provider `GeminiTriageVerdictProvider` (lazy `ChatGoogleGenerativeAI(...).with_structured_output`); empty `api_key` without an injected provider → always fallback. Tests inject `FakeVerdictProvider` (`tests/doubles.py`). Logger `incidentops.triage`: label, strategy, context count, duration and exception types only.
  - `observability.py` — `is_mlflow_tracing_enabled()`, `configure_mlflow_tracing(tracking_uri=None, experiment_name=None)` (idempotent, never raises, logs only the exception type in `incidentops.observability`) and `record_trace_attributes(attributes)` (active span or no-op; skips non-JSON values; ids, strategies, flags and counts only; called by the duplicate detector). Only module in `src/` that imports `mlflow`, always inside functions (D-G13). Both agents submit to their thread pools through `contextvars.copy_context().run`, so Gemini spans nest under the graph.
  - `semantic_duplicate_detector.py` — `SemanticDuplicateDetector(repository, semantic_search=None)` (spec 006; no longer composed by default, still used by spec 006 tests):
    - Order: key duplicates, then `get_incident` + `index_incident`, then `search_similar` excluding itself. It drops ids already in `duplicate_of` and caps the list at 5.
    - Any semantic failure becomes `"unavailable"`, logged with the exception type only.
  - `demo_incidents.py` — `INC-2001`…`INC-2008`; group key and team derived from each title via `classify_incident` (only `INC-2001` gets `payment-availability`). `classified_demo_incidents()` is the seed for both engines.
  - `factory.py` — `create_repository(DATABASE_URL)`; since spec 007 also `create_configured_repository` (health + demo seed), `create_semantic_store`, `create_duplicate_detector`, `create_triage_classifier` (agent only with a semantic store and a key; imported lazily) and `create_incident_service(now=None, id_generator=None, *, require_health=True)`, which reads the environment (deviation D-G5); `src/main.py` delegates to them. The `postgresql://` branch imports psycopg lazily (SQLite CLI runs never load the driver) and validates the URL offline with `conninfo_to_dict`.
- `src/main.py` — composition root: `build_repository(database_url=None, *, require_health=True)` (health check → `StoreUnavailableError`, demo seed for in-memory stores), `build_service(now=None, repository=None, id_generator=None, *, require_health=True)` (defaults to `RandomHexIdGenerator`), `cli`, a lazy `app` built with `require_health=False` (module `__getattr__`, so CLI runs never import FastAPI), and `mcp_server()` (same degraded startup; imports the MCP adapter lazily).
- Legacy bridges in `src/` (`models.py`, `sla_calculator.py`, `triage_rules.py`, `working_time_calculator.py`, `holidays.py`) only re-export from `src/domain/`. `src/sla_calculator.py` keeps `_run_demo()`; `src/triage_rules.py` keeps `load_reports` and `_run_triage_audit` (they need `json`/`pathlib`). Bridges disappear in a later milestone with its own ADR — never add rules there.
- `src/incident_repository.py` — benchmark harness only (spec 002 SC-001, spec 004 SC-005). It composes `SQLiteIncidentRepository` (or `create_repository(--database-url)`) + `IncidentService` + `FixedClock`, seeds synthetic incidents via `save_incident`, runs `vacuum_analyze()` on PostgreSQL, and prints the average and p95 with and without a filter. It contains no SQL; persistence lives in `src/adapters/outbound/`.
- Runtime files: `Dockerfile` (`python:3.12-slim`, `uv` 0.13.8, `uv sync --frozen --no-dev --no-install-project`, non-root `appuser` UID/GID 10001 without home or shell, code owned by root, `uvicorn … --host 0.0.0.0`), `.dockerignore`, `docker-compose.yml` (`db` with `initdb --locale=C`, `pgdata` volume, `pg_isready`, image `pgvector/pgvector:pg16`, published on loopback `${DB_HOST_PORT:-5433}` so the local MCP server can share it; `api` with `service_healthy`, a Python `/health` healthcheck, loopback-only publish, `cap_drop: [ALL]` and `no-new-privileges:true`; `db-test` under profile `test`, same image). Docker tests give each isolated project free `API_HOST_PORT`/`DB_HOST_PORT`, so they coexist with a running runtime.
- `evals/` (spec 008, outside `src/` and its Ruff boundaries) — `seed_corpus.py`: `EVAL_DATABASE_URL` guard (`postgresql://`, `dbname` ending in `_eval`, case-sensitive, never equal to `DATABASE_URL` by string or `(host, port, dbname)`; never falls back to `DATABASE_URL`), `reset_eval_tables` (re-checks the guard, constant `TRUNCATE` of `incidents`/`incident_embeddings` only if they exist, keeps `sla_policies`), `load_eval_corpus` (frozen metadata of 8 canonical ids; `INC-1006`/`INC-1008` validated but excluded as duplicate queries; `eval_fixture_invalid` otherwise), `seed_eval_corpus` (injectable: `save_incident` upsert, then `index_incident`) and `prepare_eval_environment` (health probe **before** reset, so the demo `INC-2001…2008` seeded on init is wiped). `load_seed_corpus` is an alias of `load_eval_corpus` (spec 011). Errors are `EvalSeedError(code, message, field)` (also a `ValueError` since spec 011), printed as `error [code] field: message`, never with the URL or key.
- `evals/` as a whole is governed by constitution Principle VII (4.1.0) / `docs/constitution.md` Art. 3.8: isolated `eval` profile, dual scorers + judge, offline tests, periodic human audit of the judge.
- `evals/inspect_eval.py` (spec 010) — read-only MLflow inspector: `load_experiment_report` (I/O), pure `select_latest_runs`/`latest_metrics`/`is_evaluation_trace`/`case_from_trace` and pure `render_experiment_markdown(experiment_name, runs)`; own `InspectEvalError` (same `[code] field: message` format as `EvalSeedError`, which it can't import without psycopg). Redefines `EXPERIMENT_NAME`/`DEFAULT_TRACKING_URI`/`TRACKING_URI_ENV`; E12 asserts they match `run_dedup_eval`.
- `src/context_audit.py` — AST-based LSP emulation plus `tiktoken` token counting (scans `src/` recursively).

## Gotchas

- Pending in spec 001 (second cut): 413/415 errors and size limits on `POST /v1/triage`, CLI `--file`/repeatable `--raw-text`/`audit`/`--format output`/`--explain`, scenarios E5–E9 and E11–E12. (The port, the null repository and the 405 envelope landed with H002.)
- Ruff config is hierarchical: the closest `ruff.toml` wins. Each layer file must keep `extend = ".../pyproject.toml"`, and a child `banned-api` table replaces the parent's instead of merging with it. `ruff check --config <file>` or `--isolated` turns off the hierarchy, and with it the boundary checks, so always run plain `uv run ruff check src/`.
- The venv runs CPython **3.10.0**, whose `dataclass(slots=True)` breaks pytest 9.2 (`AttributeError: _str_cache`); that's why dev deps pin `pytest<9.2`. Drop the cap after moving to a newer 3.10.x+.
- ADR-002 mentions `src/colombian_calendar.py`; it doesn't exist. Working-day logic lives in `src/domain/working_time_calculator.py`.
- The old full-scan/N+1 `IncidentRepository` is gone. Don't reintroduce SQL in `src/incident_repository.py` or per-row queries to `sla_policies`. The benchmark's 1 s target is checked by the harness, not by pytest, apart from one coarse per-channel SC-001 test.
- README's `cd week-1/starter-project` is stale; this directory is the project root.
- ADR-001/002 forbid ORMs, pandas and calendar libraries; ADR-004 adds PostgreSQL via `psycopg[binary]` only (no ORM, no SQLAlchemy Core, no pool without its own ADR). Keep DB access on hand-written, parameterized SQL (`?` in SQLite, `%s` in PostgreSQL). Frameworks stay confined to `src/adapters/inbound/` and `tests/` (Art. 3.3); `psycopg` to `src/adapters/outbound/` and `tests/` (Ruff TID251 + AST test).
- Schema changes must be made in **both** adapters and verified with `pytest -m postgres` (conformance C1–C11 and byte-for-byte parity E11); a skipped postgres run does not count as green (constitution 3.6).
- After the DB restarts, the API's main PostgreSQL connection is stale: the first business request may return `500` before the adapter reconnects; `/health` recovers on its own because it probes over a fresh connection.
- "Active" means every status except `RESOLVED` (`OPEN`, `IN_PROGRESS`, `ESCALATION_REQUIRED`) since the Art. 1.10 amendment (ADR-005, constitution 2.0.0). ADR-005 also replaces ADR-001's index predicate with `WHERE status <> 'RESOLVED'`.
- Naive datetimes are interpreted as Bogotá local time; `IncidentService` normalizes every `created_at` with `to_bogota` so naive and aware values never mix.
- With the default `sqlite:///:memory:`, every CLI invocation is a new process with a fresh demo store: `create` succeeds but a later `sla` call can't see it. To chain `create` → `sla` from the terminal, set `DATABASE_URL=sqlite:///<file>`.
- Save-then-find (spec 003 research §R5) is what makes two concurrent creations see each other. Residual risk: if the duplicate lookup fails after `add_incident`, the incident is stored complete but the client gets `500` without its id. A retry with the same `incident_id` returns `409`, which confirms it exists.
- Duplicates are matched by `duplicate_group_key` only: no time window, recurrence markers don't block it, `RESOLVED` incidents never appear in `duplicate_of`, and a report with no key is never a duplicate.
- Without `created_at`, every report in a batch gets the same clock instant, so two outages of the same component merge unless the text carries a recurrence marker (spec 001 §1.1).
- `data/sample_incidents.json` (`INC-1001`…`INC-1010`) is the fixture behind the triage audit, the E4 test and `CONTEXT_LOG.md`; changing it changes expected classifications.
- `CONTEXT_LOG.md` is a graded academic deliverable (prompt/context log). Don't rewrite or "clean up" its prose unless explicitly asked.
