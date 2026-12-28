import json
import os
import shutil
import subprocess
import sys
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw, ImageFont

from pconv_cli import config_path, main, missing_poppler
from pdf_craft import PDFCraft, PDFOptions, TesseractOCRConfig
from pdf_craft.pdf.tesseract import check_tesseract, paragraph_layouts


def test_cpu_selection_and_reinitialization(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "book.pdf"
    source.touch()
    with patch("pconv_cli.setup_poppler"), patch("pconv_cli.resolve_local_device",
            side_effect=AssertionError("unexpected GPU probe")), patch("pdf_craft.PDFCraft") as craft, \
            patch("pdf_craft.pdf.tesseract.check_tesseract") as preflight:
        assert main(["init", "--local", "--device", "cpu"]) == 0
        saved = config_path().read_text()
        assert json.loads(saved) == {"backend": "local", "engine": "tesseract", "device": "cpu"}
        craft.assert_not_called()
        args = [str(source), str(tmp_path / "book.epub")]
        assert main(args) == 0
        assert isinstance(craft.call_args.kwargs["pdf"].ocr, TesseractOCRConfig)
        preflight.side_effect = ValueError("missing language pack")
        assert main(["init", "--local", "--device", "cpu"]) == 1
        assert config_path().read_text() == saved
        for engine, device in [("deepseek-ocr", "cpu"), ("tesseract", "cuda")]:
            config_path().write_text(json.dumps({"backend": "local", "engine": engine, "device": device}))
            assert main(args) == 1


def test_missing_english_data():
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "osd\n")):
        with pytest.raises(ValueError, match="eng.traineddata"):
            check_tesseract()


def test_paragraph_order_and_pixel_bounds():
    header = "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\ttext"
    rows = [header, '5\t1\t1\t1\t20\t10\t20\t8\t"First', '5\t1\t1\t2\t10\t30\t30\t9\tcafé"',
            '5\t2\t1\t1\t60\t12\t12\t8\tLast']
    first, second = paragraph_layouts(rows)
    assert first.text == '"First\ncafé"' and first.det == (10, 10, 40, 39)
    assert second.text == "Last"
    assert list(paragraph_layouts([header])) == []


def test_real_cpu_cli_scan(tmp_path):
    if missing_poppler() or not shutil.which("tesseract"):
        pytest.skip("requires system Poppler and Tesseract")
    try:
        check_tesseract()
    except ValueError as error:
        pytest.skip(str(error))
    source = tmp_path / "scan.pdf"
    output = tmp_path / "scan.epub"
    with Image.new("RGB", (1100, 900), "white") as page:
        draw = ImageDraw.Draw(page)
        font = ImageFont.load_default(size=40)
        draw.text((100, 150), "The river flows past the village.", font=font, fill="black")
        draw.text((100, 400), "The train arrives at noon.", font=font, fill="black")
        page.save(source, resolution=150)
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path))
    command = [sys.executable, "-c", "from pconv_cli import main; raise SystemExit(main())"]
    subprocess.run([*command, "init", "--local", "--device", "cpu"], env=env, check=True)
    result = subprocess.run([*command, str(source), str(output)], env=env, check=True, capture_output=True, text=True)
    assert result.stdout.strip() == str(output)
    assert result.stderr.count("Conversion successful.") == 1
    with ZipFile(output) as epub:
        text = " ".join(" ".join(ET.fromstring(epub.read(name)).itertext())
                        for name in epub.namelist() if name.endswith(".xhtml"))
    assert text.index("The river flows past the village.") < text.index("The train arrives at noon.")

    # A completed GPU page cache in a shared analysis directory must not skip CPU OCR.
    old_cache = tmp_path / "work" / "ocr"
    old_cache.mkdir(parents=True)
    (old_cache / "done").touch()
    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(
        source, tmp_path / "another.epub", analysing_path=old_cache.parent)
    assert (old_cache.parent / "tesseract-eng-v11" / "ocr" / "page_1.xml").is_file()


def test_cancel_reaps_tesseract(tmp_path):
    from types import SimpleNamespace
    from doc_page_extractor.extraction_context import AbortError
    from pdf_craft.pdf.tesseract import recognize_page
    with patch("pdf_craft.pdf.tesseract.subprocess.Popen") as popen:
        process = popen.return_value.__enter__.return_value
        process.poll.return_value = None
        checks = iter([False, True])
        context = SimpleNamespace(check_aborted=lambda: next(checks), output_dir_path=tmp_path)
        with Image.new("L", (20, 20)) as image, pytest.raises(AbortError):
            recognize_page(image, context)
        process.kill.assert_called_once()
        process.communicate.assert_called_once()


def test_embedded_figure_and_heading_in_epub(tmp_path):
    if missing_poppler() or not all(shutil.which(tool) for tool in ("tesseract", "pdftohtml")):
        pytest.skip("requires system Poppler and Tesseract")
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    source = tmp_path / "mixed.pdf"
    output = tmp_path / "mixed.epub"
    page = Canvas(str(source), pagesize=(400, 520))
    with Image.new("RGB", (100, 80), "blue") as diagram:
        page.drawImage(ImageReader(diagram), 60, 330, width=100, height=80)
    page.drawString(60, 315, "Figure 1. Network diagram")
    page.setFont("Helvetica-Bold", 20)
    page.drawString(60, 250, "Network design")
    page.setFont("Helvetica", 12)
    page.drawString(60, 200, "Computers exchange messages across the network.")
    page.save()
    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        roots = [ET.fromstring(epub.read(n)) for n in epub.namelist() if n.startswith("OEBPS/Text/")]
        tags = [el for root in roots for el in root.iter()]
        assert any(el.tag.endswith("}img") for el in tags)
        assert any(el.tag.endswith("}h1") and el.text == "Network design" for el in tags)
        assert any("Figure 1. Network diagram" in "".join(root.itertext()) for root in roots)


def test_table_and_side_images_in_reflowable_epub(tmp_path):
    if missing_poppler() or not all(shutil.which(tool) for tool in ("tesseract", "pdftohtml")):
        pytest.skip("requires system Poppler and Tesseract")
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    source, output = tmp_path / "layout.pdf", tmp_path / "layout.epub"
    page = Canvas(str(source), pagesize=(400, 600))
    for x, y, tx, text in [(40, 480, 110, "The image belongs on the left."),
                            (300, 390, 80, "The image belongs on the right.")]:
        with Image.new("RGB", (48, 48), "blue") as icon:
            page.drawImage(ImageReader(icon), x, y, width=48, height=48)
        page.drawString(tx, y+24, text)
    page.drawString(40, 330, "Table 1. Locations")
    expected = [["City", "Country"], ["Nairobi", "Kenya"], ["Paris", "France"]]
    for i, row in enumerate(expected):
        for x, value in zip((45, 190), row):
            page.drawString(x, 305 - 22*i, value)
    page.save()
    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        body = ET.fromstring(epub.read("OEBPS/Text/head.xhtml"))
        table = body.find(".//{*}table")
        assert table is not None
        assert [["".join(cell.itertext()) for cell in row] for row in table.findall(".//{*}tr")] == expected
        for side, label in [("start", "left"), ("end", "right")]:
            pair = body.find(f".//*[@class='pdf-craft-side-pair pair-{side}']")
            assert pair is not None and pair.find(".//{*}img") is not None
            assert label in "".join(pair.itertext())
        assert b".pdf-craft-side-pair { display: block; }" in epub.read("OEBPS/styles/style.css")


def test_heading_intro_bullets_and_following_paragraph(tmp_path):
    if missing_poppler() or not all(shutil.which(tool) for tool in ("tesseract", "pdftohtml")):
        pytest.skip("requires system Poppler and Tesseract")
    from reportlab.pdfgen.canvas import Canvas
    source, output = tmp_path / "list.pdf", tmp_path / "list.epub"
    page = Canvas(str(source), pagesize=(450, 560))
    page.setFont("Helvetica-Bold", 22)
    page.drawString(55, 474, "Chapter overview")
    page.setFont("Helvetica", 12)
    for x, y, text in [(55, 425, "The book covers these topics:"), (69, 387, "•  Read a chapter"),
                       (82, 370, "and compare the examples."), (69, 342, "- Review your notes"),
                       (55, 297, "Continue with the next chapter.")]:
        page.drawString(x, y, text)
    page.save()
    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        blocks = [el for name in epub.namelist() if name.startswith("OEBPS/Text/")
                  for el in ET.fromstring(epub.read(name)).find("{*}body")]
        assert [el.tag.split("}")[-1] for el in blocks] == ["h1", "p", "ul", "p"]
        assert [el.text for el in blocks[2].findall("{*}li")] == [
            "Read a chapter and compare the examples.", "Review your notes"]
        assert blocks[0].get("class") == blocks[1].get("class") == "pdf-craft-list-intro"
        assert blocks[3].text == "Continue with the next chapter."


def test_code_and_book_links_resolve_in_the_final_epub(tmp_path):
    if missing_poppler() or not all(shutil.which(tool) for tool in ("tesseract", "pdftohtml")):
        pytest.skip("requires system Poppler and Tesseract")
    from posixpath import dirname, join
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    source, output = tmp_path / "reference.pdf", tmp_path / "reference.epub"
    page = Canvas(str(source), pagesize=(450, 560))
    for y, label, target in [(490, "Start reading", "chapter"), (450, "Figure 1-1", "figure")]:
        page.drawString(50, y, label)
        page.linkRect("", target, (50, y-2, 50+page.stringWidth(label), y+13))
    page.drawString(50, 410, "Project website")
    page.linkURL("https://example.org/book?a=1&b=2", (50, 407, 145, 424))
    page.drawString(50, 365, "Visit https://example.org/help.")
    page.showPage()
    page.bookmarkPage("chapter")
    page.setFont("Helvetica-Bold", 22)
    page.drawString(50, 495, "Chapter 1. Getting started")
    page.setFont("Helvetica", 12)
    page.drawString(50, 452, "Use this example to compare the two values.")
    page.setFont("Courier", 12)
    page.drawString(60, 411, "if x < 10:")
    page.drawString(60, 394, '    print("A & B")')
    page.showPage()
    page.bookmarkPage("figure")
    with Image.new("RGB", (100, 80), "red") as diagram:
        page.drawImage(ImageReader(diagram), 50, 375, 140, 100)
    page.drawString(50, 359, "Figure 1-1. The example diagram")
    page.drawString(50, 300, "This diagram illustrates the example.")
    page.save()

    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        docs = {n: ET.fromstring(epub.read(n)) for n in epub.namelist() if n.startswith("OEBPS/Text/")}
    links = {"".join(a.itertext()): (name, a.attrib["href"]) for name, root in docs.items()
             for a in root.findall(".//{*}a[@href]")}
    assert links["Project website"][1] == "https://example.org/book?a=1&b=2"
    assert links["https://example.org/help"][1] == "https://example.org/help"
    for label in ("Start reading", "Figure 1-1"):
        source_name, href = links[label]
        filename, anchor = href.split("#")
        target = docs[join(dirname(source_name), filename) if filename else source_name].find(f".//*[@id='{anchor}']")
        assert target is not None
        if label == "Start reading":
            assert target.text == "Chapter 1. Getting started"
        else:
            assert target.find(".//{*}img") is not None
    assert [code.text for root in docs.values() for code in root.findall(".//{*}pre/{*}code")] == [
        'if x < 10:\n    print("A & B")']


def test_precise_links_and_separate_chapter_openings(tmp_path):
    if missing_poppler() or not all(shutil.which(tool) for tool in ("tesseract", "pdftohtml")):
        pytest.skip("requires system Poppler and Tesseract")
    from posixpath import dirname, join, normpath
    from reportlab.pdfgen.canvas import Canvas
    source, output = tmp_path / "chapters.pdf", tmp_path / "chapters.epub"
    page = Canvas(str(source), pagesize=(450, 560))
    sentence = "See Chapter 9, then Chapter 10 for examples."
    page.drawString(45, 440, sentence)
    for label, target in [("Chapter 9", "nine"), ("Chapter 10", "ten")]:
        x = 45 + page.stringWidth(sentence.split(label)[0])
        page.linkRect("", target, (x, 437, x + page.stringWidth(label), 451))
    # One label crosses a font change and continues onto the following line.
    page.drawString(45, 400, "Read the ")
    x = 45 + page.stringWidth("Read the ")
    page.drawString(x, 400, "project ")
    start = x
    x += page.stringWidth("project ")
    page.setFont("Helvetica-Bold", 12)
    page.drawString(x, 400, "setup")
    page.linkURL("https://example.org/setup", (start, 398, x + page.stringWidth("setup"), 411))
    page.setFont("Helvetica", 12)
    page.drawString(45, 384, "guide, available online.")
    page.linkURL("https://example.org/setup", (45, 382, 45 + page.stringWidth("guide"), 395))
    for number, target, title in [(9, "nine", ["Using API Infrastructure", "to Evolve"]),
                                  (10, "ten", ["Wrap-up"])]:
        page.showPage()
        page.bookmarkPage(target)
        page.setFont("Helvetica-Bold", 18)
        page.drawRightString(405, 490, f"CHAPTER {number}")
        page.line(160, 480, 405, 480)
        page.setFont("Helvetica-Bold", 24)
        for index, line in enumerate(title):
            page.drawRightString(405, 448 - index * 27, line)
        page.setFont("Helvetica", 12)
        page.drawString(45, 330, f"This is the opening paragraph of chapter {number}.")
    page.save()
    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        docs = {n: ET.fromstring(epub.read(n)) for n in epub.namelist() if n.endswith(".xhtml")}
    nav = next(root for name, root in docs.items() if name.endswith("/nav.xhtml"))
    titles = ["Chapter 9: Using API Infrastructure to Evolve", "Chapter 10: Wrap-up"]
    nav_links = {a.text: a.get("href") for a in nav.findall(".//{*}a")}
    intro_name, para = next((name, p) for name, root in docs.items() for p in root.findall(".//{*}p")
                            if sentence in "".join(p.itertext()))
    links = para.findall("{*}a")
    assert [a.text for a in links] == ["Chapter 9", "Chapter 10"]
    for number, title, anchor in zip((9, 10), titles, links):
        target, fragment = anchor.attrib["href"].split("#")
        target = normpath(join(dirname(intro_name), target))
        assert target == normpath(join("OEBPS", nav_links[title]))
        assert docs[target].find(f".//*[@id='{fragment}']").text == title
        assert f"opening paragraph of chapter {number}." in "".join(docs[target].itertext())
    assert [a.text for a in docs[intro_name].findall(".//{*}a[@href='https://example.org/setup']")] == [
        "project setup", "guide"]


def test_bookmarked_cover_keeps_the_full_page(tmp_path):
    if not shutil.which("pdftohtml"):
        pytest.skip("requires Poppler")
    from reportlab.pdfgen.canvas import Canvas
    from pdf_craft.pdf.tesseract import embedded_page_layouts

    source = tmp_path / "cover.pdf"
    page = Canvas(str(source), pagesize=(360, 480))
    page.bookmarkPage("front")
    page.addOutlineEntry("Front Cover", "front")
    page.drawString(20, 400, "The cover title")
    page.rect(0, 0, 360, 240, fill=1)
    page.showPage()
    page.drawString(20, 400, "First body page")
    page.save()

    cover = embedded_page_layouts(source, 1, (720, 960), None, None)
    assert [(item.type, item.det) for item in cover] == [("image", (0, 0, 720, 960))]
    assert not embedded_page_layouts(source, 2, (720, 960), None, None)


def test_code_across_different_book_layouts(tmp_path):
    if missing_poppler() or not all(shutil.which(tool) for tool in ("tesseract", "pdftohtml")):
        pytest.skip("requires system Poppler and Tesseract")
    from reportlab.pdfgen.canvas import Canvas

    source, output = tmp_path / "layouts.pdf", tmp_path / "layouts.epub"
    page = Canvas(str(source), pagesize=(460, 550))
    page.setFont("Times-Roman", 12)
    page.drawString(50, 502, "The first example computes a total.")
    page.drawString(60, 450, "def total(items):")
    page.drawString(60, 432, "    return sum(items)")
    page.drawString(50, 375, "The next paragraph explains the result.")
    page.showPage()
    page.setFont("Helvetica", 12)
    page.drawString(45, 502, "A second publisher uses colored keywords.")
    for y, prefix, suffix in [(450, "const ", "answer = read();"), (432, "", "save(answer);")]:
        page.setFont("Helvetica-Bold", 12)
        page.setFillColorRGB(.5, 0, .2)
        page.drawString(60, y, prefix)
        x = 60 + page.stringWidth(prefix)
        page.setFillColorRGB(0, 0, 0)
        page.setFont("Helvetica", 12)
        page.drawString(x, y, suffix)
    page.drawString(45, 375, "One isolated formula follows.")
    page.drawString(60, 345, "rate = distance / time")
    page.save()

    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        docs = [ET.fromstring(epub.read(n)) for n in epub.namelist() if n.startswith("OEBPS/Text/")]
    blocks = [code.text for root in docs for code in root.findall(".//{*}pre/{*}code")]
    assert blocks == ["def total(items):\n    return sum(items)", "const answer = read();\nsave(answer);"]
    assert any("isolated formula" in "".join(root.itertext()) for root in docs)


def test_ocr_code_uses_line_geometry_and_preserves_prose():
    header = "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\ttext"
    rows = [header]
    for i, (x, text) in enumerate([(10, "Ordinary prose."), (10, "def twice(x):"),
                                   (42, "return x * 2"), (10, "The answer follows.")]):
        rows.append(f"5\t1\t{i + 1}\t1\t{x}\t{10 + i * 16}\t{8 * len(text)}\t14\t{text}")
    layouts = list(paragraph_layouts(rows))
    assert [(l.type, l.text) for l in layouts] == [
        ("text", "Ordinary prose."), ("native-code", "def twice(x):\n    return x * 2"),
        ("text", "The answer follows.")]


def test_unfamiliar_fixed_pitch_font_and_trailing_comment():
    from pdf_craft.pdf.native_references import monospace_fonts, native_rich_layouts

    page = ET.Element("page")
    ET.SubElement(page, "fontspec", id="0", family="XYZABC+SFTT1000")
    for text, x, y in [("def count(x):", 10, 10), ("if x:", 42, 28),
                       ("# check input", 140, 28), ("return x", 74, 46)]:
        ET.SubElement(page, "text", font="0", left=str(x), top=str(y), width=str(8 * len(text))).text = text
    def bounds(el):
        x, y = int(el.get("left")), int(el.get("top"))
        return x, y, x + int(el.get("width")), y + 16
    fonts = monospace_fonts(page)
    assert fonts == {"0"}
    listing, = native_rich_layouts(page, bounds, [], fonts, [])
    assert listing.text == "def count(x):\n    if x:       # check input\n        return x"


def test_bookmark_wrapped_title_and_screenshot_only_page(tmp_path):
    if not all(shutil.which(tool) for tool in ("pdftohtml", "pdftoppm", "pdfinfo", "tesseract")):
        pytest.skip("requires system Poppler and Tesseract")
    from io import BytesIO
    from posixpath import dirname, join, normpath
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    source, output = tmp_path / "editor.pdf", tmp_path / "editor.epub"
    pdf = Canvas(str(source), pagesize=(400, 540))
    pdf.bookmarkPage("lesson")
    pdf.addOutlineEntry("Configuring the editor", "lesson")
    pdf.setFont("Helvetica", 24)
    pdf.drawString(40, 470, "Con guring")
    pdf.drawString(40, 443, "the editor")
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(40, 420, "INSTALLATION")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(40, 386, "This paragraph explains how the editor displays the document.")
    pdf.showPage()
    for y, color in [(320, "navy"), (170, "green")]:
        with Image.new("RGB", (80, 40), color) as image:
            pdf.drawImage(ImageReader(image), 40, y, width=280, height=140)
    pdf.save()

    PDFCraft(pdf=PDFOptions(ocr=TesseractOCRConfig())).convert_pdf_to_epub(source, output)
    with ZipFile(output) as epub:
        nav = ET.fromstring(epub.read("OEBPS/nav.xhtml"))
        href, = [a.get("href") for a in nav.findall(".//{*}a") if a.text == "Configuring the editor"]
        path = normpath(join("OEBPS", href.split("#")[0]))
        body = ET.fromstring(epub.read(path)).find("{*}body")
        headings = [e.text for e in body if e.tag.split("}")[-1] in {"h1", "h2", "h3", "h4", "h5", "h6"}]
        assert headings == ["Configuring the editor", "INSTALLATION"]
        colors = []
        for item in body.findall(".//{*}img"):
            image_path = normpath(join(dirname(path), item.get("src")))
            with Image.open(BytesIO(epub.read(image_path))) as img:
                colors.append(img.convert("RGB").getpixel((img.width // 2, img.height // 2)))
        assert colors == [(0, 0, 128), (0, 128, 0)]


def test_reordered_tag_attributes_and_indentation_survive_cache():
    from pdf_craft.pdf.native_references import native_rich_layouts
    from pdf_craft.pdf.types import _decode_layout

    page = ET.Element("page")
    for x, y, text in [(240, 10, 'name="save">'), (26, 10, "<button "),
                       (10, 30, "</button>")]:
        ET.SubElement(page, "text", x=str(x), y=str(y), font="mono").text = text

    def bounds(el):
        x, y = int(el.get("x")), int(el.get("y"))
        return x, y, x + len(el.text) * 8, y + 16

    layout, = native_rich_layouts(page, bounds, [], {"mono"}, [])
    cached = ET.Element("layout", ref=layout.type)
    cached.text = layout.text
    assert _decode_layout(cached, 0).text == '  <button' + ' ' * 20 + 'name="save">\n</button>'


def test_book_title_bookmark_on_full_page_illustration(tmp_path):
    if not all(shutil.which(tool) for tool in ("pdftohtml", "pdfinfo")):
        pytest.skip("requires system Poppler")
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas
    from pdf_craft.pdf.tesseract import embedded_page_layouts

    source = tmp_path / "illustrated.pdf"
    pdf = Canvas(str(source), pagesize=(300, 420))
    pdf.setTitle("A Book of Pictures")
    with Image.new("RGB", (80, 110), "navy") as image:
        for name, title in [("cover", "A Book of Pictures"), ("scan", "Second page")]:
            pdf.bookmarkPage(name)
            pdf.addOutlineEntry(title, name)
            pdf.drawImage(ImageReader(image), 0, 0, width=300, height=420)
            pdf.showPage()
    pdf.save()
    cover, = embedded_page_layouts(source, 1, (600, 840), None, None)
    assert (cover.type, cover.det) == ("image", (0, 0, 600, 840))
    assert embedded_page_layouts(source, 2, (600, 840), None, None) == []
