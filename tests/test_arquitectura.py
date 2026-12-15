"""Prueba automatizada de fronteras hexagonales (Constitución Art. 1.2, 2.1, 2.4 y 3.5).

`typing.Protocol` no valida en ejecución; esta prueba inspecciona por AST las
importaciones de `src/domain/` y `src/application/`.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterator, Set, Tuple

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"

# Módulos prohibidos en ambas capas internas (Art. 1.2 y 3.3).
FORBIDDEN_ROOTS = {
    "json", "pathlib", "sqlite3", "psycopg", "argparse", "os",
    "fastapi", "starlette", "pydantic", "typer", "click", "uvicorn", "httpx",
    # Búsqueda semántica (spec 006 RNF-003): solo en src/adapters/outbound/ y tests/.
    "pgvector", "langchain_core", "langchain_google_genai", "langgraph",
    # Código de evaluación (MLflow): nunca en las capas del negocio.
    "mlflow",
}

# Raíces que un canal de entrada tampoco importa (Art. 2.4 y 2.8; spec 006 RNF-003).
INBOUND_FORBIDDEN_ROOTS = {
    "sqlite3", "psycopg", "pgvector", "langchain_core", "langchain_google_genai", "langgraph",
    "mlflow",
}

# Prefijos `src.*` permitidos por capa (dirección adapters → application → domain).
ALLOWED_SRC_PREFIXES = {
    "domain": ("src.domain",),
    "application": ("src.application", "src.domain"),
}


def _imports(path: Path) -> Iterator[Tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.lineno, node.module


def _layer_files(layer: str) -> list:
    return sorted((SRC / layer).rglob("*.py"))


@pytest.mark.parametrize("layer", ["domain", "application"])
def test_capa_interna_sin_dependencias_prohibidas(layer):
    """
    Given los módulos de src/<capa>/
    When  se inspeccionan sus importaciones
    Then  no importan E/S, frameworks ni capas externas a su dirección permitida
    """
    files = _layer_files(layer)
    assert files, f"src/{layer}/ no tiene módulos"
    violations: Set[str] = set()
    for path in files:
        for lineno, module in _imports(path):
            root = module.split(".")[0]
            where = f"{path.relative_to(SRC.parent)}:{lineno} importa {module}"
            if root in FORBIDDEN_ROOTS:
                violations.add(where)
            elif root == "src" and not module.startswith(ALLOWED_SRC_PREFIXES[layer]):
                violations.add(where)
    assert not violations, "\n".join(sorted(violations))


def test_canales_de_entrada_no_conocen_persistencia():
    """
    Given los módulos de src/adapters/inbound/
    When  se inspeccionan sus importaciones
    Then  no importan sqlite3, psycopg ni adaptadores de salida: solo la raíz de
          composición conoce implementaciones concretas (Art. 2.8; complemento AST de
          Ruff, IV.5)
    """
    violations = []
    for path in sorted((SRC / "adapters" / "inbound").rglob("*.py")):
        for lineno, module in _imports(path):
            if module.split(".")[0] in INBOUND_FORBIDDEN_ROOTS or module.startswith("src.adapters.outbound"):
                violations.append(f"{path.relative_to(SRC.parent)}:{lineno} importa {module}")
    assert not violations, "\n".join(violations)


def test_dominio_no_lee_el_reloj():
    """
    Given los módulos de src/domain/
    When  se buscan llamadas a now()/today()/utcnow()
    Then  no existe ninguna: el tiempo se inyecta (Art. 1.3)
    """
    offenders = []
    for path in _layer_files("domain"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"now", "today", "utcnow"}
            ):
                offenders.append(f"{path.relative_to(SRC.parent)}:{node.lineno}")
    assert not offenders, offenders


def test_rnf001_dominio_intacto():
    """
    Given los módulos de src/domain/
    When  se buscan implementaciones de búsqueda semántica
    Then  no existe ninguna: embeddings, vectores, proveedores y el puerto semántico viven
          fuera del núcleo (spec 006 RNF-001)

    Spec 007 Parte II (FR-025) añade `TriageResult.similar_incident_ids`, así que la prueba
    ya no veta la subcadena «similar» sino las piezas que implementan la búsqueda
    (research §R2; no se relaja ninguna clasificación).
    """
    offenders = []
    for path in _layer_files("domain"):
        text = path.read_text(encoding="utf-8").lower()
        for term in ("pgvector", "embedding", "langchain", "search_similar", "semantic_store"):
            if term in text:
                offenders.append(f"{path.relative_to(SRC.parent)} menciona {term!r}")
    assert not offenders, offenders


def test_rnf006_langgraph_confinado():
    """
    Given todos los módulos de src/
    When  se inspeccionan sus importaciones
    Then  langgraph, langchain_core y langchain_google_genai solo aparecen en
          src/adapters/outbound/, y Pydantic fuera de src/adapters/inbound/api/ solo en el
          detector y el agente de triaje LangGraph (spec 007 RNF-006 y RNF-012, D-G6)
    """
    agent_roots = {"langgraph", "langchain_core", "langchain_google_genai"}
    outbound = SRC / "adapters" / "outbound"
    inbound_api = SRC / "adapters" / "inbound" / "api"
    pydantic_allowed = {outbound / "langgraph_duplicate_detector.py", outbound / "langgraph_triage_agent.py"}
    violations = []
    for path in sorted(SRC.rglob("*.py")):
        for lineno, module in _imports(path):
            root = module.split(".")[0]
            where = f"{path.relative_to(SRC.parent)}:{lineno} importa {module}"
            if root in agent_roots and outbound not in path.parents:
                violations.append(where)
            if root == "pydantic" and inbound_api not in path.parents and path not in pydantic_allowed:
                violations.append(where)
    assert not violations, "\n".join(violations)


def test_mlflow_confinado_a_observability():
    """
    Given todos los módulos de src/
    When  se inspeccionan sus importaciones
    Then  mlflow solo aparece en src/adapters/outbound/observability.py (desviación D-G13)
    """
    allowed = SRC / "adapters" / "outbound" / "observability.py"
    importers = {
        path for path in SRC.rglob("*.py") for _, module in _imports(path) if module.split(".")[0] == "mlflow"
    }
    assert importers == {allowed}


def test_rnf012_confinamiento():
    """
    Given el agente de triaje LangGraph (spec 007 Parte II)
    When  se inspeccionan las importaciones de src/domain/, src/application/ y del agente
    Then  dominio y aplicación no importan langgraph, langchain_*, pydantic ni pgvector;
          el agente vive en src/adapters/outbound/, solo depende de application, domain,
          del módulo de trazabilidad (D-G13) y del guardarraíl puro `agent_guardrails`
          (spec 013 FR-003; su confinamiento lo comprueba spec 013 E18), y
          el puerto que implementa está en application (spec 007 RNF-012, FR-015)
    """
    confined = {"langgraph", "langchain_core", "langchain_google_genai", "pydantic", "pgvector"}
    violations = []
    for layer in ("domain", "application"):
        for path in _layer_files(layer):
            for lineno, module in _imports(path):
                if module.split(".")[0] in confined:
                    violations.append(f"{path.relative_to(SRC.parent)}:{lineno} importa {module}")
    agent = SRC / "adapters" / "outbound" / "langgraph_triage_agent.py"
    assert agent.exists()
    for lineno, module in _imports(agent):
        if module in ("src.adapters.outbound.observability", "src.adapters.outbound.agent_guardrails"):
            continue
        if module.startswith("src.") and not module.startswith(("src.application", "src.domain")):
            violations.append(f"{agent.relative_to(SRC.parent)}:{lineno} importa {module}")
    ports = (SRC / "application" / "ports.py").read_text(encoding="utf-8")
    assert "class TriageClassifierPort(Protocol)" in ports
    assert not violations, "\n".join(violations)
