"""Recover code spacing and PDF link labels from Poppler's positioned text."""
from collections import defaultdict
from statistics import median
from xml.etree import ElementTree as ET
import re

from doc_page_extractor.types import Layout, LayoutKind

from .code_listings import CodeLine, has_code_syntax, listing_layout, listing_ranges


def monospace_fonts(page):
    fixed = {font.get("id") for font in page.findall("fontspec")
             if re.search("mono|courier|consolas|menlo|inconsolata", font.get("family", ""), re.I)}
    samples = defaultdict(list)
    for el in page.findall("text"):
        font = el.get("font")
        text = "".join(el.itertext())
        width = int(el.get("width", 0))
        if font not in fixed and width > 0 and len(text.strip()) >= 3:
            samples[font].append((text, width))
    for font, runs in samples.items():
        # Poppler rounds each run's width to a whole pixel. Require one
        # advance to explain differently sized runs, including a code line.
        if len({len(text) for text, _ in runs}) < 3 or not any(has_code_syntax(text) for text, _ in runs):
            continue
        pitch = sum(width for _, width in runs) / sum(len(text) for text, _ in runs)
        if all(abs(width - pitch * len(text)) <= 1 for text, width in runs):
            fixed.add(font)
    return fixed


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
        if el.get("font") in mono and not "".join(el.itertext()).strip():
            continue
        if any(max(x, a) < min(right, c) and max(y, b) < min(bottom, d) for a, b, c, d in excluded):
            lines.append([])
            continue
        # Poppler emits syntax colours and link spans as separate runs.
        same_line = False
        if lines and lines[-1]:
            previous, (_, last_y, last_right, last_bottom) = lines[-1][-1]
            height = max(bottom - y, last_bottom - last_y)
            gap = x - last_right
            # Font changes also change the top of the bounding box. Comparing
            # vertical centers keeps inline code and the surrounding prose together.
            aligned = abs((last_y + last_bottom) - (y + bottom)) <= height * .55
            same_line = aligned and -height * .2 <= gap <= height * 1.5
            if aligned and previous.get("font") in mono and el.get("font") in mono:
                # A justified listing can spread a tag and its attributes
                # across the entire measure, even emit them right-to-left.
                left_run, right_run = sorted((previous, el), key=lambda run: bounds(run)[0])
                preceding = "".join(left_run.itertext())
                following = "".join(right_run.itertext()).lstrip()
                same_line |= (preceding[-1:].isspace() or following.startswith(("#", "//"))
                              or abs(bounds(right_run)[0] - bounds(left_run)[2]) <= height * 1.5)
        if not same_line:
            lines.append([])
        lines[-1].append((el, (x, y, right, bottom)))
    for line in lines:
        line.sort(key=lambda run: run[1][0])
    measured = [_measure_line(line, mono) if line else None for line in lines]
    covered = set()
    for start, stop in listing_ranges(measured):
        yield listing_layout(measured[start:stop])
        covered.update(range(start, stop))
    for index, line in enumerate(lines):
        if not line or index in covered:
            continue
        box = measured[index].box
        if any(el.find(".//a") is not None or re.search(r"(?:https?://|www\.)", "".join(el.itertext()), re.I)
               for el, _ in line) or any(box[1] <= y <= box[3] and left < box[2] and right > box[0]
                                         for left, y, right, _, _ in ranges):
            yield Layout(det=box, type="native-links", kind=LayoutKind.TEXT,
                         text=linked_line(line, ranges, box))


def _measure_line(line, mono):
    runs = [("".join(el.itertext()), b) for el, b in line]
    box = (line[0][1][0], min(b[1] for _, b in line), line[-1][1][2], max(b[3] for _, b in line))
    pitches = [(b[2] - b[0]) / len(text) for text, b in runs if text and b[2] > b[0]]
    pitch = max(1, median(pitches)) if pitches else 1
    pieces = []
    last = box[0]
    for text, b in runs:
        pieces.append(" " * max(0, round((b[0] - last) / pitch)) + text)
        last = b[2]
    return CodeLine("".join(pieces), box, pitch, all(el.get("font") in mono for el, _ in line))
