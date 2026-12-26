"""Recover display headings and connected illustrations from scanned pages."""
import re
from statistics import median

from PIL import Image, ImageFilter
from doc_page_extractor.types import Layout, LayoutKind


def _components(mask):
    """Bounding boxes of 8-connected ink, using runs rather than individual pixels."""
    pixels = mask.tobytes()
    parents, runs = [], []
    previous = []
    width = mask.width

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    ink = re.compile(b"\xff+")
    for y in range(mask.height):
        current = []
        j = 0
        for match in ink.finditer(pixels[y * width:(y + 1) * width]):
            left, right = match.span()
            while j < len(previous) and previous[j][1] < left:
                j += 1
            label = len(parents)
            parents.append(label)
            k = j
            while k < len(previous) and previous[k][0] <= right:
                parents[root(previous[k][2])] = label
                k += 1
            current.append((left, right, label))
            runs.append((left, y, right, label))
        previous = current
    boxes = {}
    for left, y, right, label in runs:
        box = boxes.setdefault(root(label), [left, y, right, y + 1])
        box[0] = min(box[0], left)
        box[2] = max(box[2], right)
        box[3] = y + 1
    return boxes.values()


def _intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def scanned_figures(image, embedded, grids):
    """Combine embedded color layers with line art visible in the composited scan."""
    gray = image.convert("L")
    gray.thumbnail((1100, 1100), Image.Resampling.LANCZOS)
    mask = gray.point(lambda v: 255 if v < 176 else 0)
    # Close small breaks in printed frames and outlines.
    mask = mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    w, h = gray.size
    sx, sy = image.width / w, image.height / h
    tables = [(xs[0], ys[0], xs[-1], ys[-1]) for xs, ys in grids]
    # Small disconnected strokes may be part of a diagram or calligraphy.
    # Ordinary body glyphs are too short to seed or bridge these groups.
    groups = [(layout.det, True, 1) for layout in embedded]
    for x, y, r, b in _components(mask):
        if r - x < .018 * w or b - y < .030 * h or (r - x) * (b - y) > .82 * w * h:
            continue
        box = (max(0, int((x - 2) * sx)), max(0, int((y - 2) * sy)),
               min(image.width, round((r + 2) * sx)), min(image.height, round((b + 2) * sy)))
        if any(_intersects(box, table) for table in tables):
            continue
        groups.append((box, False, 1))

    result = []
    while groups:
        box, embedded_seed, count = groups.pop()
        while True:
            x, y, r, b = box
            nearby = (x - .025 * image.width, y - .018 * image.height,
                      r + .025 * image.width, b + .018 * image.height)
            neighbors = [item for item in groups if _intersects(nearby, item[0])]
            if not neighbors:
                break
            groups = [item for item in groups if item not in neighbors]
            regions = [box, *(item[0] for item in neighbors)]
            box = (min(z[0] for z in regions), min(z[1] for z in regions),
                   max(z[2] for z in regions), max(z[3] for z in regions))
            embedded_seed |= any(item[1] for item in neighbors)
            count += sum(item[2] for item in neighbors)
        # An isolated ornamental capital at the start of prose is text.
        if embedded_seed or (box[2] - box[0] >= .1 * image.width
                             and box[3] - box[1] >= (.06 if count > 1 else .095) * image.height):
            result.append(Layout(det=box, text=None, type="image", kind=LayoutKind.IMAGE))
    return result


def _line_box(words):
    return (min(int(w["left"]) for w in words), min(int(w["top"]) for w in words),
            max(int(w["left"]) + int(w["width"]) for w in words),
            max(int(w["top"]) + int(w["height"]) for w in words))


def scan_chapter(words, size):
    """Claim a standalone chapter marker and the display lines immediately below it."""
    width, height = size
    rows = {}
    for word in words:
        rows.setdefault((word["block_num"], word["par_num"], word["line_num"]), []).append(word)
    lines = sorted(((_line_box(row), " ".join(w["text"] for w in row), row) for row in rows.values()),
                   key=lambda item: (item[0][1], item[0][0]))
    heights = [int(w["height"]) for w in words if len(w["text"]) >= 3]
    if not heights:
        return None, words
    body = median(heights)
    # A folio above the opening is common. Directory entries and running
    # headers must not open chapters in the middle of a page.
    for i, (box, label, row) in enumerate(lines):
        if box[1] > .33 * height:
            break
        match = re.fullmatch(r"chapter\s*(\d+|[ivxlcdm]+)[.:]?", label, re.I)
        if not match:
            if re.fullmatch(r"[\d\W]+", label):
                continue
            break
        claimed = list(row)
        title = []
        bound = box
        for nxt, value, tokens in lines[i + 1:]:
            x, y, right, _ = nxt
            glyph = median(int(w["height"]) for w in tokens)
            centered = abs((x + right) - (box[0] + box[2])) < width * .16
            aligned = abs(x - box[0]) < 1.5 * body or centered
            if (not aligned or y < bound[1] or y - bound[3] > 2.5 * body
                    or glyph < 1.20 * body or len(value) > 100 or re.search(r"\s\d+$", value)):
                break
            title.append(value)
            claimed.extend(tokens)
            bound = nxt
        if title:
            ids = {id(w) for w in claimed}
            layout = Layout(det=_line_box(claimed), text=f"Chapter {match[1]}: {' '.join(title)}",
                            type="native-chapter", kind=LayoutKind.TITLE)
            return layout, [w for w in words if id(w) not in ids]
        break
    return None, words
