"""Split note markdown into marker sections and the residual text.

Pure text processing (WMNS-S1): no Django, model or I/O imports. The
verbatim guarantee holds when no marker heading matches -- the residual
then equals the input byte-for-byte, CRLF and trailing whitespace
included.

Lines are scanned on ``\\n`` only, so Unicode line separators such as
U+2028 are not line boundaries. Each parsed line keeps its original
terminator (``\\n`` or ``\\r\\n``; ``""`` at end of input), and joining a
block preserves interior terminators exactly while omitting the final
one. Detection tolerates a trailing ``\\r``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MARKER_LISTA_DE_PROBLEMAS = "lista de problemas"
MARKER_EXAMES = "exames"
MARKER_CONDUTA = "conduta"
MARKERS: tuple[str, ...] = (
    MARKER_LISTA_DE_PROBLEMAS,
    MARKER_EXAMES,
    MARKER_CONDUTA,
)

# Level 1-3 heading: up to 3 leading spaces, 1-3 '#', then space/tab +
# text, or nothing but spaces/tabs. Four or more '#' never matches
# because the character after the run would be '#', not space/EOL.
_HEADING_RE = re.compile(r"^ {0,3}(#{1,3})(?:[ \t]+(.*))?$")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")

# One parsed line: (text without terminator, original terminator).
Line = tuple[str, str]


@dataclass(frozen=True)
class NoteSections:
    lista_de_problemas: str = ""
    exames: str = ""
    conduta: str = ""
    evolucao: str = ""


def split_note_sections(
    content: str,
    *,
    markers: tuple[str, ...] = MARKERS,
    strip_marker_heading: bool = False,
) -> NoteSections:
    """Split raw note markdown into marker sections and residual text."""
    sections_raw: list[tuple[str, list[Line]]] = []
    residual: list[Line] = []
    current_lines: list[Line] | None = None
    fence: tuple[str, int] | None = None
    for line in _parse_lines(content):
        current_lines, fence = _step(
            line, sections_raw, residual, current_lines, fence, markers=markers
        )
    if not sections_raw:
        return NoteSections(evolucao=content)
    return _finish(sections_raw, residual, strip_marker_heading=strip_marker_heading)


def _parse_lines(content: str) -> list[Line]:
    """Split content on '\\n' only, keeping each line's terminator."""
    if content == "":
        return []
    parts = content.split("\n")
    lines: list[Line] = []
    for index, part in enumerate(parts):
        if index == len(parts) - 1:
            if part == "" and content.endswith("\n"):
                break  # phantom segment after the final newline
            lines.append((part, ""))
        elif part.endswith("\r"):
            lines.append((part[:-1], "\r\n"))
        else:
            lines.append((part, "\n"))
    return lines


def _step(
    line: Line,
    sections_raw: list[tuple[str, list[Line]]],
    residual: list[Line],
    current_lines: list[Line] | None,
    fence: tuple[str, int] | None,
    *,
    markers: tuple[str, ...] = MARKERS,
) -> tuple[list[Line] | None, tuple[str, int] | None]:
    """Advance the splitter by one line; return new state."""
    text = line[0]
    if fence is not None:
        _append(line, residual, current_lines)
        return current_lines, None if _is_fence_close(text, *fence) else fence
    opened = _fence_open(text)
    if opened is not None:
        _append(line, residual, current_lines)
        return current_lines, opened
    heading = _heading(text)
    if heading is not None:
        return _handle_heading(line, heading, sections_raw, residual, markers=markers)
    _append(line, residual, current_lines)
    return current_lines, None


def _append(line: Line, residual: list[Line], current_lines: list[Line] | None) -> None:
    """Append a line to the open section, or to the residual."""
    if current_lines is not None:
        current_lines.append(line)
    else:
        residual.append(line)


def _handle_heading(
    line: Line,
    heading: tuple[int, str],
    sections_raw: list[tuple[str, list[Line]]],
    residual: list[Line],
    *,
    markers: tuple[str, ...] = MARKERS,
) -> tuple[list[Line] | None, tuple[str, int] | None]:
    """Start a marker section or resume the residual at a heading."""
    level, text = heading
    marker = _marker_for(text, markers=markers) if level == 3 else None
    if marker is None:
        residual.append(line)
        return None, None
    while residual and _is_blank(residual[-1][0]):
        residual.pop()
    section_lines = [line]
    sections_raw.append((marker, section_lines))
    return section_lines, None


def _finish(
    sections_raw: list[tuple[str, list[Line]]],
    residual: list[Line],
    *,
    strip_marker_heading: bool = False,
) -> NoteSections:
    """Group section texts by marker and build the result."""
    grouped: dict[str, list[str]] = {marker: [] for marker in MARKERS}
    for marker, section_lines in sections_raw:
        section_text = _section_text(
            section_lines, strip_marker_heading=strip_marker_heading
        )
        if section_text:
            grouped.setdefault(marker, []).append(section_text)
    return NoteSections(
        lista_de_problemas="\n\n".join(grouped[MARKER_LISTA_DE_PROBLEMAS]),
        exames="\n\n".join(grouped[MARKER_EXAMES]),
        conduta="\n\n".join(grouped[MARKER_CONDUTA]),
        evolucao=_render(_trim_blank_edges(residual)).strip(),
    )


def _section_text(lines: list[Line], *, strip_marker_heading: bool = False) -> str:
    """Return the heading line plus the blank-edge-trimmed body."""
    body = _trim_blank_edges(lines[1:])
    if strip_marker_heading:
        return _render(body)
    return _render([lines[0], *body])


def _render(lines: list[Line]) -> str:
    """Join lines with their original terminators, minus the final one."""
    if not lines:
        return ""
    parts = [text + terminator for text, terminator in lines]
    parts[-1] = lines[-1][0]
    return "".join(parts)


def _trim_blank_edges(lines: list[Line]) -> list[Line]:
    """Drop leading and trailing blank (whitespace-only) lines."""
    start = 0
    end = len(lines)
    while start < end and _is_blank(lines[start][0]):
        start += 1
    while end > start and _is_blank(lines[end - 1][0]):
        end -= 1
    return lines[start:end]


def _is_blank(text: str) -> bool:
    """Return whether a line text is empty or whitespace-only."""
    return text.strip() == ""


def _without_trailing_cr(text: str) -> str:
    """Drop one trailing '\\r' so detection tolerates CRLF endings."""
    return text.removesuffix("\r")


def _heading(text: str) -> tuple[int, str] | None:
    """Return (level, text) for a level 1-3 heading line, else None."""
    match = _HEADING_RE.match(_without_trailing_cr(text))
    if match is None:
        return None
    return len(match.group(1)), match.group(2) or ""


def _marker_for(text: str, markers: tuple[str, ...] = MARKERS) -> str | None:
    """Return the marker field a heading text starts with, else None."""
    folded = text.casefold()
    for marker in markers:
        if folded == marker:
            return marker
        if folded.startswith(marker) and folded[len(marker)] in " \t:":
            return marker
    return None


def _fence_open(text: str) -> tuple[str, int] | None:
    """Return (char, length) if the line opens a fence, else None."""
    match = _FENCE_OPEN_RE.match(_without_trailing_cr(text))
    if match is None:
        return None
    run, remainder = match.group(1), match.group(2)
    if run[0] == "`" and "`" in remainder:
        return None
    return run[0], len(run)


def _is_fence_close(text: str, char: str, length: int) -> bool:
    """Return whether the line closes a fence of char/length."""
    pattern = rf"^ {{0,3}}{re.escape(char)}{{{length},}}[ \t]*$"
    return re.match(pattern, _without_trailing_cr(text)) is not None
