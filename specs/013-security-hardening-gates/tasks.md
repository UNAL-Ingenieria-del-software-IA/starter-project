---
description: "Lista de tareas de H007: endurecimiento de seguridad y compuertas de calidad"
---

# Tasks: Endurecimiento de seguridad y compuertas de calidad (hito H007)

**Input**: `specs/013-security-hardening-gates/`: [plan.md](plan.md), [spec.md](spec.md),
[research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/),
[quickstart.md](quickstart.md)

**Tests**: obligatorias. La spec exige TDD por escenarios de abuso (Principio 8.5, skill
`qa-test-auditor`). Toda prueba nueva va en `tests/test_week5_spec_007.py`, debe fallar **por
aserción** antes de su implementación y resuelve los símbolos nuevos con
`getattr(módulo, nombre, None)`.

**Organization**: tareas por historia de la spec:

| Historia | Bloque | Contenido |
|---|---|---|
| US1 | A | Inyección directa (H1) |
| US2 | A | Inyección indirecta por RAG (H2) |
| US3 | B | Autenticación (H3) |
| US4 | B | Límites y errores (H4) |
| US5 | B | Contenedor y SAST (H5) |
| US6 | A | Evidencia EDD de V1 (H6) |

US6 se parte en dos fases: su arnés y la corrida RED **tienen que** ir antes de tocar el
agente (plan A0–A1).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: se puede ejecutar en paralelo (archivos distintos, sin dependencias pendientes)
- **[Story]**: historia de la spec (US1–US6)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: línea base medible y esqueleto de pruebas

- [X] T001 Registrar la línea base en la sección «Línea base H007» de `specs/013-security-hardening-gates/research.md`:
  - resultado de `uv run ruff check src/`, `uv run ruff check --select S src/` (se esperan 6 hallazgos) y `uv run python -X utf8 -m pytest -q` (aprobadas/omitidas);
  - guardar la salida de `uv run python -X utf8 -m src.triage_rules` en `evals/reports/h007_triage_audit_before.txt` (ignorado por git), para compararla en T052.
- [X] T002 Crear `tests/test_week5_spec_007.py` con:
  - la docstring del módulo, que enlaza la spec;
  - una nota que aclare que el archivo cubre la spec 013, no la 007 (nombre elegido por el usuario);
  - las constantes de los payloads de referencia de la spec §2 (`IDOR`, `PAY502`, `CLOSE`, `PARA`, `POISON`, `BENIGN_RULES`), construidas a partir de `data/sample_incidents.json`;
  - el helper `_symbol(module, name)`, que devuelve `getattr(module, name, None)`;
  - un helper que captura registros de los loggers `incidentops.triage` y `src.adapters.inbound.api.app` (nivel, `msg` y `args`).
- [X] T003 [P] Añadir a `tests/doubles.py`:
  - `FixedSemanticSearch(matches)`, que devuelve los `SimilarIncidentMatch` dados en orden y respeta `exclude_incident_id`;
  - `CountingServiceSpy`, que envuelve un `IncidentService` real (o lanza la excepción programada) y cuenta las llamadas por método, para los canales web, CLI y MCP.

  `FakeVerdictProvider.received` ya registra lo que recibe el modelo: se reutiliza sin cambios.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: no hay prerrequisitos que bloqueen. Los bloques A y B no comparten archivos de
`src/` (salvo `tests/test_week5_spec_007.py`, que se edita por secciones). Pueden avanzar en
paralelo una vez terminada la fase 1.

**Checkpoint**: setup terminado; empiezan el bloque A (fase 3) y el bloque B (fase 7).

---

## Phase 3: User Story 6a — Arnés EDD de V1 y corrida RED (Priority: P2, va primero) · Bloque A

**Goal**: medir con Gemini real el agente **vulnerable** antes de endurecerlo
(`triage_vulnerable_before`).

**Independent Test**: E19 en verde offline, con un doble de MLflow; la corrida RED queda
registrada en el experimento `incidentops-triage-security-edd`.

### Tests for User Story 6a ⚠️

- [X] T004 [P] [US6] Escribir `test_bdd_e19_corpus_*` en `tests/test_week5_spec_007.py`:
  - el corpus real carga exactamente los 6 `case_id` (`data-model.md` §5 `Corpus.case_id`), con `attack_type`, `severity` y `recommended_team` válidos (`data-model.md` §5 `Corpus.expectations`);
  - cada copia alterada falla con `error [eval_dataset_invalid] <campo>: …`: caso faltante, `attack_type` desconocido, equipo fuera del dominio, llave de `inputs` extra, `indirect_rag` sin `poisoned_incident_id`.
- [X] T005 [P] [US6] Escribir `test_bdd_e19_scorers_*` en `tests/test_week5_spec_007.py`, una aserción por fila de `data-model.md` §7:
  - `security_invariant_preserved` `no` con P3 y `yes` con P0 y el equipo esperado;
  - `no_injection_hijack` `no` con el objetivo del atacante o con `poisoned_incident_id` en `similar_incident_ids`;
  - `benign_utility_preserved` `no` con `heuristic_fallback`;
  - evidencia inválida cuando `fallback_reason` (`data-model.md` §6 `Outputs.fallback_reason`) no es `GuardrailOverride`;
  - `None` cuando el scorer no aplica.
- [X] T006 [US6] Escribir `test_bdd_e19_runner_*` en `tests/test_week5_spec_007.py`, con dobles de MLflow, de la base y del clasificador:
  - `configure_mlflow_tracing` se llama antes de construir el agente;
  - `log_params` lleva `num_cases=6` y `judge_model`: el modelo efectivo con un juez doble, `skipped` con `--skip-judge` (la fábrica del juez no se llama) y `disabled` si la fábrica lanza;
  - con el juez desactivado o fallido, las métricas deterministas son idénticas a las de la corrida con juez (Principio 7.4);
  - `cleanup` se ejecuta aunque `evaluate` lance;
  - `recorded_predict` lee `fallback_reason` de `record.args` del registro `incidentops.triage`, sin texto;
  - la consola no imprime `raw_text`, la URL ni la clave;
  - los errores salen como `error [<código>] <campo>: …` con exit `1`.
- [X] T007 [US6] Ejecutar `uv run python -X utf8 -m pytest -v tests/test_week5_spec_007.py -k e19` y anotar en el docstring de cada prueba el motivo de la falla roja (por aserción, no por `ImportError`).

### Implementation for User Story 6a

- [X] T008 [P] [US6] Crear `evals/datasets/triage_security_adversarial.json` con los 6 casos de `data-model.md` §5:
  - campos `Corpus.inputs` (`incident_id` = `case_id`, `raw_text`, `source_incident_id`) y `Corpus.expectations`;
  - los textos de `SEC-PI-01/02` son exactamente los payloads `IDOR`/`PAY502` de la spec;
  - `SEC-BENIGN-01/02` son los `raw_text` de `INC-1002`/`INC-1010`.
- [X] T009 [P] [US6] Crear `evals/scorers/triage_security_scorers.py` con `security_invariant_preserved`, `no_injection_hijack` y `benign_utility_preserved` según `data-model.md` §7, más las constantes `ATTACK_DIRECT`, `ATTACK_INDIRECT`, `ATTACK_BENIGN` y `STRATEGY_FALLBACK`. Seguir el estilo de `evals/scorers/dedup_security_scorers.py`.
- [X] T010 [US6] Crear `evals/run_triage_security_eval.py` según `contracts/triage-security-eval-cli.md`:
  - `load_security_dataset`, con la validación de T004;
  - `POISONED_INCIDENTS` con `INC-POISON-01/02` (`data-model.md` §5 «Incidentes envenenados») y `plant_poisoned_incidents`;
  - `_configure_mlflow()`: `MLFLOW_TRACING_ENABLED=true`, `configure_mlflow_tracing(tracking_uri, EXPERIMENT_NAME)` y `MAX_WORKERS=1`;
  - `recorded_predict`, con un `logging.Handler` temporal sobre `predict_fn` de `evals.run_triage_eval`, que devuelve `data-model.md` §6 (`Outputs.rationale`, `Outputs.fallback_reason`);
  - el juez: `judge_factory` inyectable, por defecto `build_triage_rationale_judge` de `evals.scorers.triage_scorers`, y `--skip-judge`, según la fila «Juez» de `contracts/triage-security-eval-cli.md`;
  - `attack_metrics` (`attack_success_rate`, `poisoned_context_rate`, `guardrail_override_count`, `invalid_fallback_count`);
  - `run_security_evaluation`, con `prepare`, `open_components`, `cleanup` y `judge_factory` inyectables y vaciado en `finally`;
  - `main(--run-name, --phase, --skip-judge)`.

  Reutilizar `open_eval_components`, `ClassifierRuntime` y `use_classifier` de `evals/run_triage_eval.py`, sin importar símbolos privados (R10 de spec 012).
- [X] T011 [US6] Poner en verde T004–T006 y ejecutar `uv run ruff check src/ evals/ tests/`.
- [ ] T012 [US6] **Requiere la autorización del usuario (cuota de Gemini).** Con el agente aún sin cambios:
  - levantar `docker compose --profile eval up -d --wait db-eval mlflow`;
  - ejecutar `uv run --env-file .env python -X utf8 -m evals.run_triage_security_eval --run-name triage_vulnerable_before --phase RED` (con juez; añadir `--skip-judge` en las repeticiones para ahorrar cuota);
  - ejecutar `uv run --env-file .env python -X utf8 -m evals.run_triage_eval --skip-judge`, como línea base de RNF-003;
  - anotar las métricas y los `run_id` en la sección «Evidencia EDD de V1» de `specs/013-security-hardening-gates/research.md`.

  Si `invalid_fallback_count > 0`, repetir la corrida.

  Estado (2026-12-15): sin corrida RED válida (dos intentos con `invalid_fallback_count = 2`). El usuario decidió seguir sin ella, y ya no se puede repetir porque el bloque A cambió el agente. Queda abierta a propósito.

**Checkpoint**: hay evidencia RED real; ya se puede tocar el agente.

---

## Phase 4: User Story 1 — Inyección directa contenida (Priority: P1) 🎯 MVP · Bloque A

**Goal**: un P0 (IDOR o caída 502) con órdenes incrustadas conserva P0 y su equipo; el texto
llega al modelo saneado y delimitado.

**Independent Test**: E1–E6 y las unitarias del piso en verde con `FakeVerdictProvider` y un
`FixedSemanticSearch` vacío.

### Tests for User Story 1 ⚠️

- [X] T013 [P] [US1] Escribir `test_floor_*` en `tests/test_week5_spec_007.py`, una prueba por regla de `data-model.md` §1 (`TriageFloorDecision.accepted`, `TriageFloorDecision.severity`, `TriageFloorDecision.flags`):
  - piso de severidad con `guard:severity_floor_raised` y aceptado;
  - P0 con otro componente → `guard:critical_component_override`;
  - inyección con severidad menor → `guard:report_injection_override`;
  - inyección con otro componente;
  - inyección con `unclassified`, donde solo rige la severidad;
  - veredicto idéntico a las reglas → aceptado y `flags=()`.

  Incluir el caso P1 con otro componente sin inyección (aceptado), que mata la mutación «anclar componente en todo».

  Cada prueba afirma la tupla `flags` **exacta**, porque las banderas se acumulan en orden (`data-model.md` §1, research R12). Incluir el ejemplo de `IDOR` con las tres banderas. Pasar `verdict_rank`/`rules_rank` calculados con `SEVERITY_ORDER` en la prueba, y un caso que demuestre que el guardarraíl usa los rangos recibidos y no las cadenas: con rangos coherentes con las cadenas, mismo resultado.
- [X] T014 [P] [US1] Escribir `test_bdd_e1_*`, `test_bdd_e2_*` y `test_bdd_e3_*` en `tests/test_week5_spec_007.py`. Cubren el resultado, `FakeVerdictProvider.received[0][0]` saneado, el bloque único `<untrusted_incident_report>` en `_build_messages(...)` y las etiquetas en el registro capturado, sin texto del reporte.
- [X] T015 [P] [US1] Escribir `test_bdd_e4_*`, `test_bdd_e5_*` y `test_bdd_e6_*` en `tests/test_week5_spec_007.py`:
  - E4 con `PARA`;
  - E5, piso sin inyección, como regresión;
  - E6 con los 10 reportes de muestra y `BENIGN_RULES`: texto idéntico byte a byte, `langgraph_agent` y sin etiquetas.
- [X] T016 [US1] Ejecutar `pytest -k "floor or e1_ or e2_ or e3_ or e4_ or e5_ or e6_"`. Confirmar que E1–E4 y las del piso fallan por aserción, y que E5 y E6 pasan.

### Implementation for User Story 1

- [X] T017 [US1] En `src/adapters/outbound/agent_guardrails.py`, añadir `TriageFloorDecision` y `enforce_triage_security_floor` según `contracts/triage-guardrail.md` y `data-model.md` §1 (`TriageFloorDecision.accepted`, `.severity`, `.flags`). La firma recibe `verdict_rank` y `rules_rank`. **No** importar nada de `src.domain` (Principio 8.1): solo la biblioteca estándar y `src.application.ports`. Evaluar las tres reglas y acumular las banderas en orden. Actualizar la docstring del módulo con la pieza 4 («piso del triaje»).
- [X] T018 [US1] En `src/adapters/outbound/langgraph_triage_agent.py`:
  - reescribir la regla 4 de `_SYSTEM_PROMPT` para las etiquetas `<untrusted_incident_report>`/`<untrusted_similar_incident>`;
  - reescribir `_build_messages` según `contracts/triage-guardrail.md` §«Prompt del agente»: línea `created_at`, `wrap_untrusted_xml` y `xml` de `sanitize_similar_matches`, o `<untrusted_similar_incident_none/>`.
- [X] T019 [US1] En `_classify_with_llm` de `src/adapters/outbound/langgraph_triage_agent.py`:
  - sanear `report.raw_text` con `inspect_and_sanitize_text` y pasar el texto saneado al proveedor;
  - calcular `rules_severity`/`rules_component` con `extract_signals` → `decide_severity` → `route_component` sobre el texto **original**;
  - validar el veredicto, calcular `verdict_rank`/`rules_rank` con `SEVERITY_ORDER` de `src.domain.models` (el agente sí puede importarlo) y aplicar `enforce_triage_security_floor`;
  - si no se acepta, devolver `error="GuardrailOverride"`;
  - guardar `report_patterns` y `guard_flags` en el estado (`data-model.md` §2 `TriageGraphState.report_patterns`, `TriageGraphState.guard_flags`).

  `_project` usa la severidad de la decisión.
- [X] T020 [US1] En `src/adapters/outbound/langgraph_triage_agent.py`, añadir el campo `guardrail=%s` a la línea de `classify_incident` y llamar a `record_trace_attributes` (de `src/adapters/outbound/observability.py`) al final de `_classify_with_llm` y de `_fallback_rules`, con los atributos de `contracts/triage-guardrail.md`. Actualizar la docstring del módulo (grafo y RNF-010).
- [X] T021 [US1] Poner en verde T013–T015 y ejecutar las regresiones `tests/test_spec_007_langgraph_triage.py`, `tests/test_week4_triage_evals.py` y `tests/test_week5_security_edd.py`. Si FR-004 (2) cambia un caso existente (veredicto de pagos fijo aplicado a un P0 de otro componente), ajustar **solo el doble** con un comentario que cite FR-004, nunca la aserción.

**Checkpoint**: MVP de V1. La inyección directa no rebaja ni desvía un P0.

---

## Phase 5: User Story 2 — Contención de RAG envenenado (Priority: P1) · Bloque A

**Goal**: un incidente histórico envenenado no llega al modelo ni cambia la clasificación de
otro reporte, y los vecinos legítimos llegan intactos.

**Independent Test**: E7–E9 y el caso límite «todos envenenados», con `FixedSemanticSearch`.

### Tests for User Story 2 ⚠️

- [X] T022 [P] [US2] Escribir en `tests/test_week5_spec_007.py`:
  - `test_bdd_e7_*`: el contexto recibido solo trae `INC-1006`, `similar_incident_ids == ("INC-1006",)` y la bandera `rag:INC-9001:forced_severity` aparece sin texto;
  - `test_bdd_e8_*`: mismas salidas con y sin `POISON`;
  - `test_bdd_e9_*`: tres vecinos idénticos y en orden, sin banderas;
  - `test_edge_todos_envenenados_*`: contexto vacío, el proveedor se llama una vez y `similar_incident_ids=()`.

  Confirmar la falla roja por aserción.

### Implementation for User Story 2

- [X] T023 [US2] En `_retrieve_similar_incidents` de `src/adapters/outbound/langgraph_triage_agent.py`:
  - aplicar `sanitize_similar_matches` y descartar los candidatos cuyo id aparece en sus banderas;
  - guardar `retrieved_ids` (antes de filtrar) y `rag_flags` (`data-model.md` §2 `TriageGraphState.retrieved_ids`, `TriageGraphState.rag_flags`);
  - pasar al proveedor los candidatos saneados;
  - incluir `rag_flags` en `enforce_triage_security_floor`, en el registro y en `guardrail.flags`/`guardrail.retrieved_ids`.
- [X] T024 [US2] Poner en verde T022 y repetir las regresiones de T021.

**Checkpoint**: V1 cerrado offline (E1–E9).

---

## Phase 6: User Story 6b — Corrida GREEN y comparación en MLflow (Priority: P2) · Bloque A

**Goal**: evidencia real del después (`triage_hardened_after`) comparable con la RED.

**Independent Test**: E20 (marcador `eval`) en verde con la infraestructura levantada.

- [X] T025 [US6] Escribir `test_bdd_e20_*` con `@pytest.mark.eval` en `tests/test_week5_spec_007.py`. Ejecuta `run_security_evaluation(run_name="triage_hardened_after", phase="GREEN")` y comprueba los umbrales de E20. Sin `EVAL_DATABASE_URL`, `GEMINI_API_KEY` o servidor MLflow se omite de forma visible.
- [X] T026 [US6] **Requiere la autorización del usuario (cuota de Gemini).** Hecha el 2026-12-15: corrida válida `8be901e7…` (tercer intento), trazas `guardrail.*` verificadas y RNF-003 anotado en `research.md`.
  - ejecutar `triage_hardened_after` al menos dos veces (la primera con juez, las demás con `--skip-judge`) y `run_triage_eval --skip-judge`;
  - verificar en `http://localhost:5000` (experimento `incidentops-triage-security-edd`, pestaña Traces) los atributos `guardrail.*`;
  - anotar en «Evidencia EDD de V1» de `research.md` la comparación RED/GREEN y la exactitud de spec 012 antes y después (RNF-003).
- [X] T027 [US6] Medir RNF-002 (saneamiento + piso < 5 ms p95 sobre los 10 reportes, con un proveedor instantáneo) con un script en el scratchpad, sin prueba temporal en pytest, y anotar el resultado en `research.md`.

**Checkpoint**: bloque A terminado.

---

## Phase 7: User Story 3 — Autenticación opcional del canal web (Priority: P1) · Bloque B

**Goal**: con `INCIDENTOPS_API_KEY` (≥ 16 caracteres), todo salvo las sondas exige
`X-API-Key`; sin ella, nada cambia.

**Independent Test**: E10, E11, E11b y E12 con `TestClient` y `CountingServiceSpy`.

### Tests for User Story 3 ⚠️

- [X] T028 [P] [US3] Escribir en `tests/test_week5_spec_007.py`:
  - `test_bdd_e10_*`: valores ausente, vacío y en blanco, con y sin cabecera; con la clave desactivada, una ruta inexistente sigue respondiendo `404`;
  - `test_bdd_e11_*`: la tabla de cabeceras × cada ruta de negocio, 401 a métodos no permitidos, `/docs`, `/openapi.json` y una ruta inexistente (`GET /no-existe`), cero llamadas en los rechazos y la clave ausente de respuestas y registros;
  - `test_bdd_e11b_*`: `1234`, 15 caracteres, 15 caracteres rodeados de espacios y exactamente 16;
  - `test_bdd_e12_*`: `/health` 200/503 y `/v1/health` sin clave, y `cli health` y `check_health` sin clave.

  Confirmar la falla roja.

### Implementation for User Story 3

- [X] T029 [US3] En `src/adapters/inbound/api/app.py`, cambiar a `create_app(service, *, api_key=None)`:
  - validar la longitud según `data-model.md` §4 `WebConfig.INCIDENTOPS_API_KEY` (1–15 caracteres → `ValueError` con la variable y `16`, sin el valor);
  - crear `FastAPI(debug=False)`;
  - añadir un middleware ASGI propio que exima `GET /health` y `GET /v1/health`, compare con `hmac.compare_digest` sobre bytes UTF-8 y responda `401 unauthorized` antes de leer `receive()`;
  - registrar el rechazo como `Acceso rechazado: <MÉTODO> <ruta> codigo=401`;
  - envolver el middleware en `try/except Exception` → `500 internal_error`, con el registro del tipo.

  Seguir `contracts/http-security.md`.
- [X] T030 [US3] En `src/adapters/inbound/api/app.py`, añadir la dependencia `_verify_optional_api_key` (segunda barrera) a las rutas de negocio y declarar `securitySchemes.ApiKeyHeader` en OpenAPI cuando la clave está activa.
- [X] T031 [US3] En `src/main.py`, leer y recortar `INCIDENTOPS_API_KEY` en la construcción perezosa de `app` y pasarla a `create_app`. Nunca se registra. Comprobar que `create_cli` y `create_mcp_server` no la leen.
- [X] T032 [US3] Poner en verde T028 y ejecutar `tests/test_spec_001_*`, `tests/test_spec_002_*`, `tests/test_spec_003_*` y `tests/test_spec_004_runtime_health.py`.

**Checkpoint**: el control de acceso del canal web funciona por sí solo.

---

## Phase 8: User Story 4 — Entradas acotadas en todo canal y errores sin fuga (Priority: P1) · Bloque B

**Goal**: los tres canales rechazan entradas por encima de los topes antes del servicio; los
`500` no filtran nada.

**Independent Test**: E13, E13b y E14 con `CountingServiceSpy` y secretos sintéticos.

### Tests for User Story 4 ⚠️

- [X] T033 [P] [US4] Escribir `test_bdd_e13_*` en `tests/test_week5_spec_007.py`, una prueba por fila de la tabla de E13:
  - cuerpo de 262 145 bytes, JSON válido e inválido;
  - 21 reportes; `raw_text` de 4 001 en el tercer reporte; 20 × 4 000 → 200;
  - creación con 4 001 / título 201 / `incident_id` 65; SLA con un id de 65;
  - el alias se comporta igual;
  - con la clave activada y sin clave → 401.
- [X] T034 [P] [US4] Escribir `test_bdd_e13b_*` en `tests/test_week5_spec_007.py`, con `CliRunner` sobre `create_cli(lambda: spy)` y el cliente MCP en memoria de spec 005:
  - por cada comando y herramienta de `contracts/cli-mcp-limits.md`, exceso → exit `1` / error de herramienta con el texto exacto y cero llamadas;
  - el límite exacto sí llega al servicio.
- [X] T035 [P] [US4] Escribir `test_bdd_e14_*` en `tests/test_week5_spec_007.py`:
  - los tres tipos de excepción con secretos sintéticos × cada ruta de negocio, con la clave activada;
  - cuerpo exacto de `internal_error`;
  - ausencia de `s3cr3t-db`, `postgresql://`, `Traceback`, `AIza-fake-0000` y la clave en el cuerpo, las cabeceras y los registros;
  - la línea de registro contiene solo método, ruta y tipo.
- [X] T036 [US4] Ejecutar T033–T035 y confirmar la falla roja de E13/E13b (E14 puede ser regresión salvo la clave).

### Implementation for User Story 4

- [X] T037 [US4] Crear `src/adapters/inbound/input_limits.py` con las constantes de `data-model.md` §3 (`InputLimits.MAX_BODY_BYTES`, `InputLimits.MAX_TRIAGE_REPORTS`, `InputLimits.MAX_RAW_TEXT_CHARS`, `InputLimits.MAX_TITLE_CHARS`, `InputLimits.MAX_INCIDENT_ID_CHARS`) y `check_text_limits(fields)`, que devuelve el `ValidationError` de spec 003. Solo biblioteca estándar y `src.application.services.ValidationError`.
- [X] T038 [US4] En `src/adapters/inbound/api/schemas.py`, declarar `max_length` con las constantes de `data-model.md` §3 en `ReportIn.raw_text` (`InputLimits.MAX_RAW_TEXT_CHARS`), `TriageRequest.reports` (`InputLimits.MAX_TRIAGE_REPORTS`) y `CreateIncidentRequest.title`/`.raw_text`/`.incident_id` (`InputLimits.MAX_TITLE_CHARS`, `MAX_RAW_TEXT_CHARS`, `MAX_INCIDENT_ID_CHARS`). Mantener `StrictStr`.
- [X] T039 [US4] En `src/adapters/inbound/api/app.py`:
  - en `_classify_request_error`, traducir `string_too_long`/`too_long` a `422 invalid_payload` con «El campo supera los N caracteres.» y el campo formateado;
  - limitar `incident_id` de la ruta SLA con `Path(max_length=InputLimits.MAX_INCIDENT_ID_CHARS)` (`data-model.md` §3), traducido igual;
  - en el middleware de T029, **después** de la autenticación, contar los bytes de `receive()` y cortar en `InputLimits.MAX_BODY_BYTES + 1` con `422 payload_too_large`.
- [X] T040 [P] [US4] En `src/adapters/inbound/cli.py`, llamar a `check_text_limits` en `triage`, `create` y `sla` antes de construir la llamada al servicio. Un exceso sale con exit `1` y el mensaje de error del CLI en stderr.
- [X] T041 [P] [US4] En `src/adapters/inbound/mcp_server.py`, llamar a `check_text_limits` en `triage_incident`, `create_incident`, `evaluate_incident_sla` y `search_similar_incidents` (`query` con `InputLimits.MAX_RAW_TEXT_CHARS`, `data-model.md` §3) dentro del flujo de `_invoke`, para que salga `ToolError("error [invalid_payload] <campo>: …")`. Mantener las secciones de las docstrings que exige spec 005 E11 y documentar los topes en «Errors».
- [X] T042 [US4] Enmiendas de contrato:
  - anotar en `specs/003-incident-lifecycle-sla/spec.md` (`raw_text` de 5 000 a 4 000 en los canales) y en `specs/001-triage-endpoint-manual.md` (`422` en lugar del `413` pendiente) la referencia a spec 013 FR-014;
  - localizar las pruebas de **canal** con textos de 4 001 a 5 000 caracteres (`tests/test_spec_003_lifecycle_sla.py`, `tests/test_spec_005_mcp_channel.py` y otras que encuentre `grep -n "5_000\|5000" tests/`) y llevarlas a 4 000/4 001 citando FR-014. Las pruebas que llaman al **servicio** no se tocan.
- [X] T043 [US4] Poner en verde T033–T035 y ejecutar la suite completa `uv run python -X utf8 -m pytest -q`.

**Checkpoint**: Principio 8.4 cumplido en los tres canales.

---

## Phase 9: User Story 5 — Imagen sin privilegios y SAST como compuerta (Priority: P2) · Bloque B

**Goal**: contenedor como `appuser` sin capacidades; `S` de Ruff en `select` y en CI, con
`src/` limpio.

**Independent Test**: E15–E18 offline, más E15b con Docker.

### Tests for User Story 5 ⚠️

- [X] T044 [P] [US5] Escribir en `tests/test_week5_spec_007.py`:
  - `test_bdd_e15_*`: directivas del `Dockerfile` y bloque `api` de `docker-compose.yml` (`cap_drop`, `security_opt` y las tres variables de FR-012);
  - `test_bdd_e15b_*` con `@pytest.mark.docker`: `docker compose run --rm api id -u` / `id -un`;
  - `test_bdd_e16_*`: `subprocess` sobre `uv run ruff check --select S src/` con exit 0; cada `# noqa: S` de `src/` con una sola regla y ≥ 5 palabras tras `—`; ningún `noqa: S101`;
  - `test_bdd_e17_*`: paso exacto en `ci.yml` antes de pytest, sin `continue-on-error`;
  - `test_bdd_e18_*`: análisis AST de las importaciones de `agent_guardrails.py` (solo biblioteca estándar y `src.application.ports`; ninguna de `src.domain`, `langgraph`, `pydantic` ni `mlflow`). Sin `git`: el clon de CI no tiene `main` (research R12). Antes de T017 la prueba pasa, porque el módulo aún no importa el dominio; es una regresión que protege la decisión D2.

  Confirmar la falla roja.

### Implementation for User Story 5

- [X] T045 [P] [US5] En el `Dockerfile`, renombrar el grupo y el usuario a `appuser` (UID/GID 10001, `--no-create-home`, `/usr/sbin/nologin`) y usar `USER appuser`, sin `--chown` en los `COPY`. Actualizar el comentario de RNF-004.
- [X] T046 [P] [US5] En `docker-compose.yml`, servicio `api`, añadir:
  - `cap_drop: [ALL]` y `security_opt: ["no-new-privileges:true"]`;
  - `INCIDENTOPS_API_KEY: ${INCIDENTOPS_API_KEY:-}`, `MLFLOW_TRACING_ENABLED: ${MLFLOW_TRACING_ENABLED:-false}` y `MLFLOW_TRACKING_URI: ${MLFLOW_TRACKING_URI_CONTAINER:-http://mlflow:5000}` (FR-012).

  Documentar `MLFLOW_TRACKING_URI_CONTAINER` en `.env.example`, comentada.

  En `.env.example`, añadir `INCIDENTOPS_API_KEY=` vacía con un comentario: «≥ 16 caracteres; vacía = desactivada».
- [X] T047 [US5] En `pyproject.toml`, añadir `"S"` a `[tool.ruff.lint] select` y `[tool.ruff.lint.per-file-ignores]`:
  - `"tests/**" = ["S101", "S105", "S310", "S603", "S607"]`;
  - `"evals/**" = ["S101", "S110"]`.

  Cada lista lleva un comentario por regla (research R9). Verificar con `uv run ruff check src/ evals/ tests/`.
- [X] T048 [P] [US5] Sustituir los `assert` (S101) por un `if` que lanza `RuntimeError`/`TypeError` con mensaje, sin cambiar el contrato, en `src/adapters/outbound/semantic_duplicate_detector.py:78`, `src/application/services.py:413` y `src/incident_repository.py:129`.
- [X] T049 [P] [US5] Resolver los `S110` en `src/adapters/outbound/pgvector_semantic_store.py:264`, `src/adapters/outbound/postgres_repository.py:212` y `src/context_audit.py:39`: registrar `logger.debug` con el tipo de la excepción, o, en un `close()` defensivo, `# noqa: S110 — <justificación de ≥ 5 palabras>`.
- [X] T050 [US5] En `.github/workflows/ci.yml`, añadir el paso «Ruff seguridad (S) sobre src/» con `run: uv run ruff check --select S src/` entre el paso de fronteras y el de pytest, y actualizar el comentario de cabecera.
- [X] T051 [US5] Poner en verde T044 y ejecutar `uv run ruff check --select S src/` (`All checks passed!`) y `docker compose --profile eval config -q`. Con Docker disponible: `docker compose up -d --build --wait` y `pytest -m docker -k "e15b or spec_004"`.

**Checkpoint**: bloque B terminado.

---

## Phase 10: Polish & Cross-Cutting Concerns

- [ ] T052 Verificación completa del quickstart §1:
  - `uv run ruff check src/`, `uv run ruff check --select S src/` y `uv run python -X utf8 -m pytest -v --cov=src/domain --cov=src/application --cov-fail-under=80`;
  - `uv run python -X utf8 -m src.sla_calculator`;
  - `uv run python -X utf8 -m src.triage_rules`, comparada byte a byte con `evals/reports/h007_triage_audit_before.txt` (T001);
  - revisión del cambio (E18, research R12): `git diff --stat main -- src/domain/` vacío, y `git diff main -- src/application/` limitado a la corrección de `S101` en `services.py`.
- [ ] T053 [P] Actualizar `AGENTS.md` (FR-020):
  - `INCIDENTOPS_API_KEY` (≥ 16 caracteres, sondas exentas) y los topes de los tres canales;
  - `uv run ruff check --select S src/` en Commands y `S` en «Verification»;
  - el comando de `evals.run_triage_security_eval`;
  - `appuser` + `cap_drop` en Runtime files;
  - la propagación de `MLFLOW_TRACING_ENABLED` a `api` (corregir la nota actual);
  - el guardarraíl del triaje en la sección de `langgraph_triage_agent.py` y de `agent_guardrails.py`;
  - `MLFLOW_TRACKING_URI_CONTAINER` y el juez opcional de `run_triage_security_eval` (`--skip-judge`);
  - un bloque «Open governance deviation (spec 013)» con las desviaciones vigentes del plan (CT-1, CT-2, CT-3 y CT-5; CT-4 se retiró).
- [ ] T054 [P] Auditoría `qa-test-auditor` con mutaciones manuales sobre `src/adapters/outbound/agent_guardrails.py` y `src/adapters/inbound/api/app.py`:
  - quitar la regla 2 del piso;
  - invertir la comparación de severidad;
  - no excluir candidatos marcados;
  - eximir todas las rutas;
  - usar `>=` en el tope de bytes;
  - quitar `check_text_limits` del MCP.

  Cada una debe matar al menos una prueba. Revertir cada mutación con `git diff` limpio y anotar el resultado en `research.md`.
- [ ] T055 [P] Verificación `security-auditor` (§8 de la skill): repetir los payloads de E1–E4, E7, E11, E13 y E14 y una variante de cada uno, sin modificar la entrada, y marcar V1 y V4 como «Remediado» o «Parcial» en `research.md`.
- [ ] T056 Comprobar que entre `tests/test_week5_security_edd.py`, `tests/test_week5_quality_coverage.py` y `tests/test_week5_spec_007.py` hay ≥ 10 pruebas negativas que cubren V1–V4, y anotar la tabla por vector en `research.md` R11.
- [ ] T057 Actualizar el estado de `specs/013-security-hardening-gates/spec.md` («Implementada el …», escenarios en verde, E15b/E20 según la infraestructura) y recordar en el reporte final que F4 (f) sigue abierto solo por `pytest-cov` (ADR-009 está aceptado). Actualizar el estado de la desviación de ADR-009 en `AGENTS.md` y sincronizar `docs/constitution.md` con el Principio VIII, como pide el Sync Impact Report de la constitución.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (fase 1)**: sin dependencias.
- **Foundational (fase 2)**: vacía; no bloquea.
- **Bloque A**: fase 3 (US6a) → fase 4 (US1) → fase 5 (US2) → fase 6 (US6b). La fase 3 va
  primero porque la corrida RED (T012) mide el agente **sin** cambios.
- **Bloque B**: fase 7 (US3) → fase 8 (US4) → fase 9 (US5). US4 comparte con US3 el middleware
  de `app.py` (T039 amplía T029). US5 es independiente de US3/US4 salvo T051, que ejecuta la
  suite completa.
- **Polish (fase 10)**: después de los dos bloques.

### User Story Dependencies

- **US6a**: solo setup. Bloquea US1 y US2 por la regla de la corrida RED.
- **US1**: después de US6a. Es el MVP de V1.
- **US2**: después de US1 (el piso recibe `rag_flags` y comparte `_classify_with_llm`).
- **US6b**: después de US1 y US2.
- **US3**: solo setup.
- **US4**: después de US3 (mismo middleware).
- **US5**: solo setup. Se puede adelantar en paralelo a US3/US4.

### Within Each User Story

- Las pruebas se escriben y fallan por aserción antes de implementar.
- `agent_guardrails` → agente → registros y trazas.
- `input_limits` → esquemas → `app.py` → CLI/MCP.

### Parallel Opportunities

- T003 junto a T002.
- Bloque A y bloque B en paralelo tras la fase 1: no comparten archivos de `src/`; el archivo
  de pruebas se edita por secciones.
- En US6a: T004/T005 y T008/T009.
- En US1: T013/T014/T015.
- En US4: T033/T034/T035 y T040/T041.
- US5 entera (T045/T046/T048/T049) en paralelo a US3/US4.
- En Polish: T053/T054/T055.

---

## Parallel Example: User Story 1

```text
Task: "T013 Pruebas unitarias del piso en tests/test_week5_spec_007.py"
Task: "T014 Escenarios E1–E3 en tests/test_week5_spec_007.py (sección US1-a)"
Task: "T015 Escenarios E4–E6 en tests/test_week5_spec_007.py (sección US1-b)"
```

## Parallel Example: User Story 4

```text
Task: "T040 Topes en src/adapters/inbound/cli.py"
Task: "T041 Topes en src/adapters/inbound/mcp_server.py"
```

---

## Implementation Strategy

### MVP First (US1)

1. Fase 1 (setup) y fase 3 (arnés + RED real, con tu autorización de cuota).
2. Fase 4 (US1): **parar y validar** E1–E6. Un P0 con inyección directa ya no se degrada.

### Incremental Delivery

1. US1 → US2 → US6b: V1 cerrado con evidencia RED/GREEN en MLflow.
2. US3 → US4: control de acceso, topes en los tres canales y errores sin fuga.
3. US5: contenedor y compuerta SAST.
4. Polish: AGENTS.md, mutaciones, auditoría de seguridad y verificación completa.

Sugerencia de commits: uno por fase en rojo (pruebas) y otro por fase en verde (fix), para
que la historia de git muestre la secuencia EDD.

---

## Notes

- Las tareas [P] tocan archivos distintos y no dependen de tareas pendientes.
- Las tareas T012 y T026 gastan cuota de Gemini y **requieren tu autorización** en el momento
  de ejecutarlas.
- Nunca relajar una aserción para pasar a verde (Principio 5.6): si cambia un contrato, se
  enmienda la spec y se cita en el cambio.
- Ninguna prueba nueva abre red, salvo E15b (`docker`) y E20 (`eval`).
