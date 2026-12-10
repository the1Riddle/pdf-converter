"""Recover hanging-indent bullet items from positioned PDF text."""
from doc_page_extractor.types import Layout, LayoutKind

from ..bullets import BULLET_GLYPHS, BULLET_PREFIX


def bullet_layouts(elements, bounds, excluded):
    runs = [(bounds(el), "".join(el.itertext()).strip()) for el in elements]
    i = 0
    while i < len(runs):
        box, text = runs[i]
        i += 1
        left, top, right, bottom = box
        height = bottom - top
        if height <= 0 or any(x <= left < x2 and y <= top < y2 for x, y, x2, y2 in excluded):
            continue
        # Poppler can emit the glyph as a separate text run.
        if text in BULLET_GLYPHS and i < len(runs):
            (x, y, x2, y2), following = runs[i]
            if abs(y - top) <= height / 3 and right - 1 <= x <= right + height and following:
                text += " " + following
                right, bottom = x2, max(bottom, y2)
                i += 1
        match = BULLET_PREFIX.match(text)
        if not match:
            continue
        parts = [text[match.end():]]
        line_right = right
        while i < len(runs):
            (x, y, x2, y2), following = runs[i]
            if following in BULLET_GLYPHS and abs(x - left) < height / 3 and abs(y - top) < height / 3:
                i += 1  # duplicate glyph printed over the first run
                continue
            same_line = abs(y2 - bottom) < height / 3 and line_right - 1 <= x <= line_right + height
            wrapped = bottom - height / 2 <= y <= bottom + 0.65 * height and left + 1 < x <= left + 2 * height
            if (not (same_line or wrapped) or following in BULLET_GLYPHS or BULLET_PREFIX.match(following)
                    or any(a <= x < c and b <= y < d for a, b, c, d in excluded)):
                break
            if wrapped and parts[-1].endswith(("‐", "\u00ad")):
                parts[-1] = parts[-1][:-1] + following
            else:
                parts.append(following)
            line_right = x2
            right, bottom = max(right, x2), max(bottom, y2)
            i += 1
        yield Layout(det=(left, top, right, bottom), text="• " + " ".join(parts),
                     type="text", kind=LayoutKind.TEXT)
