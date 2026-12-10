"""Recover code spacing and PDF link labels from Poppler's positioned text."""
from statistics import median
from xml.etree import ElementTree as ET
import re

from doc_page_extractor.types import Layout, LayoutKind


def monospace_fonts(page):
    return {font.get("id") for font in page.findall("fontspec")
            if re.search("mono|courier|consolas|menlo|inconsolata", font.get("family", ""), re.I)}


def native_rich_layouts(page, bounds, excluded, mono):
    lines = []
    for el in page.findall("text"):
        x, y, right, bottom = bounds(el)
        if any(max(x, a) < min(right, c) and max(y, b) < min(bottom, d) for a, b, c, d in excluded):
            lines.append([])
            continue
        # Poppler emits syntax colours and link spans as separate runs.
        if not (lines and lines[-1] and abs(lines[-1][-1][1][1] - y) <= (bottom-y)*.25
                and -(bottom-y)*.2 <= x-lines[-1][-1][1][2] <= (bottom-y)*1.5):
            lines.append([])
        lines[-1].append((el, (x, y, right, bottom)))
    code = []
    def emit_code():
        indent = min(box[0] for _, box, _ in code)
        step = median(pitch for _, _, pitch in code)
        parts = []
        gaps = [b[1][1] - a[1][1] for a, b in zip(code, code[1:])]
        spacing = median(gaps) if gaps else 1
        previous = None
        for text, box, _ in code:
            if previous and box[1] - previous[1] > 1.65 * spacing:
                parts.append("")
            parts.append(" " * max(0, round((box[0]-indent)/step)) + text)
            previous = box
        return Layout(det=(indent, code[0][1][1], max(box[2] for _, box, _ in code), code[-1][1][3]),
                      type="native-code", kind=LayoutKind.TEXT, text="\n".join(parts))

    for line in [*lines, []]:
        is_code = line and all(el.get("font") in mono for el, _ in line)
        if code and (not is_code or not 0 < line[0][1][1]-code[-1][1][1] <= 3*(code[-1][1][3]-code[-1][1][1])):
            yield emit_code()
            code.clear()
        if not line:
            continue
        box = (line[0][1][0], min(b[1] for _, b in line), line[-1][1][2], max(b[3] for _, b in line))
        if is_code:
            pieces = []
            pitches = [(b[2]-b[0])/len(t) for el, b in line if (t := "".join(el.itertext())) and b[2] > b[0]]
            pitch = max(1, median(pitches)) if pitches else 1
            last = box[0]
            for el, b in line:
                pieces.append(" " * max(0, round((b[0]-last)/pitch)) + "".join(el.itertext()))
                last = b[2]
            code.append(("".join(pieces), box, pitch))
        elif any(el.find(".//a") is not None or re.search(r"(?:https?://|www\.)", "".join(el.itertext()), re.I)
                 for el, _ in line):
            root = ET.Element("line")
            def append(value):
                if len(root):
                    root[-1].tail = (root[-1].tail or "") + value
                else:
                    root.text = (root.text or "") + value
            def copy(el):
                href = el.get("href", "")
                internal = re.fullmatch(r"layout\.html#([1-9][0-9]*)", href)
                if el.tag == "a" and (internal or re.match(r"https?://", href, re.I)):
                    dest = "#pconv-target-" + internal[1] if internal else href
                    ET.SubElement(root, "a", href=dest).text = "".join(el.itertext())
                else:
                    append(el.text or "")
                    for child in el:
                        copy(child)
                        append(child.tail or "")
            last = box[0]
            for el, b in line:
                if b[0]-last > (box[3]-box[1])*.18:
                    append(" ")
                copy(el)
                last = b[2]
            yield Layout(det=box, type="native-links", kind=LayoutKind.TEXT,
                         text=ET.tostring(root, encoding="unicode"))
