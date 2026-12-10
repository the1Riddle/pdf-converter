"""Reconstruct aligned cells from Poppler text runs in PDF content order."""
from bisect import bisect_right
from xml.etree import ElementTree as ET
import re

from doc_page_extractor.types import Layout, LayoutKind


def table_layouts(elements, bounds, monospace=()):
    """Use a numbered caption or bold header as evidence of a table."""
    runs = [(el, bounds(el), "".join(el.itertext()).strip()) for el in elements]
    index = 0
    while index < len(runs):
        element, _, text = runs[index]
        caption = re.match(r"^Table\s+[\w.-]+[.:]\s", text, re.I)
        first = index + 1 if caption else index
        if first >= len(runs) or (not caption and (element.find("b") is None or element.get("font") in monospace)):
            index += 1
            continue
        result = _read_table(runs, first, bool(caption))
        if result is None:
            index += 1
            continue
        layout, index = result
        yield layout


def _read_table(runs, first, captioned):
    _, (x0, y0, _, bottom), _ = runs[first]
    height = max(1, bottom - y0)
    tolerance = max(2, round(height * 0.22))
    # Cell starts recur on the first baseline. Inline font changes within a
    # cell have little or no horizontal gap.
    columns = []
    last_right = None
    bold_header = True
    for el, (x, y, right, _), _ in runs[first:]:
        if y > y0 + 4 * height or y < y0 - tolerance:
            break
        if abs(y - y0) <= tolerance:
            bold_header = bold_header and el.find("b") is not None
            if last_right is None or x - last_right > height * 0.5:
                if not captioned and el.find("b") is None:
                    return None
                columns.append(x)
            last_right = right
    # A header may omit the label above its row-name column.
    for _, (x, y, right, _), _ in runs[first:]:
        if y > y0 + 2 * height:
            break
        if y > y0 + tolerance and right < x0 - tolerance:
            columns.insert(0, x)
            x0 = x
            break
    if len(columns) < 2:
        return None

    rows = []
    last_column = -1
    right_edge = x0
    end = first
    previous_top = y0
    previous_right = x0
    while end < len(runs):
        _, (left, top, right, lower), text = runs[end]
        column = bisect_right(columns, left + tolerance) - 1
        if (column < 0 or top > bottom + 1.5 * height or top < y0 - tolerance
                or (column + 1 < len(columns) and right > columns[column + 1] + tolerance)):
            break
        # Fused header strings can hide multiple columns in the PDF text.
        # Do not put widely separated values from a single baseline in one cell.
        if column == last_column and abs(top - previous_top) <= tolerance and left - previous_right > height:
            return None
        if column < last_column and (column != 0 or abs(left - x0) > tolerance):
            break
        if not rows or column < last_column:
            rows.append([[] for _ in columns])
        rows[-1][column].append(text)
        bottom = max(bottom, lower)
        right_edge = max(right_edge, right)
        last_column = column
        previous_top, previous_right = top, right
        end += 1
    if len(rows) < 2 or any(not any(row) for row in rows) or not all(any(col) for col in zip(*rows)):
        return None
    table = ET.Element("table")
    for index, row in enumerate(rows):
        tr = ET.SubElement(table, "tr")
        for pieces in row:
            ET.SubElement(tr, "th" if index == 0 and bold_header else "td").text = " ".join(pieces)
    html = ET.tostring(table, encoding="unicode")
    return Layout(det=(x0, y0, right_edge, bottom), html=html, text=html,
                  type="table", kind=LayoutKind.TABLE), end
