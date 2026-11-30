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
}

# Raíces que un canal de entrada tampoco importa (Art. 2.4 y 2.8; spec 006 RNF-003).
INBOUND_FORBIDDEN_ROOTS = {"sqlite3", "psycopg", "pgvector", "langchain_core", "langchain_google_genai", "langgraph"}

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
    When  se buscan referencias a la búsqueda semántica
    Then  no existe ninguna: similitud, embeddings y vectores viven fuera del núcleo
          (spec 006 RNF-001)
    """
    offenders = []
    for path in _layer_files("domain"):
        text = path.read_text(encoding="utf-8").lower()
        for term in ("pgvector", "embedding", "semantic", "similar", "langchain"):
            if term in text:
                offenders.append(f"{path.relative_to(SRC.parent)} menciona {term!r}")
    assert not offenders, offenders


def test_rnf006_langgraph_confinado():
    """
    Given todos los módulos de src/
    When  se inspeccionan sus importaciones
    Then  langgraph, langchain_core y langchain_google_genai solo aparecen en
          src/adapters/outbound/, y Pydantic fuera de src/adapters/inbound/api/ solo en el
          detector LangGraph (spec 007 RNF-006, desviación D-G6)
    """
    agent_roots = {"langgraph", "langchain_core", "langchain_google_genai"}
    outbound = SRC / "adapters" / "outbound"
    inbound_api = SRC / "adapters" / "inbound" / "api"
    pydantic_allowed = {outbound / "langgraph_duplicate_detector.py"}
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
