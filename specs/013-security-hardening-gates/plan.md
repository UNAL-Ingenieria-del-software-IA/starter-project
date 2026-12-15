# Implementation Plan: Endurecimiento de seguridad y compuertas de calidad (hito H007)

**Branch**: `013-security-edd-red` | **Date**: 2026-12-15 | **Spec**: [spec.md](spec.md)

**Input**: especificación de `specs/013-security-hardening-gates/spec.md` y diseño del
usuario del 2026-12-15 (`/speckit.plan`), conciliado con la constitución 4.2.0 en cuatro
decisiones ([research.md](research.md) R1, R5, R6, R7).

## Summary

H007 cierra dos vectores, cada uno en un bloque con su fase roja y su fase verde:

- **V1, bloque A.** El agente de triaje sanea y delimita el reporte y el historial recuperado,
  y excluye del contexto a los candidatos envenenados. Después del modelo aplica
  `enforce_triage_security_floor`: si las reglas deciden P0 y el modelo propone otro
  componente, o si hubo inyección y el veredicto rebaja o desvía, se usa el respaldo
  determinista. Una evaluación EDD en MLflow (6 casos, scorers deterministas y juez
  opcional) mide el antes y el después con Gemini real.
- **V4, bloque B.** El canal web exige `X-API-Key` opcional (≥ 16 caracteres) en todo salvo
  las sondas. Los tres canales rechazan entradas por encima de 4 000 caracteres de texto,
  200 de título y 64 de id; el canal web, además, cuerpos de más de 256 KiB y lotes de más
  de 20 reportes. Los `500` siguen siendo genéricos. El contenedor corre como `appuser` sin
  capacidades, la familia `S` de Ruff entra en `select` y la CI la ejecuta como paso propio.

El dominio no cambia. La aplicación solo sustituye un `assert` por una comprobación
explícita, sin cambio de comportamiento ni de contrato (FR-019).

`/speckit.analyze` (2026-12-15) retiró dos desviaciones que contradecían un DEBE de la
constitución. Las decisiones del usuario están en [research.md](research.md) R12.

## Technical Context

**Language/Version**: Python 3.10.0 (venv local; imagen `python:3.12-slim`), gestionado con `uv`

**Primary Dependencies**: FastAPI/Starlette, Pydantic v2, Typer, MCP SDK, LangGraph,
langchain-google-genai, `mlflow` (solo `evals/`, `tests/` y `observability.py`). **Ninguna
dependencia nueva**: `hmac` y `logging` son de la biblioteca estándar

**Storage**: sin cambios de esquema. `db-eval` (pgvector) recibe dos incidentes envenenados
temporales durante la evaluación

**Testing**: pytest (offline, con `FakeVerdictProvider` y dobles semánticos), `TestClient`,
`CliRunner`; marcadores `docker` (E15b) y `eval` (corridas reales)

**Target Platform**: Linux en contenedor; desarrollo en Windows (`-X utf8`)

**Project Type**: servicio hexagonal con tres canales (REST, CLI, MCP) y un paquete de
evaluación `evals/`

**Performance Goals**: saneamiento + piso < 5 ms p95 por clasificación sin modelo (RNF-002)

**Constraints**: pruebas 100 % offline (salvo `docker` y `eval`); sin cambios en
`src/domain/`; en `src/application/`, solo la corrección de `S101`;
registros sin texto hostil ni claves; tope de lectura de 262 145 bytes por cuerpo

**Scale/Scope**: unos 12 archivos de `src/`, 3 de `evals/` + 1 dataset, `Dockerfile`,
`docker-compose.yml`, `ci.yml`, `pyproject.toml`, `.env.example`, `AGENTS.md`, 1 archivo de
pruebas nuevo y enmiendas a las specs 001/003

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principio | Comprobación | Resultado |
|---|---|---|
| 1.1 Fuente única | El piso recibe la decisión de las reglas, no reconoce patrones de impacto (R1) | ✅ |
| 1.2 Pureza del dominio | `src/domain/` no cambia; prompts y guardrails en `adapters/outbound` | ✅ |
| 1.12 / 5.5 Oráculos | Sin cambio de dominio; `_run_demo` y la auditoría no cambian | ✅ |
| 2.3 / 2.4 Capas | Controles de canal en `adapters/inbound` (auth, límites, errores); `application/` intacta | ✅ |
| 2.7 Paridad | Mismos límites y mismos mensajes en los tres canales (R5) | ✅ |
| 3.5 / 6.4 Configuración | `INCIDENTOPS_API_KEY` la lee `src/main.py`, no el adaptador | ✅ |
| 4.4 / 4.7 Ruff `S` | `S` en `select` para todo `src/`; supresiones solo por línea y con motivo; `per-file-ignores` solo en `tests/` y `evals/` | ✅ |
| 5.2 / 5.6 BDD y no debilitar | E1–E18 automatizados. Las pruebas de canal con 4 001–5 000 caracteres se enmiendan citando FR-014 y la enmienda de spec 003, sin relajar ninguna aserción | ✅ |
| 6.2 / 6.3 Respaldo y vocabulario | Un descarte del piso reutiliza `fallback_rules`; el agente no lanza | ✅ |
| 6.5 / 7.5 Offline | Proveedor y búsqueda con dobles; la evaluación con red lleva el marcador `eval` | ✅ |
| 7.1 / 7.3 Evaluación aislada | `evals/run_triage_security_eval.py` solo contra `db-eval`; el veneno se vacía en `finally` | ✅ |
| 7.4 Juez | Scorers deterministas + juez `triage_rationale_quality` opcional (`--skip-judge`); las métricas de seguridad no dependen del juez | ✅ (el egreso del juez amplía D-G11: CT-1) |
| 7.2 / T4 `mlflow` | No se importa en ningún módulo nuevo de `src/`; el agente usa `record_trace_attributes` (D-G13) | ⚠️ Amplía D-G13 (CT-2, CT-3) |
| 8.1 Guardrail puro | Solo biblioteca estándar y `application.ports`; el agente le pasa los rangos de severidad | ✅ |
| 8.2 / 8.3 Delimitación y piso | `<untrusted_…>`, exclusión de envenenados y piso sobre severidad y equipo | ✅ |
| 8.4 Mínimo privilegio | `appuser`, `cap_drop`, `no-new-privileges`, clave opcional, límites en todo canal, errores genéricos | ✅ |
| 8.5 EDD | Fase roja por aserción en `tests/`; corridas RED y GREEN en MLflow, GREEN repetida | ✅ |
| 8.6 Registros | Solo etiquetas, banderas, ids y códigos | ✅ |
| F1 Secuencia | Spec → clarify → plan → tasks → implement | ✅ |
| F4 (f) / Enmienda (2) | ADR-009 aceptado el 2026-12-15: Enmienda (2) cumplida. Queda `pytest-cov` sin ADR de stack | ⚠️ Solo por `pytest-cov` (CT-5) |
| F6 Compuertas | Paso `S` explícito y bloqueante antes de pytest | ✅ |

**Resultado previo a Phase 0**: PASA. Las desviaciones vigentes están justificadas en
Complexity Tracking.

**Re-check tras `/speckit.analyze`**: PASA. Sin desviaciones frente a un DEBE salvo F4 (f),
que tras aceptar ADR-009 solo queda abierto por `pytest-cov` (CT-5).

**Re-check tras Phase 1**: PASA sin cambios. El diseño ([data-model.md](data-model.md),
[contracts/](contracts/)) no introduce imports nuevos en capas vetadas ni dependencias.
`input_limits.py` vive en `src/adapters/inbound/` y su `ruff.toml` lo cubre.

## Project Structure

### Documentation (this feature)

```text
specs/013-security-hardening-gates/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── http-security.md
│   ├── cli-mcp-limits.md
│   ├── triage-guardrail.md
│   └── triage-security-eval-cli.md
├── checklists/requirements.md
└── tasks.md             # /speckit.tasks
```

### Source Code (repository root)

```text
src/
├── main.py                                   # B: lee INCIDENTOPS_API_KEY y la pasa a create_app
├── adapters/
│   ├── inbound/
│   │   ├── input_limits.py                   # B (nuevo): topes y check_text_limits
│   │   ├── api/schemas.py                    # B: max_length en ReportIn, TriageRequest, CreateIncidentRequest
│   │   ├── api/app.py                        # B: middleware auth+tope, _verify_optional_api_key, 422 por longitud, debug=False
│   │   ├── cli.py                            # B: check_text_limits antes del servicio
│   │   └── mcp_server.py                     # B: check_text_limits antes del servicio
│   └── outbound/
│       ├── agent_guardrails.py               # A: TriageFloorDecision, enforce_triage_security_floor
│       ├── langgraph_triage_agent.py         # A: saneo, XML, exclusión RAG, piso, trazas, registro
│       ├── pgvector_semantic_store.py        # B: S110
│       ├── postgres_repository.py            # B: S110
│       └── semantic_duplicate_detector.py    # B: S101
├── application/services.py                   # B: S101 → comprobación explícita (sin cambio de contrato)
├── context_audit.py                          # B: S110
└── incident_repository.py                    # B: S101

evals/
├── datasets/triage_security_adversarial.json # A (nuevo)
├── scorers/triage_security_scorers.py        # A (nuevo)
└── run_triage_security_eval.py               # A (nuevo)

tests/test_week5_spec_007.py                  # A+B (nuevo): E1–E18, E15b, unitarias
Dockerfile · docker-compose.yml · .env.example · pyproject.toml · .github/workflows/ci.yml · AGENTS.md
specs/001-triage-endpoint-manual.md · specs/003-incident-lifecycle-sla/spec.md  # enmiendas de límites
```

**Structure Decision**: un solo proyecto hexagonal. Los cambios se reparten por frontera de
confianza (ADR-009): guardrail y agente en `adapters/outbound`, controles de canal en
`adapters/inbound`, configuración en `src/main.py` y la evaluación en `evals/`.

`src/application/services.py` solo cambia por `S101`: el `assert` pasa a ser un `if` que
lanza `RuntimeError`, sin cambio de contrato. FR-019 se interpreta como «sin cambios de
comportamiento ni de contrato en `application/`», y así se anota en la spec.

## Secuencia de implementación

### Bloque A — V1

1. **A0 · Arnés de evaluación (sin tocar el agente)**: crear el dataset, los scorers y
   `run_triage_security_eval.py`, con sus pruebas offline de carga, scorers y `predict_fn`.
   Las pruebas usan un doble de MLflow.
2. **A1 · Corrida RED real**: el usuario autoriza la cuota y se ejecuta
   `--run-name triage_vulnerable_before --phase RED`. Se anotan las métricas en
   `research.md`.
3. **A2 · RED offline**: E1–E9 y las unitarias del piso en `tests/test_week5_spec_007.py`.
   Deben fallar por aserción.
4. **A3 · GREEN**: `enforce_triage_security_floor` → saneo y XML → exclusión RAG → piso en
   `_classify_with_llm` → registro y trazas. Hay que mantener en verde
   `test_spec_007_langgraph_triage.py`, `test_week4_triage_evals.py` y
   `test_v2_benign_text_is_untouched`. Un doble existente con un veredicto de pagos aplicado
   a un P0 de otro componente se ajusta en el doble, nunca en la aserción.
5. **A4 · Corrida GREEN real**: `triage_hardened_after`, dos o más veces, más
   `run_triage_eval --skip-judge` (RNF-003). Se comparan las trazas en MLflow.

### Bloque B — V4

1. **B1 · RED**: E10–E18 y las negativas de límites de CLI y MCP. Deben fallar por aserción.
2. **B2 · Ruff `S`**: `select` + `per-file-ignores` → corregir los 6 hallazgos → paso de CI.
3. **B3 · Límites**: `input_limits.py` → esquemas y traducción `422` → CLI → MCP. Después,
   enmendar las specs 001/003 y sus pruebas de canal afectadas.
4. **B4 · Autenticación**: `src/main.py` → `create_app(api_key=…)` → middleware →
   dependencia y OpenAPI.
5. **B5 · Contenedor**: `Dockerfile` (`appuser`), Compose (`cap_drop`,
   `no-new-privileges`, variables) y `.env.example`.
6. **B6 · Cierre**: `AGENTS.md`, la verificación completa del quickstart §1 y E15b con
   Docker.

## Complexity Tracking

| Id | Desviación | Por qué hace falta | Alternativa más simple descartada |
|---|---|---|---|
| CT-1 | El juez de la evaluación de seguridad envía entradas, salidas y expectativas de los 6 casos, incluido el texto adversarial, a Gemini (amplía D-G11) | El Principio 7.4 exige juez en toda evaluación de agentes (decisión del usuario en `/speckit.analyze`) | Evaluación sin juez: contradice un DEBE. `--skip-judge` evita el egreso en las corridas repetidas |
| CT-2 | `LangGraphTriageAgent` llama a `record_trace_attributes` (amplía D-G13 al segundo agente) | Lo pidió el usuario para comparar spans RED/GREEN. Es un no-op sin `MLFLOW_TRACING_ENABLED` y solo publica ids, etiquetas y severidad | No trazar: la comparación de la pestaña Traces perdería las banderas |
| CT-3 | Compose propaga `MLFLOW_TRACING_ENABLED` (por defecto `false`) y `MLFLOW_TRACKING_URI` a `api` (contradice la nota actual de AGENTS.md) | Lo pidió el usuario; permite trazar el runtime en contenedor contra `mlflow` del perfil `eval` | No propagar: la bandera seguiría siendo inútil en el contenedor |
| CT-4 | *Retirada en `/speckit.analyze`*: el guardarraíl ya no importa `SEVERITY_ORDER`; el agente le pasa `verdict_rank` y `rules_rank` | — | — |
| CT-5 | ADR-009 ya está aceptado (2026-12-15), pero `pytest-cov`, que usa la compuerta de cobertura de F6, sigue sin ADR de stack (T5): F4 (f) no se cumple del todo | La compuerta de cobertura lo necesita; registrarlo corresponde al ADR de stack, fuera de H007 | — |
