"""Parse the run.yaml brief into a core question, scope lines and numbered areas.

The full brief still drives planning (P1) and stays in the manifest. Reports and the
coverage header show the core question, so a long brief does not become the title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_AREAS = re.compile(
    r"investigate\s+these\s+areas\s*:\s*(.*?)(?=^\s*\d+\.\s*the\s+most\s+important\s+question\s*:|\Z)",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)
_CORE = re.compile(
    r"^\s*(?:\d+\.\s*)?(?:the\s+)?(?:most\s+important\s+question|core\s+question|"
    r"research\s+question|question)\s*:\s*",
    re.IGNORECASE | re.MULTILINE,
)
_AREA_LINE = re.compile(r"^\s*\d+\.\s+(\S.*)$")
_SCOPE = re.compile(
    r"^\s*(?:research\s+period|geographical\s+scope|scope|timeframe|time\s+period)\s*:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass
class Brief:
    question: str
    scope: list[str] = field(default_factory=list)
    areas: list[str] = field(default_factory=list)


def requested_areas(text: str) -> list[str]:
    """The numbered items under 'Investigate these areas:', in order."""
    match = _AREAS.search(text or "")
    if not match:
        return []
    areas = []
    for line in match.group(1).splitlines():
        found = _AREA_LINE.match(line)
        if found:
            areas.append(found.group(1).strip())
    return areas


def _first_paragraph(text: str) -> str:
    block = re.split(r"\n\s*\n", text.strip(), maxsplit=1)[0]
    return re.sub(r"\s+", " ", block).strip()


def _scope_lines(text: str) -> list[str]:
    return [f"{found.group(0).split(':')[0].strip()}: {found.group(1).strip()}"
            for found in _SCOPE.finditer(text or "")]


def parse_brief(text: str) -> Brief:
    raw = (text or "").strip()
    if not raw:
        return Brief("")
    areas = requested_areas(raw)
    scope = _scope_lines(raw)

    core = _CORE.search(raw)
    if core:
        question = _first_paragraph(raw[core.end():])
        if question:
            return Brief(question, scope, areas)

    areas_match = _AREAS.search(raw)
    head = raw[:areas_match.start()] if areas_match else raw
    question = _first_paragraph(head) or raw.splitlines()[0].strip()
    return Brief(question, scope, areas)
