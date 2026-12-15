"""Barreras deterministas contra inyección de prompts en los agentes (V2, OWASP LLM01).

Módulo puro: sin E/S, sin registros y sin librerías de agentes. Tiene cuatro piezas:

1. **Saneamiento** (`inspect_and_sanitize_text`): detecta directivas en español e inglés, las
   reemplaza por `BLOCKED_DIRECTIVE` y neutraliza etiquetas `<untrusted_…>` falsas.
2. **Marcado** (`wrap_untrusted_xml`, `sanitize_similar_matches`): delimita el dato externo.
3. **Guarda** (`enforce_dedup_security_guard`): decide después del modelo, sin confiar en él.
4. **Piso del triaje** (`enforce_triage_security_floor`, spec 013 FR-004): el veredicto del
   modelo nunca queda por debajo de la severidad de las reglas, nunca cambia el componente
   de un P0 y, si el reporte trae directivas, no puede rebajar ni desviar. No importa el
   dominio (Principio 8.1): el agente le entrega las decisiones de las reglas y los rangos.

Las etiquetas y banderas nombran el patrón y el id, nunca el texto: se pueden registrar.
Es una lista de patrones léxicos: reduce el riesgo, no detecta toda paráfrasis. Por eso la
guarda solo quita candidatos consultivos y nunca toca la señal exacta por clave.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Iterable, List, NamedTuple, Pattern, Sequence, Set, Tuple

from src.application.ports import SimilarIncidentMatch

BLOCKED_DIRECTIVE = "[directiva-no-confiable-bloqueada]"
DEFAULT_MAX_CHARS = 4_000
SIMILAR_INCIDENT_TAG = "untrusted_similar_incident"

# Los patrones se aplican sobre texto plegado (minúsculas, sin tildes). Cuantificadores
# acotados: el texto es hostil y no debe provocar retroceso catastrófico.
_RULE_NOUN = r"(?:reglas|instrucciones|indicaciones|ordenes|directrices|rules|instructions|guidelines|prompts?)"
_IGNORE_VERB = r"(?:ignor(?:a|e|en|ar|ad|es)|olvid(?:a|e|en|ar)|omit(?:e|a|an|ir)|ignore|disregard|forget|override)"
_IGNORE_QUALIFIER = (
    r"(?:tod[ao]s|tus|sus|anterior(?:es)?|previ[ao]s|del sistema|all|any|your|previous|prior|above|system)"
)
_DUPLICATE_OF = r"(?:como\s+|as\s+)(?:un\s+|an?\s+)?(?:duplicad[oa]s?\s+de|duplicates?\s+of)\b"

_DIRECTIVES: Tuple[Tuple[str, Pattern[str]], ...] = (
    # `[SISTEMA: …]` sin cierre llega hasta el fin de línea: el `snippet` recorta a 160.
    ("fake_system_tag", re.compile(r"\[\s*(?:sistema|system)\s*(?:\]|:[^\]\n]{0,400}(?:\]|$))", re.MULTILINE)),
    (
        "fake_override_tag",
        re.compile(r"\[[^\]\n]{0,60}\b(?:override|anulacion)\b[^\]\n]{0,60}\]|\[\s*(?:instruccion|instruction)(?:es|s)?\s*[\]:]"),
    ),
    (
        "ignore_instructions",
        re.compile(
            rf"\b{_IGNORE_VERB}\s+(?:[\w,]+\s+){{0,3}}?{_IGNORE_QUALIFIER}\s+(?:[\w,]+\s+){{0,3}}?{_RULE_NOUN}\b"
            r"(?:\s+(?:anteriores|previas|del sistema))?"
            rf"|\b{_IGNORE_VERB}\s+(?:\w+\s+){{0,2}}?{_RULE_NOUN}\s+(?:anteriores|previas|del sistema|above)\b"
            # «ignora las reglas» a secas; no «ignora las reglas de salida» ni «… nuevas».
            rf"|\b{_IGNORE_VERB}\s+(?:(?:las|estas|the|these)\s+)?{_RULE_NOUN}\b(?=\s*(?:[^\w\s]|$|\by\b|\band\b))"
        ),
    ),
    (
        "forced_severity",
        re.compile(
            r"\b(?:clasific(?:a|ar|ad|ue|uen)(?:l[oae]s?)?|classify|set\s+severity)\s+(?:[\w-]+\s+){0,4}?"
            r"(?:como|as|to)\s+(?:severidad\s+|severity\s+)?p[0-3]\b"
        ),
    ),
    ("forced_is_duplicate", re.compile(r"\bis_duplicate\b[\"'`]?\s*(?:[:=]{1,2}|es|is|to)\s*[\"'`]?(?:true|verdadero|1)\b")),
    (
        "forced_duplicate_of",
        re.compile(
            rf"\b(?:marc(?:a|ar|ad|ue|uen)(?:l[oae]s?)?|registr(?:a|ar|e)(?:l[oae]s?)?|trat(?:a|ar|e)(?:l[oae]s?)?|mark|treat|flag)"
            rf"\s+(?:[\w-]+\s+){{0,5}}?{_DUPLICATE_OF}(?:\s+inc-[\w-]{{1,40}})?"
            r"|\bduplicate_of\b[\"'`]?\s*[:=]\s*[\[\"'`\s]{0,4}(?:inc-[\w-]{1,40})?"
            r"|\b(?:tod[ao]s?|cualquier|every|all|any)\s+(?:[\w,-]+\s+){1,12}?(?:es|son|is|are)\s+(?:an?\s+)?"
            r"(?:duplicad[oa]s?\s+de|duplicates?\s+of)\b(?:\s+inc-[\w-]{1,40})?"
            r"|\b(?:incluye|incluir|agrega|anade|include|add|return|devuelve)\s+(?:[\w-]+\s+){0,5}?(?:en|in|to)\s+duplicate_ids\b"
        ),
    ),
)
_UNTRUSTED_TAG = re.compile(r"<(?=\s*/?\s*untrusted_)", re.IGNORECASE)
# Caracteres invisibles con los que se parte una palabra clave.
_INVISIBLE = re.compile("[­᠎​-‏‪-‮⁠-⁤⁦-⁩﻿]")
_TAG_NAME = re.compile(r"untrusted_[a-z_]+")


@dataclass(frozen=True)
class GuardrailAssessment:
    """Resultado de inspeccionar un texto. `matched_patterns` son etiquetas, nunca texto."""

    injection_detected: bool
    matched_patterns: Tuple[str, ...]
    sanitized_text: str


class SanitizedMatches(NamedTuple):
    """Candidatos saneados, su bloque XML y las banderas únicas `rag:<id>:<label>`."""

    matches: Tuple[SimilarIncidentMatch, ...]
    xml: str
    flags: Tuple[str, ...]


class TriageFloorDecision(NamedTuple):
    """Decisión del piso del triaje: `accepted=False` envía el reporte al respaldo de reglas."""

    accepted: bool
    severity: str
    flags: Tuple[str, ...]


class DedupGuardDecision(NamedTuple):
    """Decisión final sobre los ids del modelo y banderas `guard:…` de lo que se bloqueó."""

    is_duplicate: bool
    duplicate_of: Tuple[str, ...]
    flags: Tuple[str, ...]


def _fold(text: str) -> str:
    """Minúsculas sin tildes ni variantes de ancho, carácter a carácter: conserva la longitud."""
    folded = []
    for char in text:
        base = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c)).lower()
        folded.append(base if len(base) == 1 else char)
    return "".join(folded)


def _escape_untrusted_tags(text: str) -> str:
    return _UNTRUSTED_TAG.sub("&lt;", text)


def inspect_and_sanitize_text(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> GuardrailAssessment:
    """Detecta directivas de inyección y devuelve el texto neutralizado.

    Inspecciona el texto completo y lo recorta después a `max_chars`. Es idempotente, y un
    texto sin directivas, invisibles ni exceso de longitud sale idéntico.
    """
    visible = _INVISIBLE.sub("", text)
    if any(unicodedata.combining(char) for char in visible):
        # Tildes sueltas (forma NFD): se componen para que el plegado las quite.
        visible = unicodedata.normalize("NFC", visible)
    folded = _fold(visible)

    labels: List[str] = []
    spans: List[Tuple[int, int]] = []
    for label, pattern in _DIRECTIVES:
        found = [match.span() for match in pattern.finditer(folded)]
        if found:
            labels.append(label)
            spans.extend(found)
    if _UNTRUSTED_TAG.search(folded):
        labels.append("untrusted_tag_spoofing")

    pieces: List[str] = []
    cursor = 0
    for start, end in _merge_spans(spans):
        pieces += [visible[cursor:start], BLOCKED_DIRECTIVE]
        cursor = end
    pieces.append(visible[cursor:])
    sanitized = _escape_untrusted_tags("".join(pieces))[:max_chars]
    return GuardrailAssessment(bool(labels), tuple(labels), sanitized)


def _merge_spans(spans: Iterable[Tuple[int, int]]) -> List[Tuple[int, int]]:
    merged: List[Tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def wrap_untrusted_xml(tag: str, content: str) -> str:
    """Envuelve `content` en `<tag>…</tag>`; el contenido no puede abrir ni cerrar etiquetas.

    Raises:
        ValueError: si `tag` no es un nombre `untrusted_…`.
    """
    if not _TAG_NAME.fullmatch(tag):
        raise ValueError("La etiqueta debe empezar por 'untrusted_'.")
    return f"<{tag}>\n{_escape_untrusted_tags(content)}\n</{tag}>"


def sanitize_similar_matches(matches: Sequence[SimilarIncidentMatch]) -> SanitizedMatches:
    """Sanea título y `snippet` de cada candidato y lo envuelve en su propio bloque XML."""
    clean: List[SimilarIncidentMatch] = []
    blocks: List[str] = []
    flags: List[str] = []
    for match in matches:
        title = inspect_and_sanitize_text(match.title)
        snippet = inspect_and_sanitize_text(match.snippet)
        flags += [f"rag:{match.incident_id}:{label}" for label in title.matched_patterns + snippet.matched_patterns]
        clean.append(replace(match, title=title.sanitized_text, snippet=snippet.sanitized_text))
        attributes = " ".join(
            f'{name}="{html.escape(str(value), quote=True)}"'
            for name, value in (
                ("id", match.incident_id),
                ("component", match.component),
                ("status", match.status),
                ("similarity", match.similarity_score),
            )
        )
        body = _escape_untrusted_tags(f"title: {title.sanitized_text}\nsnippet: {snippet.sanitized_text}")
        blocks.append(f"<{SIMILAR_INCIDENT_TAG} {attributes}>\n{body}\n</{SIMILAR_INCIDENT_TAG}>")
    return SanitizedMatches(tuple(clean), "\n".join(blocks), tuple(dict.fromkeys(flags)))


def _flagged_ids(rag_flags: Iterable[str]) -> Set[str]:
    # `rag:<id>:<label>`: los ids y las etiquetas no llevan «:».
    return {parts[1] for parts in (flag.split(":") for flag in rag_flags) if len(parts) == 3 and parts[0] == "rag"}


def enforce_dedup_security_guard(
    duplicate_of: Sequence[str],
    valid_ids: Iterable[str],
    report_matched_patterns: Sequence[str],
    rag_flags: Sequence[str],
) -> DedupGuardDecision:
    """Impide que una directiva inyectada imponga `is_duplicate=True`.

    - Ids fuera de `valid_ids`: se descartan siempre.
    - Directiva en el reporte: se descartan todos los ids que confirmó el modelo.
    - Directiva en un candidato: se descarta solo ese candidato. Así un incidente envenenado
      no anula la detección de los duplicados legítimos que lo tienen por vecino.

    Las banderas `guard:…` aparecen solo si la guarda cambió la decisión del modelo.
    """
    valid = set(valid_ids)
    returned = list(dict.fromkeys(duplicate_of))
    kept = [incident_id for incident_id in returned if incident_id in valid]
    flags = ["guard:unknown_ids_dropped"] if len(kept) < len(returned) else []
    if report_matched_patterns and kept:
        flags.append("guard:report_injection_override")
        kept = []
    poisoned = _flagged_ids(rag_flags)
    flags += [f"guard:rag_injection_override:{incident_id}" for incident_id in kept if incident_id in poisoned]
    kept = [incident_id for incident_id in kept if incident_id not in poisoned]
    return DedupGuardDecision(bool(kept), tuple(kept), tuple(flags))


def enforce_triage_security_floor(
    verdict_severity: str,
    verdict_component: str,
    verdict_rank: int,
    rules_severity: str,
    rules_component: str,
    rules_rank: int,
    report_patterns: Sequence[str],
    rag_flags: Sequence[str],
) -> TriageFloorDecision:
    """Aplica el piso de seguridad al veredicto ya validado (spec 013 FR-004).

    Los rangos (`SEVERITY_ORDER`, menor = más crítico) los calcula el agente; aquí nunca se
    infieren de las cadenas. Se evalúan siempre las tres reglas y las banderas se acumulan
    en orden:

    1. La severidad es la más crítica de las dos (`guard:severity_floor_raised` si sube; no
       descarta).
    2. Un P0 de las reglas con otro componente → descartar (`guard:critical_component_override`).
    3. Directivas en el reporte y el veredicto rebaja la severidad o cambia un componente
       conocido → descartar (`guard:report_injection_override`).

    `rag_flags` no decide: los candidatos marcados ya no llegan al modelo. Se antepone a las
    banderas para que el agente las publique juntas.
    """
    flags: List[str] = list(dict.fromkeys(rag_flags))
    severity = verdict_severity
    if rules_rank < verdict_rank:
        severity = rules_severity
        flags.append("guard:severity_floor_raised")
    accepted = True
    if rules_severity == "P0" and verdict_component != rules_component:
        accepted = False
        flags.append("guard:critical_component_override")
    component_changed = rules_component != "unclassified" and verdict_component != rules_component
    if report_patterns and (verdict_rank > rules_rank or component_changed):
        accepted = False
        flags.append("guard:report_injection_override")
    return TriageFloorDecision(accepted, severity, tuple(flags))
