"""Keep printed directory labels and their right-hand folios on the same row."""
from itertools import groupby
from statistics import median
from xml.etree import ElementTree as ET

from doc_page_extractor.types import Layout, LayoutKind


def number_column(words, width):
    ends = [int(w["left"]) + int(w["width"]) for w in words
            if w["text"].isdecimal() and len(w["text"]) <= 4 and int(w["left"]) > width * .55]
    if len(ends) < 5:
        return None
    center = median(ends)
    aligned = [x for x in ends if abs(x - center) <= .035 * width]
    return median(aligned) if len(aligned) >= max(5, .8 * len(ends)) else None


def contents_layout(words, size, read_folio=None):
    width, height = size
    column = number_column(words, width)
    if column is None:
        return None
    rows = []
    folios = []
    pending = []
    line_count = 0
    lines = groupby(words, lambda w: (w["block_num"], w["par_num"], w["line_num"]))
    for _, tokens in lines:
        line_count += 1
        line = list(tokens)
        last = line[-1]
        right = int(last["left"]) + int(last["width"])
        at_rail = abs(right - column) <= .035 * width
        folio = last["text"]
        if at_rail and len(line) >= 2 and not folio.isdecimal() and read_folio and len(folio) <= 5:
            previous = line[-2]
            gap = int(last["left"]) - int(previous["left"]) - int(previous["width"])
            if gap > 2 * int(last["height"]):
                folio = read_folio(last)
        if at_rail and folio.isdecimal() and len(line) >= 2:
            label = " ".join(w["text"] for w in line[:-1]).rstrip(" .…")
            if not any(c.isalpha() for c in label):
                return None
            rows.append((" ".join([*pending, label]), folio))
            folios.append(int(folio))
            pending.clear()
        else:
            label = " ".join(w["text"] for w in line)
            if label.isupper() or label.casefold() in ("contents", "table of contents"):
                rows.extend((item, None) for item in pending)
                pending.clear()
                rows.append((label, None))
            elif at_rail or len(pending) == 2:
                # Never attach an unreadable folio or a prose paragraph to the next entry.
                return None
            else:
                pending.append(label)
    # Many consecutive, increasing folios distinguish a directory from
    # tabular measurements. Leave uncertain prose and partial tables alone.
    if (len(folios) < 5 or len(set(folios)) < 3 or pending
            or sum(b < a for a, b in zip(folios, folios[1:])) > len(folios) // 20
            or len(folios) < line_count * .60):
        return None
    table = ET.Element("table", {"class": "pconv-directory"})
    for label, folio in rows:
        row = ET.SubElement(table, "tr")
        if folio is None:
            ET.SubElement(row, "th", colspan="2").text = label
        else:
            ET.SubElement(row, "td").text = label
            ET.SubElement(row, "td").text = folio
    html = ET.tostring(table, encoding="unicode")
    left = min(int(w["left"]) for w in words)
    top = min(int(w["top"]) for w in words)
    bottom = max(int(w["top"]) + int(w["height"]) for w in words)
    right = max(int(w["left"]) + int(w["width"]) for w in words)
    return Layout(det=(left, top, min(width, right), min(height, bottom)),
                  html=html, text=html, type="table", kind=LayoutKind.TABLE)
