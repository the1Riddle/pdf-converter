"""CPU OCR using Tesseract's word boxes in rendered page pixels."""
from collections import Counter
import csv
from itertools import chain, groupby
from statistics import median
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from doc_page_extractor.structure import build_structured_page
from doc_page_extractor.types import Layout, LayoutKind, OCRPageResult

from ..metering import check_aborted
from ..runtime import run_subprocess_sync
from ..bullets import BULLET_PREFIX
from .bookmark_headings import bookmark_headings
from .code_listings import CodeLine, listing_layout, listing_ranges
from .native_bullets import bullet_layouts
from .native_references import annotated_ranges, monospace_fonts, native_rich_layouts
from .native_tables import table_layouts
from .printed_contents import number_column, contents_layout
from .printed_index import index_layouts
from .scanned_layout import scan_chapter, scanned_figures
from .poppler import PopplerDocument
from .ruled_tables import grid_layouts, ruled_grids
from PIL import ImageDraw


def check_tesseract(language="eng"):
    try:
        result = subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                                text=True, encoding="utf-8", check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Install Tesseract OCR and its language data, then rerun setup.") from error
    for lang in language.split("+"):
        if lang not in result.stdout.splitlines():
            raise ValueError(f"Install the Tesseract language pack {lang}.traineddata and rerun setup.")


def paragraph_layouts(stream):
    return _ocr_layouts(_word_rows(stream))


def _word_rows(stream):
    rows = csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
    return (row for row in rows if row["level"] == "5" and row["text"].strip())


def _ocr_layouts(words):
    # A listing can span several Tesseract paragraphs in the same text block.
    for _, block in groupby(words, lambda row: row["block_num"]):
        rows = [list(group) for _, group in groupby(block, lambda row: (row["par_num"], row["line_num"]))]
        lines = []
        for tokens in rows:
            left = min(int(t["left"]) for t in tokens)
            top = min(int(t["top"]) for t in tokens)
            right = max(int(t["left"]) + int(t["width"]) for t in tokens)
            bottom = max(int(t["top"]) + int(t["height"]) for t in tokens)
            # Ink boxes omit glyph side bearings. The distance between word
            # starts includes those bearings and the separating space.
            advances = [(int(b["left"]) - int(a["left"])) / (len(a["text"]) + 1)
                        for a, b in zip(tokens, tokens[1:])]
            pitch = median(advances or [int(tokens[0]["width"]) / len(tokens[0]["text"])])
            lines.append(CodeLine(" ".join(t["text"] for t in tokens), (left, top, right, bottom), pitch))
        cursor = 0
        for start, stop in listing_ranges(lines):
            yield from _paragraphs(chain.from_iterable(rows[cursor:start]))
            yield listing_layout(lines[start:stop])
            cursor = stop
        yield from _paragraphs(chain.from_iterable(rows[cursor:]))


def _paragraphs(words):
    for _, paragraph in groupby(words, lambda row: (row["block_num"], row["par_num"])):
        lines = []
        boxes = []
        for _, line in groupby(paragraph, lambda row: row["line_num"]):
            tokens = []
            line_boxes = []
            for row in line:
                tokens.append(row["text"])
                x, y = int(row["left"]), int(row["top"])
                line_boxes.append((x, y, x + int(row["width"]), y + int(row["height"])))
            text = " ".join(tokens)
            if lines and BULLET_PREFIX.match(text):
                yield _text_layout(lines, boxes)
                lines, boxes = [], []
            lines.append(text)
            boxes.extend(line_boxes)
        yield _text_layout(lines, boxes)


def _text_layout(lines, boxes):
    left, top, right, bottom = zip(*boxes)
    return Layout(det=(min(left), min(top), max(right), max(bottom)), text="\n".join(lines),
                  type="text", kind=LayoutKind.TEXT)


def chapter_opening(elements, outline, bounds, sizes, body_size, height):
    """Group a chapter marker and its display title before page layout analysis."""
    visible = sorted((el for el in elements if "".join(el.itertext()).strip()),
                     key=lambda el: (bounds(el)[1], bounds(el)[0]))
    if not visible:
        return None, ()
    marker = visible[0]
    match = re.fullmatch(r"chapter\s+(\d+)[.:]?", "".join(marker.itertext()).strip(), re.I)
    if not match or bounds(marker)[1] > height * .35:
        return None, ()
    name = f"Chapter {match[1]}"
    bookmark = next((title for title in outline
                     if re.match(re.escape(name) + r"(?:[.:\s]|$)", title, re.I)), None)
    claimed = [marker]
    title = []
    marker_box = bounds(marker)
    previous = marker_box
    for el in visible[1:]:
        box = bounds(el)
        font_size = sizes.get(el.get("font"), 0)
        if (font_size < 1.25 * body_size or box[1] - previous[3] > 2 * (previous[3] - previous[1])
                or (title and el.get("font") != claimed[-1].get("font"))):
            break
        title.append("".join(el.itertext()).strip())
        claimed.append(el)
        previous = box
    if not bookmark:
        marker_size = sizes.get(marker.get("font"), 0)
        if marker_size < 1.15 * body_size:
            return None, ()
        # An isolated display-size marker can be the entire chapter opener.
        if not title and (marker_size < 1.5 * body_size or marker_box[1] < .08 * height):
            return None, ()
    label = " ".join(title)
    if bookmark:
        label = bookmark[len(name):].lstrip(" .:–-")
    boxes = [bounds(el) for el in claimed]
    box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
           max(b[2] for b in boxes), max(b[3] for b in boxes))
    return Layout(det=box, text=f"{name}: {label}" if label else name,
                  type="native-chapter", kind=LayoutKind.TITLE), claimed


def embedded_page_layouts(pdf_path, page_index, size, poppler_path, aborted, rendered=None):
    """Locate embedded figures, captions and prominent headings in rendered coordinates."""
    command = str(poppler_path / "pdftohtml") if poppler_path else "pdftohtml"
    with TemporaryDirectory(prefix="pconv-figures-") as directory:
        target = Path(directory) / "layout.xml"
        try:
            run_subprocess_sync(command, "-q", "-xml", "-f", str(page_index), "-l", str(page_index),
                                str(pdf_path.resolve()), str(target), aborted=aborted)
            document = ElementTree.parse(target)
            page = document.find("page")
        except (OSError, RuntimeError, ElementTree.ParseError):
            return []
    if page_index == 1 and page is not None and any(
        (item.text or "").strip().casefold() in {"cover", "front cover"}
        for item in document.findall(".//outline/item[@page='1']")
    ):
        # Cover artwork can combine several images, vector shapes and text.
        return [Layout(det=(0, 0, *size), type="image", kind=LayoutKind.IMAGE, text=None)]
    if page is None:
        return []
    width, height = size
    pw, ph = int(page.attrib["width"]), int(page.attrib["height"])
    if min(pw, ph) <= 0 or abs((pw / ph) / (width / height) - 1) > 0.01:
        return []
    def bounds(element):
        x, y, w, h = (int(element.attrib[key]) for key in ("left", "top", "width", "height"))
        return (max(0, round(x * width / pw)), max(0, round(y * height / ph)),
                min(width, round((x + w) * width / pw)), min(height, round((y + h) * height / ph)))

    scan = False
    figures = {}
    for element in page.findall("image"):
        box = bounds(element)
        left, top, right, bottom = box
        # Leave page-sized scans to OCR, including scans with an invisible text layer.
        if (right - left) * (bottom - top) > width * height * 0.8:
            scan = True
        elif min(right - left, bottom - top) >= 16:
            figures[box] = Layout(det=box, text=None, type="image", kind=LayoutKind.IMAGE)

    layouts = list(figures.values())
    text_elements = page.findall("text")
    if not any("".join(el.itertext()).strip() for el in text_elements):
        # Many publishers bookmark the cover under the book title. Keep
        # full-page scans eligible for OCR elsewhere.
        root_title = document.find("./outline/item[@page='1']")
        if page_index == 1 and not layouts and page.find("image") is not None and root_title is not None:
            title = PopplerDocument(pdf_path, poppler_path, aborted).info.get("Title", "").strip()
            if title and title.casefold() == (root_title.text or "").strip().casefold():
                return [Layout(det=(0, 0, *size), type="image", kind=LayoutKind.IMAGE, text=None)]
        if scan and rendered is not None:
            # A full-bleed color cover may store the background, lettering and
            # central panel in different layers. Preserve their composition.
            if page_index == 1 and rendered.mode == "RGB":
                corners = [rendered.getpixel((x, y)) for x in (0, width - 1) for y in (0, height - 1)]
                if all(max(c) - min(c) > 40 for c in corners):
                    return [Layout(det=(0, 0, *size), type="image", kind=LayoutKind.IMAGE, text=None)]
            grids = ruled_grids(rendered, [item.det for item in layouts])
            return scanned_figures(rendered, layouts, grids)
        return layouts
    mono = monospace_fonts(page)
    tables = list(table_layouts(text_elements, bounds, mono))
    layouts.extend(tables)
    bullets = list(bullet_layouts(text_elements, bounds, [layout.det for layout in layouts]))
    layouts.extend(bullets)
    sizes = {font.get("id"): float(font.get("size")) for font in page.findall("fontspec")}
    usage = Counter()
    for element in text_elements:
        usage[sizes.get(element.get("font"), 0)] += len("".join(element.itertext()).strip())
    body_size = usage.most_common(1)[0][0]
    outline = [" ".join((item.text or "").split())
               for item in document.findall(f".//outline/item[@page='{page_index}']")]
    families = {font.get("id"): font.get("family", "") for font in page.findall("fontspec")}
    claimed = set()
    for heading, elements in bookmark_headings(text_elements, outline, bounds, sizes, families, body_size):
        layouts.append(heading)
        claimed.update(elements)
    if not claimed:
        chapter, elements = chapter_opening(text_elements, outline, bounds, sizes, body_size, height)
        if chapter:
            layouts.append(chapter)
            claimed.update(elements)
    for element in text_elements:
        if element in claimed:
            continue
        text = "".join(element.itertext()).strip()
        box = bounds(element)
        if any(t.det[0] <= box[0] and t.det[1] <= box[1] and box[2] <= t.det[2] and box[3] <= t.det[3] for t in (*tables, *bullets)):
            continue
        bold = element.find("b")
        if (bold is not None and element.get("font") not in mono and text and "".join(bold.itertext()).strip() == text
                and body_size > 0 and sizes.get(element.get("font"), 0) >= 1.35 * body_size):
            box = bounds(element)
            if box[2] > box[0] and box[3] > box[1]:
                layouts.append(Layout(det=box, text=text, type="title", kind=LayoutKind.TITLE))
            continue
        if not re.match(r"^(?:Figure|Fig\.)\s+[A-Z0-9]+(?:[.\-–][A-Z0-9]+)*[.:]\s+", text, re.I):
            continue
        box = bounds(element)
        left, top, right, bottom = box
        if right <= left or bottom <= top:
            continue
        if any(0 <= top - fig_bottom <= 2 * (bottom - top) and left < fig_right and right > fig_left
               for fig_left, _, fig_right, fig_bottom in figures):
            layouts.append(Layout(det=box, text=text, type="text", kind=LayoutKind.TEXT))
    ranges = annotated_ranges(pdf_path, page_index, size) if page.find(".//a") is not None else []
    layouts.extend(native_rich_layouts(page, bounds, [layout.det for layout in layouts], mono, ranges))
    return layouts


def recognize_page(image, context, native_layouts=(), language="eng"):
    check_aborted(context.check_aborted)
    directory = Path(context.output_dir_path)
    source = directory / "page.png"
    grids = ruled_grids(image, [layout.det for layout in native_layouts])
    if native_layouts or grids:
        with image.copy() as text_image:
            for layout in native_layouts:
                text_image.paste("white", layout.det)
            draw = ImageDraw.Draw(text_image)
            stroke = max(3, round(max(image.size) / 200))
            for xs, ys in grids:
                for x in xs:
                    draw.line((x, ys[0], x, ys[-1]), fill="white", width=stroke)
                for y in ys:
                    draw.line((xs[0], y, xs[-1], y), fill="white", width=stroke)
            text_image.save(source)
    else:
        image.save(source)
    output = directory / "page"
    _run_tesseract(source, output, language, context)
    with (directory / "page.tsv").open(encoding="utf-8", newline="") as stream:
        scanned_tables, remaining = grid_layouts(
            grids, _word_rows(stream), arabic_scan_size=image.size if "ara" in language.split("+") else None,
        )
        if not native_layouts and not grids:
            index = index_layouts(remaining, image.size)
            if index is not None:
                return OCRPageResult(layouts=index, source="tesseract",
                                     structured=build_structured_page(index))
        if not native_layouts and not grids and number_column(remaining, image.width) is not None:
            # Column-based segmentation often reads all the labels first and
            # all the folios last. Re-read a candidate as a block of lines.
            _run_tesseract(source, output, language, context, "--psm", "6")
            with output.with_suffix(".tsv").open(encoding="utf-8", newline="") as line_stream:
                contents = contents_layout(
                    list(_word_rows(line_stream)), image.size,
                    lambda word: _read_folio(image, word, directory, language, context),
                )
            if contents is not None:
                return OCRPageResult(layouts=[contents], source="tesseract",
                                     structured=build_structured_page([contents]))
        if not any(item.type == "native-chapter" for item in native_layouts):
            chapter, remaining = scan_chapter(remaining, image.size)
            if chapter:
                native_layouts = [*native_layouts, chapter]
        layouts = list(_ocr_layouts(remaining))
    # Insert figures before the next lower text block in their column, keeping
    # Tesseract's ordering of text blocks intact for multi-column documents.
    for layout in sorted([*native_layouts, *scanned_tables], key=lambda item: (item.det[1], item.det[0])):
        left, top, right, bottom = layout.det
        position = len(layouts)
        for i, item in enumerate(layouts):
            x, y, x2, y2 = item.det
            below = y >= top and (layout.type == "native-chapter" or (x < right and x2 > left))
            beside = (layout.kind == LayoutKind.IMAGE and item.kind == LayoutKind.TEXT
                      and (right <= x or left >= x2)
                      and min(bottom, y2) - max(top, y) >= 0.5 * min(bottom - top, y2 - y))
            if below or beside:
                position = i
                break
        layouts.insert(position, layout)
    return OCRPageResult(layouts=layouts, source="tesseract", structured=build_structured_page(layouts))


def _run_tesseract(source, output, language, context, *options):
    with subprocess.Popen(["tesseract", str(source), str(output), "-l", language, *options, "tsv"],
                          stderr=subprocess.PIPE, encoding="utf-8", errors="replace") as process:
        try:
            while True:
                check_aborted(context.check_aborted)
                try:
                    _, stderr = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if process.returncode:
            raise RuntimeError(f"Tesseract failed: {stderr.strip()}")


def _read_folio(image, word, directory, language, context):
    """Recheck an isolated, unreadable token in the printed page-number column."""
    x, y, width, height = (int(word[k]) for k in ("left", "top", "width", "height"))
    pad = max(4, height // 2)
    box = (max(0, x - pad), max(0, y - pad),
           min(image.width, x + width + pad), min(image.height, y + height + pad))
    source, output = directory / "folio.png", directory / "folio"
    with image.crop(box) as crop:
        crop.save(source)
    _run_tesseract(source, output, language, context, "--psm", "7", "-c",
                   "tessedit_char_whitelist=0123456789٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹")
    with output.with_suffix(".tsv").open(encoding="utf-8", newline="") as stream:
        return "".join(w["text"] for w in _word_rows(stream))
