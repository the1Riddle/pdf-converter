"""Recover term boundaries before Tesseract's paragraphs are joined into prose."""
from itertools import groupby
import re
from statistics import median

from doc_page_extractor.types import Layout, LayoutKind


_HEADING = re.compile(r"(?:(\d+) )?((?:(?:subject|name|general) )?index)(?: (\d+))?", re.I)
_RANGE = r"\d+(?:\s*[-‐‑‒–—]\s*\d+)?"
_LOCATORS = re.compile(rf"{_RANGE}(?:\s*,\s*{_RANGE})*,?")
_ENTRY = re.compile(rf"(.+?)\s*([:,])\s*({_LOCATORS.pattern})")


def _line(words):
    return " ".join(w["text"] for w in words), (
        min(int(w["left"]) for w in words), min(int(w["top"]) for w in words),
        max(int(w["left"]) + int(w["width"]) for w in words),
        max(int(w["top"]) + int(w["height"]) for w in words),
    )


def index_layouts(words, size):
    lines = (list(row) for _, row in groupby(
        words, lambda w: (w["block_num"], w["par_num"], w["line_num"])))
    header = next(lines, None)
    if not header:
        return None
    heading, header_box = _line(header)
    match = _HEADING.fullmatch(heading)
    if not match:
        return None
    body = [_line(row) for row in lines]
    if len(body) < 3:
        return None
    line_height = median(box[3] - box[1] for _, box in body)
    last, last_box = body[-1]
    if (last.isdecimal() and last_box[1] > .85 * size[1]
            and last_box[1] - body[-2][1][3] > 1.5 * line_height
            and not body[-2][0].endswith(",")):
        body.pop()

    entries = []
    for text, box in body:
        entry = _ENTRY.fullmatch(text)
        if entry and any(c.isalpha() for c in entry[1]):
            if entries and entries[-1][1].endswith(","):
                return None
            entries.append((entry[1].rstrip() + entry[2], entry[3], box))
        elif entries and _LOCATORS.fullmatch(text):
            term, refs, previous = entries[-1]
            if not refs.endswith(",") or box[0] <= previous[0] or box[1] - previous[3] > line_height:
                return None
            entries[-1] = (term, refs + " " + text,
                           (previous[0], previous[1], max(previous[2], box[2]), box[3]))
        else:
            # Leave uncertain entries (including cross-references) intact in the normal OCR path.
            return None
    if len(entries) < 3 or entries[-1][1].endswith(","):
        return None
    layouts = []
    if not (match[1] or match[3]):
        layouts.append(Layout(det=header_box, text=heading, type="native-index-heading", kind=LayoutKind.TEXT))
    previous_bottom = None
    for term, refs, box in entries:
        group = previous_bottom is not None and box[1] - previous_bottom > line_height
        refs = re.sub(r"(?<=\d)\s*[-‐‑‒–—]\s*(?=\d)", "–", refs)
        layouts.append(Layout(det=box, text=f"{term} {refs}", kind=LayoutKind.TEXT,
                              type="native-index-group" if group else "native-index-entry"))
        previous_bottom = box[3]
    return layouts
