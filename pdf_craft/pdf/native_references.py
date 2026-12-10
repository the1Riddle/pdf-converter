"""Recover code spacing and PDF link labels from Poppler's positioned text."""
from statistics import median
from xml.etree import ElementTree as ET
import re

from doc_page_extractor.types import Layout, LayoutKind


def monospace_fonts(page):
    return {font.get("id") for font in page.findall("fontspec")
            if re.search("mono|courier|consolas|menlo|inconsolata", font.get("family", ""), re.I)}


def annotated_ranges(path, page_index, size):
    """Read annotation geometry and glyph selections in the same PDF coordinate system."""
    from PySide6.QtCore import QModelIndex
    from PySide6.QtPdf import QPdfDocument, QPdfLinkModel

    doc = QPdfDocument()
    if doc.load(str(path)) != QPdfDocument.Error.None_:
        return []
    number = page_index - 1
    dimensions = doc.pagePointSize(number)
    if dimensions.isEmpty():
        return []
    sx, sy = size[0] / dimensions.width(), size[1] / dimensions.height()
    model = QPdfLinkModel()
    model.setDocument(doc)
    model.setPage(number)
    annotations = []
    for row in range(model.rowCount(QModelIndex())):
        link = model.data(model.index(row, 0), QPdfLinkModel.Role.Link.value)
        href = link.url().toString()
        if not href and link.page() >= 0:
            href = f"#pconv-target-{link.page() + 1}"
        elif not re.match(r"https?://", href, re.I):
            continue
        annotations.extend((rect, href) for rect in link.rectangles())
    if not annotations:
        return []

    result = []
    offset = 0
    for line in doc.getAllText(number).text().splitlines(keepends=True):
        length = len(line.rstrip("\r\n"))
        bounds = doc.getSelectionAtIndex(number, offset, length).boundingRectangle()
        candidates = [(rect, href) for rect, href in annotations if rect.intersects(bounds)]
        if candidates:
            chars = [doc.getSelectionAtIndex(number, offset + i, 1) for i in range(length)]
            for rect, href in candidates:
                selected = [c for c in chars if rect.contains(c.boundingRectangle().center())]
                label = "".join(c.text() for c in selected).strip()
                if label:
                    result.append((max(rect.left(), bounds.left()) * sx, bounds.center().y() * sy,
                                   min(rect.right(), bounds.right()) * sx, label, href))
        offset += len(line)
    return sorted(result)


def linked_line(line, ranges, box):
    text = ""
    last = box[0]
    for element, bounds in line:
        if bounds[0] - last > (box[3] - box[1]) * .18:
            text += " "
        text += "".join(element.itertext())
        last = bounds[2]

    root = ET.Element("line")
    end = 0
    for left, y, right, label, href in ranges:
        if not (box[1] <= y <= box[3] and left < box[2] and right > box[0]):
            continue
        pattern = r"\s+".join(re.escape(word) for word in label.split())
        matches = list(re.compile(pattern).finditer(text, end))
        if not matches:
            continue
        # Repeated labels on one line are distinguished by horizontal position.
        fraction = (left - box[0]) / max(1, box[2] - box[0])
        match = min(matches, key=lambda m: abs(m.start() - len(text) * fraction))
        gap = text[end:match.start()]
        if len(root):
            root[-1].tail = gap
        else:
            root.text = gap
        ET.SubElement(root, "a", href=href).text = match[0]
        end = match.end()
    if len(root):
        root[-1].tail = text[end:]
    else:
        root.text = text
    return ET.tostring(root, encoding="unicode")


def native_rich_layouts(page, bounds, excluded, mono, ranges):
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
                 for el, _ in line) or any(box[1] <= y <= box[3] and left < box[2] and right > box[0]
                                          for left, y, right, _, _ in ranges):
            yield Layout(det=box, type="native-links", kind=LayoutKind.TEXT,
                         text=linked_line(line, ranges, box))
