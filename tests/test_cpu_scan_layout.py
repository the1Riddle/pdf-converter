import json
import subprocess
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, ImageDraw
from doc_page_extractor.types import Layout, LayoutKind

from pconv_cli import config_path, main
from pdf_craft.pdf.scanned_layout import scan_chapter, scanned_figures
from pdf_craft.pdf.tesseract import check_tesseract, embedded_page_layouts
from pdf_craft.renderer.epub.book_links import NS, restore_book_links


def word(line, text, x, y, height):
    return dict(block_num=1, par_num=1, line_num=line, text=text, left=x,
                top=y, width=len(text) * height // 2, height=height)


def test_chapter_with_folio_multiline_title_and_prose():
    folio = word(1, "19", 30, 15, 10)
    marker = [word(2, "Chapter", 100, 100, 18), word(2, "IV", 180, 100, 18)]
    title = [word(3, "Mapping", 100, 133, 24), word(4, "Rivers", 100, 169, 24)]
    prose = [word(i, "Ordinary", 100, 225 + 18*i, 12) for i in range(5, 14)]
    chapter, remaining = scan_chapter([folio, *marker, *title, *prose], (600, 900))
    assert chapter.type == "native-chapter"
    assert chapter.text == "Chapter IV: Mapping Rivers"
    assert chapter.det == (100, 100, 198, 193)
    assert remaining == [folio, *prose]


@pytest.mark.parametrize("first,title", [
    ("Chapter II", "Rivers 38"), ("Chapter 2 discusses", "Rivers"),
    ("Contents", "Chapter II"), ("2", "Rivers"),
])
def test_running_text_and_contents_do_not_open_chapters(first, title):
    words = [word(1, first, 75, 100, 18), word(2, title, 75, 130, 24),
             *[word(i, "Body", 75, 150 + 20*i, 12) for i in range(3, 8)]]
    assert scan_chapter(words, (500, 800)) == (None, words)


def test_composited_frame_and_unembedded_diagram_leave_table_and_text():
    with Image.new("RGB", (500, 800), "white") as page:
        draw = ImageDraw.Draw(page)
        draw.rectangle((60, 90, 214, 330), outline="black", width=4)
        draw.rectangle((63, 93, 211, 143), fill="goldenrod")
        draw.ellipse((250, 400, 433, 583), outline="black", width=3)
        draw.text((80, 345), "Manuscript caption", fill="black")
        draw.rectangle((45, 450, 100, 498), fill="black")  # isolated drop cap
        for x in (40, 130, 220):
            draw.line((x, 610, x, 750), fill="black", width=4)
        for y in (610, 680, 750):
            draw.line((40, y, 220, y), fill="black", width=4)
        layer = Layout(det=(63, 93, 212, 144), type="image", kind=LayoutKind.IMAGE, text=None)
        figures = scanned_figures(page, [layer], [([40, 130, 220], [610, 680, 750])])
    frame, diagram = sorted(f.det for f in figures)
    assert frame[0] <= 60 and frame[1] <= 90 and frame[2] >= 215 and 331 <= frame[3] < 345
    assert diagram[0] <= 250 and diagram[1] <= 400 and diagram[2] >= 434 and diagram[3] >= 584


def test_bilingual_cli_setting_and_missing_pack(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    source = tmp_path / "book.pdf"
    source.touch()
    init = ["init", "--local", "--device", "cpu", "--ocr-lang"]
    with patch("pconv_cli.setup_poppler"), patch("pdf_craft.pdf.tesseract.check_tesseract") as check:
        assert main([*init, "eng+ara"]) == 0
        check.assert_called_with("eng+ara")
        saved = config_path().read_text()
        assert json.loads(saved)["ocr_language"] == "eng+ara"
        with patch("pdf_craft.PDFCraft") as craft:
            assert main([str(source), str(tmp_path / "book.epub")]) == 0
            assert craft.call_args.kwargs["pdf"].ocr.language == "eng+ara"
        assert main([*init, "eng+../ara"]) == 1
        assert config_path().read_text() == saved
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "eng\n")):
        with pytest.raises(ValueError, match=r"ara\.traineddata"):
            check_tesseract("eng+ara")


def test_arabic_paragraph_direction_preserves_original_text():
    root = ET.fromstring(f'<html xmlns="{NS[1:-1]}"><body><p>شمس المعارف الكبرى</p>'
                         '<p>English text</p><h1 dir="rtl">مقدمة</h1></body></html>')
    restore_book_links({"one.xhtml": root})
    first, english, heading = root.find(NS + "body")
    assert (first.get("dir"), first.text) == ("auto", "شمس المعارف الكبرى")
    assert english.get("dir") is None
    assert heading.get("dir") == "rtl"


def test_flat_color_cover_includes_page_edges(tmp_path):
    def emit_pdf_layout(*args, aborted):
        Path(args[-1]).write_text(
            '<pdf2xml><page width="200" height="320"><image left="0" top="0" '
            'width="200" height="320"/></page></pdf2xml>')
    with Image.new("RGB", (200, 320), "darkred") as page, patch(
            "pdf_craft.pdf.tesseract.run_subprocess_sync", side_effect=emit_pdf_layout):
        ImageDraw.Draw(page).rectangle((40, 100, 160, 230), fill="gold")
        cover, = embedded_page_layouts(tmp_path / "cover.pdf", 1, page.size, None, None, page)
    assert cover.type == "image" and cover.det == (0, 0, 200, 320)
