"""Detect groups of code lines and recover indentation from their positions."""
from dataclasses import dataclass
import re
from statistics import median

from doc_page_extractor.types import Layout, LayoutKind


# Match complete line shapes. A word such as "if" inside a sentence is common
# in narrative text, and an assignment in isolation can just be an equation.
_SYNTAX = re.compile(
    r"(?:async\s+)?def\s+\w+\s*\(.*\)\s*(?:->.+)?\s*:"
    r"|(?:if|elif|while|for|class)\s+.+:"
    r"|(?:from\s+[\w.]+\s+import|import)\s+[\w., *]+"
    r"|(?:(?:const|let|var|int|float|double|bool|char|string)\s+)?"
    r"[\w.]+(?:\[.+?\])?\s*(?:=(?!=)|[+*/%-]=|:=)\s*.+"
    r"|(?:return\s+)?[\w.]+\s*\(.*\)\s*;?"
    r"|(?:return|yield)\s+(?:[\w.]+(?:\s*[-+*/%]\s*[\w.]+)*|[\w.]+\(.*\));?"
    r"|(?:[\w.<>\[\],]+\s+)*[\w.]+\s*\(.*\)\s*\{"
    r"|(?:\$|>>>)\s+\S.*"
)
_CONTINUATION = re.compile(r"(?:[{}\[\]();,]+|else\s*[:{]|(?://|#)\s*.*)")


def has_code_syntax(text):
    return bool(_SYNTAX.fullmatch(text.strip()))


@dataclass
class CodeLine:
    text: str
    box: tuple[int, int, int, int]
    pitch: float
    monospace: bool = False


def _overlaps_column(a, b, tolerance):
    return a[0] <= b[2] + tolerance and b[0] <= a[2] + tolerance


def _continues_listing(lines, start, index):
    line = lines[index]
    previous = lines[index - 1]
    height = max(1, previous.box[3] - previous.box[1])
    if not 0 < line.box[1] - previous.box[1] <= 3 * height:
        return False
    if _overlaps_column(previous.box, line.box, height):
        return True
    if not (previous.monospace and line.monospace):
        return False
    if abs(line.box[0] - lines[start].box[0]) <= 8 * height:
        return True
    # A deeply indented line can be disjoint from its predecessor. Check
    # whether the following line extends back across both of them.
    following = lines[index + 1] if index + 1 < len(lines) else None
    return (following is not None and following.monospace
            and 0 < following.box[1] - line.box[1] <= 1.75 * height
            and _overlaps_column(following.box, previous.box, height)
            and _overlaps_column(following.box, line.box, height))


def listing_ranges(lines):
    """Yield half-open ranges with font evidence or multiple lines of syntax."""
    start = None
    strong = 0
    mono = False
    for index, line in enumerate([*lines, None]):
        text = line.text.strip() if line else ""
        syntax = has_code_syntax(text)
        candidate = line is not None and (line.monospace or syntax or _CONTINUATION.fullmatch(text))
        if start is not None and (not candidate or not _continues_listing(lines, start, index)):
            if mono or strong >= 2:
                yield start, index
            start, strong, mono = None, 0, False
        if candidate:
            if start is None:
                start = index
            strong += int(syntax)
            mono = mono or line.monospace


def listing_layout(lines):
    indent = min(line.box[0] for line in lines)
    step = max(1, median(line.pitch for line in lines))
    gaps = [b.box[1] - a.box[1] for a, b in zip(lines, lines[1:])]
    spacing = median(gaps) if gaps else 1
    parts = []
    for index, line in enumerate(lines):
        if index and gaps[index - 1] > 1.65 * spacing:
            parts.append("")
        parts.append(" " * round((line.box[0] - indent) / step) + line.text)
    return Layout(det=(indent, lines[0].box[1], max(line.box[2] for line in lines), lines[-1].box[3]),
                  type="native-code", kind=LayoutKind.TEXT, text="\n".join(parts))
