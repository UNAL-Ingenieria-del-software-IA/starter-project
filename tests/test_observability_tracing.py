"""Trazabilidad MLflow opt-in de los agentes LangGraph (desviación D-G13, AGENTS.md).

100 % offline: un `mlflow` falso ocupa `sys.modules`, así que ninguna prueba abre red ni
escribe trazas.
"""

from __future__ import annotations

import contextvars
import logging
import os
import subprocess
import sys
import threading
import types
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from src.adapters.outbound import factory, langgraph_duplicate_detector, langgraph_triage_agent, observability
from src.adapters.outbound.langgraph_duplicate_detector import LangGraphDuplicateDetector
from src.adapters.outbound.langgraph_triage_agent import LangGraphTriageAgent
from src.domain.models import IncidentReport
from src.domain.triage_rules import RuleBasedTriageClassifier
from tests.doubles import InMemoryIncidentRepository

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FLAG = observability.TRACING_ENABLED_ENV
UNREACHABLE_DSN = "postgresql://incidentops:secreto@127.0.0.1:1/incidentops"
SECRET_URI = "http://usuario:s3cr3t@mlflow.local:5000"


class FakeSpan:
    def __init__(self) -> None:
        self.attributes: Dict[str, Any] = {}

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value


class FakeMlflow:
    """Módulo `mlflow` falso: registra las llamadas y, si se pide, falla en `set_experiment`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.events: List[Any] = []
        self.span: Optional[FakeSpan] = None
        self.error: Optional[Exception] = None
        root = types.ModuleType("mlflow")
        langchain = types.ModuleType("mlflow.langchain")
        root.set_tracking_uri = lambda uri: self.events.append(("uri", uri))  # type: ignore[attr-defined]
        root.set_experiment = self._set_experiment  # type: ignore[attr-defined]
        root.get_current_active_span = lambda: self.span  # type: ignore[attr-defined]
        root.langchain = langchain  # type: ignore[attr-defined]
        langchain.autolog = lambda **kwargs: self.events.append(("autolog", kwargs))  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "mlflow", root)
        monkeypatch.setitem(sys.modules, "mlflow.langchain", langchain)

    def _set_experiment(self, name: str) -> None:
        if self.error is not None:
            raise self.error
        self.events.append(("experiment", name))


AUTOLOG = ("autolog", {"log_traces": True, "silent": True})


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(observability, "_configured", False)
    monkeypatch.setattr(observability, "_active", False)
    for name in ("MLFLOW_TRACKING_URI", "MLFLOW_EXPERIMENT_NAME", "DATABASE_URL", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name in observability._BOUNDED_HTTP_DEFAULTS:
        # setenv + delenv: monkeypatch restaura el entorno aunque el módulo los defina.
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeMlflow:
    return FakeMlflow(monkeypatch)


# -- Bandera ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, False), ("", False), ("false", False), ("0", False), ("quizá", False),
     ("true", True), (" TRUE ", True), ("1", True), ("yes", True), ("on", True)],
)
def test_bandera(value: Optional[str], expected: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    if value is not None:
        monkeypatch.setenv(FLAG, value)
    assert observability.is_mlflow_tracing_enabled() is expected


def test_apagada_no_importa_mlflow() -> None:
    """Given la bandera ausente When se componen los agentes Then mlflow no se carga."""
    script = (
        "import sys\n"
        "from src.adapters.outbound.factory import create_incident_service\n"
        "from src.adapters.outbound.observability import record_trace_attributes\n"
        "service = create_incident_service(require_health=False)\n"
        "record_trace_attributes({'a': 1})\n"
        "print(type(service._duplicate_detector).__name__, 'mlflow' in sys.modules)\n"
    )
    env = {**os.environ, "DATABASE_URL": UNREACHABLE_DSN, "GEMINI_API_KEY": "clave-de-prueba"}
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "LangGraphDuplicateDetector False"


# -- configure_mlflow_tracing -------------------------------------------------------------


def test_apagada_es_noop(fake: FakeMlflow) -> None:
    observability.configure_mlflow_tracing("http://x", "exp")
    assert fake.events == []


def test_configura_una_sola_vez(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    observability.configure_mlflow_tracing("http://localhost:5000", "exp")
    observability.configure_mlflow_tracing("http://otro", "otro")
    observability.configure_mlflow_tracing()
    assert fake.events == [("uri", "http://localhost:5000"), ("experiment", "exp"), AUTOLOG]


def test_una_sola_vez_con_hilos(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    barrier = threading.Barrier(8)

    def run() -> None:
        barrier.wait()
        observability.configure_mlflow_tracing()

    threads = [threading.Thread(target=run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert fake.events == [AUTOLOG]


def test_sin_argumentos_respeta_el_experimento_activo(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    """Una evaluación ya fijó URI y experimento: el constructor del agente no los pisa."""
    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
    observability.configure_mlflow_tracing()
    assert fake.events == [AUTOLOG]
    assert "MLFLOW_HTTP_REQUEST_MAX_RETRIES" not in os.environ


def test_acota_reintentos_sin_pisar_el_entorno(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "30")
    observability.configure_mlflow_tracing(experiment_name="exp")
    assert os.environ["MLFLOW_HTTP_REQUEST_MAX_RETRIES"] == "0"
    assert os.environ["MLFLOW_HTTP_REQUEST_TIMEOUT"] == "30"


def test_fallo_no_lanza_ni_filtra_la_uri(
    fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(FLAG, "true")
    fake.error = RuntimeError(f"sin conexión con {SECRET_URI}")
    fake.span = FakeSpan()
    with caplog.at_level(logging.DEBUG, logger="incidentops.observability"):
        observability.configure_mlflow_tracing(SECRET_URI, "exp")
        observability.configure_mlflow_tracing()  # no reintenta
        observability.record_trace_attributes({"a": 1})
    assert fake.events == [("uri", SECRET_URI)]
    assert fake.span.attributes == {}
    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert "RuntimeError" in caplog.text
    assert "s3cr3t" not in caplog.text and "mlflow.local" not in caplog.text


# -- record_trace_attributes --------------------------------------------------------------


def test_atributos_sin_span_no_lanza(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    observability.configure_mlflow_tracing()
    observability.record_trace_attributes({"strategy": "llm_verified"})


def test_atributos_serializables_en_el_span(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    observability.configure_mlflow_tracing()
    fake.span = FakeSpan()
    observability.record_trace_attributes({"strategy": "llm_verified", "malo": object(), "ids": ["INC-1"], "n": 2})
    assert fake.span.attributes == {"strategy": "llm_verified", "ids": ["INC-1"], "n": 2}


def test_atributos_span_que_falla_no_lanza(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    class BrokenSpan(FakeSpan):
        def set_attribute(self, key: str, value: Any) -> None:
            raise RuntimeError("roto")

    monkeypatch.setenv(FLAG, "true")
    observability.configure_mlflow_tracing()
    fake.span = BrokenSpan()
    observability.record_trace_attributes({"a": 1})


# -- Conexión -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("module", "cls", "build"),
    [
        (langgraph_duplicate_detector, LangGraphDuplicateDetector,
         lambda: LangGraphDuplicateDetector(InMemoryIncidentRepository(), None)),
        (langgraph_triage_agent, LangGraphTriageAgent,
         lambda: LangGraphTriageAgent(None, RuleBasedTriageClassifier(), api_key="")),
    ],
    ids=["detector", "triaje"],
)
def test_constructor_configura_antes_de_compilar(
    module: Any, cls: Any, build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: List[Any] = []
    monkeypatch.setattr(module, "configure_mlflow_tracing", lambda *args, **kwargs: order.append((args, kwargs)))
    monkeypatch.setattr(cls, "_build_graph", lambda self: order.append("grafo"))
    build()
    assert order == [((), {}), "grafo"]


def test_fabrica_configura_el_runtime(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DSN)
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")
    factory.create_incident_service(require_health=False)
    assert fake.events == [("uri", "http://127.0.0.1:5000"), ("experiment", "incidentops-agents"), AUTOLOG]


def test_fabrica_respeta_uri_y_experimento_del_entorno(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DSN)
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5001")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_NAME", "propio")
    factory.create_incident_service(require_health=False)
    assert fake.events[:2] == [("uri", "http://127.0.0.1:5001"), ("experiment", "propio")]


def test_fabrica_sin_agentes_no_configura(fake: FakeMlflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FLAG, "true")
    factory.create_incident_service(require_health=False)
    assert fake.events == []


def test_hilos_del_triaje_heredan_el_contexto() -> None:
    """La llamada al modelo ve las `contextvars` del llamador: su span cuelga del grafo."""
    marker: contextvars.ContextVar[str] = contextvars.ContextVar("marker", default="ninguno")
    seen: Dict[str, str] = {}

    class Search:
        def search_similar(self, *_args: Any, **_kwargs: Any) -> list:
            seen["contexto"] = marker.get()
            return []

    def provider(*_args: Any) -> Dict[str, Any]:
        seen["veredicto"] = marker.get()
        return {"severity": "P3", "component": "platform", "impact_kind": "none", "notes": []}

    agent = LangGraphTriageAgent(Search(), RuleBasedTriageClassifier(), provider, api_key="")  # type: ignore[arg-type]
    token = marker.set("traza")
    try:
        agent.classify_incident(IncidentReport("R1", "El botón se ve desalineado."))
    finally:
        marker.reset(token)
    assert seen == {"contexto": "traza", "veredicto": "traza"}
