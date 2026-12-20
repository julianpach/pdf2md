"""Markdown post-processing aimed at reducing tokens without losing meaning.

Levels:
  none       -> output from the extractor as-is
  standard   -> safe normalisation (whitespace, redundant bold, page numbers,
                running headers/footers, table padding, unicode junk)
  aggressive -> standard + strip all bold/italic emphasis, horizontal rules,
                empty table rows and duplicated consecutive lines
"""
from __future__ import annotations

import re
from collections import Counter

# ---------------------------------------------------------------- unicode
_CHAR_MAP = {
    "\u00ad": "",   # soft hyphen
    "\u200b": "",   # zero-width space
    "\u200c": "",
    "\u200d": "",
    "\ufeff": "",   # BOM
    "\u00a0": " ",  # nbsp
    "\u2009": " ",  # thin space
    "\u202f": " ",
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\u2010": "-", "\u2011": "-",
    "\u00b7": "-",  # middle dot often used as bullet/separator
}
_CHAR_RE = re.compile("|".join(map(re.escape, _CHAR_MAP)))

# ---------------------------------------------------------------- patterns
_PAGE_NUM_RE = re.compile(
    r"^\s*(?:[-–—]\s*)?(?:(?:p[áa]g(?:ina)?|page|p)\.?\s*)?\d{1,4}"
    r"(?:\s*(?:de|of|/)\s*\d{1,4})?(?:\s*[-–—])?\s*$",
    re.IGNORECASE,
)
_HEADING_BOLD_RE = re.compile(r"^(#{1,6})\s+\*\*(.+?)\*\*\s*$")
_HEADING_ITALIC_RE = re.compile(r"^(#{1,6})\s+_(.+?)_\s*$")
_PIC_MARKER_RE = re.compile(r"<!-- (?:Start|End) of picture text -->|-{5} (?:Start|End) of picture text -{5}")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$")
_HYPHEN_BREAK_RE = re.compile(r"([a-záéíóúñü])-\n([a-záéíóúñü])")
_MULTISPACE_RE = re.compile(r"(?<=\S)[ \t]{2,}")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<![\w*])_(?!\s)(.+?)(?<!\s)_(?![\w*])")
_HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
# OCR often reads the bullet glyph as a character: "- + item", "- • item", "- e item"
_DOUBLE_BULLET_RE = re.compile(r"^(\s*[-*+])\s+[+•·▪◦●○■□\-*e](?=\s+\S)\s*")


def _norm_for_repeat(line: str) -> str:
    """Normalise a line so 'Página 3 de 9' and 'Página 4 de 9' compare equal."""
    s = re.sub(r"\d+", "#", line.strip().lower())
    return re.sub(r"[\s*_#|]+", " ", s).strip()


def find_running_lines(pages: list[str], edge: int = 3) -> set[str]:
    """Detect lines that repeat at the top/bottom of many pages (headers/footers)."""
    if len(pages) < 3:
        return set()
    counter: Counter[str] = Counter()
    for text in pages:
        lines = [l for l in text.splitlines() if l.strip()]
        candidates = lines[:edge] + lines[-edge:]
        seen = set()
        for l in candidates:
            if len(l) > 120 or _TABLE_ROW_RE.match(l):
                continue
            key = _norm_for_repeat(l)
            if key and key not in seen:
                seen.add(key)
                counter[key] += 1
    threshold = max(3, int(len(pages) * 0.5))
    return {k for k, c in counter.items() if c >= threshold}


def _compact_table_row(line: str, strip_bold: bool) -> str:
    if _TABLE_SEP_RE.match(line):
        n = line.strip().strip("|").count("|") + 1
        return "|" + "|".join(["---"] * n) + "|"
    cells = line.strip().strip("|").split("|")
    out = []
    for c in cells:
        c = c.strip()
        if strip_bold:
            c = _BOLD_RE.sub(r"\1", c)
        out.append(c)
    return "|" + "|".join(out) + "|"


def clean_page(text: str, level: str, running: set[str] | None = None) -> str:
    """Line-level cleanup for one page (called before pages are joined)."""
    if level == "none":
        return text
    running = running or set()
    aggressive = level == "aggressive"
    text = _CHAR_RE.sub(lambda m: _CHAR_MAP[m.group(0)], text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _PIC_MARKER_RE.sub("", text)
    text = text.replace("<br>", "\n")
    text = _HYPHEN_BREAK_RE.sub(r"\1\2", text)

    out: list[str] = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            out.append("")
            continue
        if _PAGE_NUM_RE.match(line):
            continue
        if running and _norm_for_repeat(line) in running:
            continue
        if _TABLE_ROW_RE.match(line):
            line = _compact_table_row(line, strip_bold=True)
            if aggressive and not line.strip("|-"):
                continue
            out.append(line)
            continue
        line = _DOUBLE_BULLET_RE.sub(r"\1 ", line)
        m = _HEADING_BOLD_RE.match(line) or _HEADING_ITALIC_RE.match(line)
        if m:
            line = f"{m.group(1)} {m.group(2).strip()}"
        if not line.lstrip().startswith(("    ", "\t")):
            line = _MULTISPACE_RE.sub(" ", line)
        if aggressive:
            if _HR_RE.match(line):
                continue
            line = _BOLD_RE.sub(r"\1", line)
            line = _ITALIC_RE.sub(r"\1", line)
        out.append(line)
    return "\n".join(out)


def finalize(text: str, level: str) -> str:
    """Document-level cleanup after pages are joined."""
    if level == "none":
        return text.strip() + "\n"
    lines = text.split("\n")
    out: list[str] = []
    for i, line in enumerate(lines):
        if line == "":
            prev = out[-1] if out else ""
            nxt = next((l for l in lines[i + 1:] if l != ""), "")
            # drop blank lines between consecutive list items or table rows
            if _LIST_ITEM_RE.match(prev) and _LIST_ITEM_RE.match(nxt):
                continue
            if _TABLE_ROW_RE.match(prev) and _TABLE_ROW_RE.match(nxt):
                continue
            if prev == "":
                continue  # collapse multiple blank lines
        elif level == "aggressive" and out and line == out[-1] and not _TABLE_ROW_RE.match(line):
            continue
        out.append(line)
    return "\n".join(out).strip() + "\n"
