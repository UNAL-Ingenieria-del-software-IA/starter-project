"""Trazabilidad opt-in de los agentes LangGraph con MLflow.

Apagada por defecto. Con `MLFLOW_TRACING_ENABLED=true`, `mlflow.langchain.autolog` registra
cada ejecución de los grafos (nodos y llamadas al modelo) en el servidor de MLflow.

Es el único módulo de `src/` que importa `mlflow`, y solo dentro de funciones: con la bandera
apagada no se carga el paquete ni se abre red. Desviación abierta D-G13 (ver AGENTS.md): el
Principio 7.2 confina `mlflow` a `evals/` y `tests/`.

Privacidad: las trazas guardan títulos, `raw_text` y prompts en un servidor sin autenticación,
así que solo se usa con un servidor en el loopback. Los registros de este módulo llevan el
**tipo** de la excepción, nunca la URI de seguimiento ni el mensaje.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any, Mapping, Optional

logger = logging.getLogger("incidentops.observability")

TRACING_ENABLED_ENV = "MLFLOW_TRACING_ENABLED"
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})

# Con el servidor caído, MLflow reintenta durante minutos y bloquearía el arranque degradado
# (ADR-004, FR-019). Solo son valores por defecto: el entorno manda si ya los define.
_BOUNDED_HTTP_DEFAULTS = {"MLFLOW_HTTP_REQUEST_MAX_RETRIES": "0", "MLFLOW_HTTP_REQUEST_TIMEOUT": "3"}

_lock = threading.Lock()
_configured = False  # ya se intentó (con éxito o no): no se repite en el proceso
_active = False  # autolog quedó activo


def is_mlflow_tracing_enabled() -> bool:
    """`True` solo si `MLFLOW_TRACING_ENABLED` es `1`, `true`, `yes` u `on` (sin distinguir mayúsculas)."""
    return (os.environ.get(TRACING_ENABLED_ENV) or "").strip().lower() in _TRUE_VALUES


def configure_mlflow_tracing(
    tracking_uri: Optional[str] = None,
    experiment_name: Optional[str] = None,
) -> None:
    """Activa el autolog de LangChain/LangGraph una sola vez por proceso. Nunca lanza.

    No hace nada si la trazabilidad está apagada o si ya se intentó configurar. La URI y el
    experimento se fijan solo si se reciben: sin argumentos se respeta lo que ya configuró el
    proceso (por ejemplo, una evaluación). Si falla, avisa y las trazas quedan apagadas hasta
    reiniciar; el agente sigue funcionando.
    """
    global _configured, _active
    if not is_mlflow_tracing_enabled():
        return
    with _lock:
        if _configured:
            return
        _configured = True
        try:
            if experiment_name:
                for name, value in _BOUNDED_HTTP_DEFAULTS.items():
                    os.environ.setdefault(name, value)
            import mlflow
            import mlflow.langchain

            if tracking_uri:
                mlflow.set_tracking_uri(tracking_uri)
            if experiment_name:
                mlflow.set_experiment(experiment_name)
            mlflow.langchain.autolog(log_traces=True, silent=True)
            _active = True
        except Exception as exc:  # noqa: BLE001 — la observabilidad nunca impide arrancar.
            logger.warning("Trazabilidad MLflow no disponible: error=%s", type(exc).__name__)


def record_trace_attributes(attributes: Mapping[str, Any]) -> None:
    """Adjunta atributos al span activo, si existe. Nunca lanza.

    Omite los valores que no se pueden serializar a JSON. Pasa solo ids, estrategias, conteos
    y duraciones; nunca títulos, `raw_text` ni claves.
    """
    if not _active or not is_mlflow_tracing_enabled():
        return
    try:
        import mlflow

        span = mlflow.get_current_active_span()
        if span is None:
            return
        for key, value in attributes.items():
            try:
                json.dumps(value)
            except (TypeError, ValueError, RecursionError):
                logger.debug("Atributo de traza omitido: no es serializable.")
                continue
            span.set_attribute(str(key), value)
    except Exception as exc:  # noqa: BLE001 — la observabilidad nunca afecta al agente.
        logger.debug("No se pudieron adjuntar atributos a la traza: error=%s", type(exc).__name__)
