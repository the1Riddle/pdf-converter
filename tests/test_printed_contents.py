from xml.etree import ElementTree as ET

from pdf_craft.pdf.printed_contents import contents_layout, number_column
from pdf_craft.renderer.epub.book_links import NS
from pdf_craft.renderer.epub.printed_contents import link_printed_contents


def test_word_boxes_restore_label_number_pairs_and_wrapped_lines():
    words = []
    def line(n, label, folio=None):
        for val, x, length in [(label, 20, 190), (folio, 371, 16)]:
            if val:
                words.append(dict(block_num=1, par_num=1, line_num=n, text=val,
                                  left=x, width=length, top=30*n, height=15))
    line(1, "CONTENTS")
    line(2, "Introduction", "5")
    line(3, "CHAPTER I")
    line(4, "A longer entry which")
    line(5, "wraps onto a second line", "11")
    line(6, "Another entry", "11")
    line(7, "Afterword", "17")
    line(8, "Index", "19")
    assert number_column(words, 470) == 387
    layout = contents_layout(words, (470, 660))
    rows = ET.fromstring(layout.html).findall("tr")
    assert [tuple(cell.text for cell in row) for row in rows] == [
        ("CONTENTS",), ("Introduction", "5"), ("CHAPTER I",),
        ("A longer entry which wraps onto a second line", "11"),
        ("Another entry", "11"), ("Afterword", "17"), ("Index", "19")]


def test_inconsistent_values_do_not_become_a_directory():
    words = []
    for i, value in enumerate([75, 21, 88, 10, 90, 12]):
        for token, x in [("Measurement", 50), (str(value), 360)]:
            words.append(dict(block_num=1, par_num=1, line_num=i, text=token,
                              left=x, top=i*25, width=20, height=14))
    assert contents_layout(words, (400, 700)) is None


def test_navigation_uses_agreeing_chapter_offsets_and_ignores_later_tables():
    def doc(body):
        return ET.fromstring(f'<html xmlns="{NS[1:-1]}"><body>{body}</body></html>')
    def table(rows):
        return '<table class="pconv-directory">'+''.join(
            '<tr>'+(''.join('<td>'+v+'</td>' for v in r) if len(r)==2 else '<th>'+r[0]+'</th>')+'</tr>'
            for r in rows)+'</table>'
    for second_folio, expected in [('8', True), ('9', False)]:
        front = table([('Contents',), ('Foreword','2'), ('CHAPTER I',), ('One','4')])
        more = table([('A wrapped subtitle','6'), ('CHAPTER 2',), ('Two',second_folio)])
        docs = {'E/text/front':doc('<div id="f">'+front+'</div><div id="g">'+more+'</div><p id="w">Foreword</p>'),
                'E/text/a':doc('<h1 id="a">Chapter 1: One</h1><p id="s">Subtitle</p>'),
                'E/text/b':doc('<h1 id="b">Chapter 2: Two</h1><div id="other">'+table([('Unrelated','9')])+'</div>')}
        pages = {1:('E/text/front','f'), 2:('E/text/front','g'), 3:('E/text/front','w'),
                 5:('E/text/a','a'), 7:('E/text/a','s'), 9:('E/text/b','b'), 12:('E/text/b','other')}
        nav=doc('<nav xmlns:e="http://www.idpf.org/2007/ops" e:type="toc"><ol>'
                '<li><a href="text/a">Chapter 1: One</a></li><li><a href="text/b">Chapter 2: Two</a></li></ol></nav>')
        assert link_printed_contents(docs,pages,nav,'E/nav.xhtml') == expected
        links = {a.text: a.get("href") for a in nav.iter(NS+'a')}
        if expected:
            assert links['A wrapped subtitle']=='text/a#s'
            assert links['Table of Contents']=='text/front#f' and links['Foreword']=='text/front#w'
            assert 'Unrelated' not in links
        else:
            assert len(links) == 2


def test_unreadable_isolated_folio_is_rechecked_without_shifting_rows():
    words = []
    for i, folio in enumerate(["8", "10", "10", "0-2", "14", "15"]):
        for value, x in [("Entry", 25), (folio, 365)]:
            words.append(dict(block_num=1, par_num=1, line_num=i, text=value,
                              left=x, top=i*24, width=25, height=12))
    assert contents_layout(words, (450, 350)) is None
    called = []
    def reread(token):
        called.append(token["text"])
        return "12"
    layout = contents_layout(words, (450, 350), read_folio=reread)
    assert called == ["0-2"]
    assert [r[1].text for r in ET.fromstring(layout.html)] == ["8", "10", "10", "12", "14", "15"]


def test_mid_paragraph_destination_keeps_text_at_the_page_boundary():
    from pdf_craft.renderer.epub.book_links import restore_book_links
    doc = ET.fromstring(f'<html xmlns="{NS[1:-1]}"><body><p>Before'
                        '<span data-pconv-page="5"/><span data-pconv-page-start="6"/>after</p>'
                        '<p><span data-pconv-asset-page="7"/></p><div><table/></div></body></html>')
    pages = restore_book_links({'text.xhtml': doc})
    p = doc.find('.//' + NS + 'p')
    anchor = p.find(NS + 'span')
    assert p.get("id") == "pconv-page-5" and anchor.get("id") == "pconv-page-6"
    assert p.text == "Before" and anchor.tail == "after"
    assert pages[7] == ('text.xhtml', doc.find('.//' + NS + 'div').get('id'))
