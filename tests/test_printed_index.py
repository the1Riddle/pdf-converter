from xml.etree import ElementTree as ET

import pytest

from pdf_craft.extractor.chapter.jointer import _parse_block_content
from pdf_craft.extractor.chapter.mergeable import check_mergeable
from pdf_craft.pdf.printed_index import index_layouts
from pdf_craft.renderer.epub.book_links import NS
from pdf_craft.renderer.epub.printed_index import group_index_entries


def word_rows(lines):
    for number, (text, x, y) in enumerate(lines):
        for word in text.split():
            yield dict(block_num=1, par_num=1, line_num=number, left=x, top=y,
                       width=len(word)*6, height=10, text=word)
            x += len(word)*6 + 3


@pytest.mark.parametrize("heading,has_title", [("Subject Index", True), ("75 INDEX", False)])
def test_index_separates_terms_even_in_one_ocr_paragraph(heading, has_title):
    rows = [(heading, 20, 10), ("Alps (mountains): 8, 11-13,", 20, 30),
            ("24, 45-7", 35, 44), ("Alps, Eastern, 55", 20, 59),
            ("Birches: 30", 20, 90), ("75", 20, 192)]
    layouts = index_layouts(word_rows(rows), (300, 210))
    if has_title:
        title = layouts.pop(0)
        assert (title.type, title.text) == ("native-index-heading", heading)
        assert not check_mergeable(_parse_block_content(title.text, title.type), ["First term"])
    assert [(item.type, item.text) for item in layouts] == [
        ("native-index-entry", "Alps (mountains): 8, 11–13, 24, 45–7"),
        ("native-index-entry", "Alps, Eastern, 55"),
        ("native-index-group", "Birches: 30"),
    ]
    assert layouts[0].det[3] == 54
    first, second = [_parse_block_content(item.text, item.type) for item in layouts[:2]]
    assert [child.children for child in first[0].children if not isinstance(child, str)] == [
        ["11–13"], ["45–7"]]
    assert not check_mergeable(first, second)
    assert not check_mergeable(["Last paragraph"], first)


@pytest.mark.parametrize("line", ["This is ordinary prose.", "see Another term", "17", "197,"])
def test_ambiguous_index_rows_fall_back_without_dropping_text(line):
    rows = [("Index", 20, 10), ("Apple: 5", 20, 30), ("Apricot: 8", 20, 44),
            ("Beans: 2", 20, 58), (line, 20, 72)]
    assert index_layouts(word_rows(rows), (300, 210)) is None


def test_epub_groups_index_entries_and_retains_page_anchors():
    xml = f"""<html xmlns="{NS[1:-1]}"><body><p id="first"><span class="pconv-index-heading">Index</span></p>
        <p><span class="pconv-index-entry">Date: 17</span></p>
        <p id="next"><span class="pconv-index-group">Elder: 22</span></p>
        <p>Colophon</p></body></html>"""
    root = ET.fromstring(xml)
    assert group_index_entries(root)
    body = root.find(NS + 'body')
    assert [e.tag for e in body] == [NS + 'h2', NS + 'ul', NS + 'p']
    assert body[0].get("id") == "first"
    assert body[1].get("class") == "pconv-index"
    assert [(e.tag, "".join(e.itertext())) for e in body[1]] == [
        (NS + 'li', "Date: 17"), (NS + 'li', "Elder: 22")]
    assert body[1][1].attrib == {"id": "next", "class": "pconv-index-group"}
    assert not group_index_entries(root)
