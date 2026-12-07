"""Detect closed rectangular grids on scanned pages and assign OCR words to cells."""
from bisect import bisect_right
from itertools import groupby
import re
from xml.etree import ElementTree as ET

from PIL import Image
from doc_page_extractor.types import Layout, LayoutKind


def _lines(image):
    # Group adjacent pixels of one printed rule; allow a little scanning jitter.
    groups = {}
    minimum = max(16, image.width // 12)
    pattern = re.compile(b"\x00{%d,}" % minimum)
    pixels = image.tobytes()
    for y in range(image.height):
        row = pixels[y * image.width:(y + 1) * image.width]
        for match in pattern.finditer(row):
            left, right = match.start(), match.end() - 1
            key = (left // 4, right // 4)
            groups.setdefault(key, []).append((y, left, right))
    lines = []
    for group in groups.values():
        for _, connected in groupby(enumerate(group), lambda item: item[1][0] - item[0]):
            run = [value for _, value in connected]
            y, left, right = run[len(run) // 2]
            lines.append((y, left, right))
    return lines


def _centers(positions):
    groups = []
    for position in positions:
        if groups and position - groups[-1][-1] <= 4:
            groups[-1].append(position)
        else:
            groups.append([position])
    return [round(sum(group) / len(group)) for group in groups]


def ruled_grids(image, excluded):
    gray = image.convert("L")
    gray.thumbnail((1200, 1200))
    mask = gray.point(lambda v: 0 if v < 205 else 255)
    horizontal = sorted(_lines(mask))
    vertical = sorted(_lines(mask.transpose(Image.Transpose.TRANSPOSE)))
    grids = []
    for candidate, top, bottom in vertical:
        xs = [x for x, y0, y1 in vertical if abs(top - y0) <= 3 and abs(bottom - y1) <= 3]
        if len(xs) < 3 or xs[0] != candidate:
            continue
        xs = _centers(xs)
        if len(xs) < 3:
            continue
        left = xs[0]
        # Require a continuous top and bottom border and internal row rules.
        ys = [y for y, x0, x1 in horizontal if top - 3 <= y <= bottom + 3
              and abs(left - x0) <= 3 and abs(xs[-1] - x1) <= 3]
        ys = _centers(ys)
        if len(ys) < 3 or abs(top - ys[0]) > 3 or abs(bottom - ys[-1]) > 3:
            continue
        if min(b - a for a, b in zip(xs, xs[1:])) < 8 or min(b - a for a, b in zip(ys, ys[1:])) < 6:
            continue
        xx = [round(x * image.width / gray.width) for x in xs]
        yy = [round(y * image.height / gray.height) for y in ys]
        if any(max(xx[0], x) < min(xx[-1], x2) and max(yy[0], y) < min(yy[-1], y2)
               for x, y, x2, y2 in excluded):
            continue
        grids.append((xx, yy))
    return grids


def grid_layouts(grids, words):
    remaining = list(words)
    layouts = []
    for xs, ys in grids:
        cells = [[[] for _ in xs[1:]] for _ in ys[1:]]
        outside = []
        for word in remaining:
            x = int(word["left"]) + int(word["width"]) / 2
            y = int(word["top"]) + int(word["height"]) / 2
            if xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]:
                cells[bisect_right(ys, y) - 1][bisect_right(xs, x) - 1].append(word["text"])
            else:
                outside.append(word)
        if sum(any(row) for row in cells) < 2 or sum(any(col) for col in zip(*cells)) < 2:
            continue
        table = ET.Element("table")
        for row in cells:
            tr = ET.SubElement(table, "tr")
            for words_in_cell in row:
                ET.SubElement(tr, "td").text = " ".join(words_in_cell)
        html = ET.tostring(table, encoding="unicode")
        layouts.append(Layout(det=(xs[0], ys[0], xs[-1], ys[-1]), html=html, text=html,
                              type="table", kind=LayoutKind.TABLE))
        remaining = outside
    return layouts, remaining
