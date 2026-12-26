from PIL import Image, ImageDraw

from pdf_craft.pdf.ruled_tables import grid_layouts, ruled_grids


def test_closed_grid_preserves_blank_cells_and_surrounding_words():
    image = Image.new("L", (400, 300), "white")
    draw = ImageDraw.Draw(image)
    for x in [20, 160, 300]:
        draw.line((x, 50, x, 200), fill=0, width=2)
    for y in [50, 125, 200]:
        draw.line((20, y, 300, y), fill=0, width=2)
    grids = ruled_grids(image, [])
    words = [dict(left=x, top=y, width=30, height=10, text=text)
             for x, y, text in [(35, 60, "A"), (180, 60, "B"), (180, 150, "C"), (35, 225, "after")]]
    tables, remainder = grid_layouts(grids, words)
    assert len(tables) == 1
    assert tables[0].html == "<table><tr><td>A</td><td>B</td></tr><tr><td /><td>C</td></tr></table>"
    assert remainder == words[-1:]
    assert ruled_grids(image, [(0, 0, 390, 290)]) == []


def test_uncertain_bilingual_symbol_grid_retains_ink_and_leaves_ordinary_tables():
    grids = [([12, 40, 70, 100], [12, 40, 70, 100])]
    glyphs = ["د", "vi", "3"] * 3
    words = [dict(text=g, left=20+30*(i%3), top=20+30*(i//3), width=9, height=10, conf="58")
             for i, g in enumerate(glyphs)]
    after = dict(text="following", left=25, top=130, width=40, height=10, conf="95")
    for source, size, kind in [
        (words, (110, 150), "image"), (words, None, "table"),
        ([dict(w, conf="94") for w in words], (110, 150), "table"),
        ([dict(w, text="12") for w in words], (110, 150), "table"),
    ]:
        layouts, rest = grid_layouts(grids, [*source, after], arabic_scan_size=size)
        assert len(layouts) == 1 and layouts[0].type == kind
        assert rest == [after]
        if kind == "image":
            assert layouts[0].det == (9, 9, 103, 103)
