"""Locate PDF outline destinations among the printed title runs on their page."""
import re
import unicodedata

from doc_page_extractor.types import Layout, LayoutKind


def _key(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in text if c.isalnum())


def _title_runs(visible, label, used, bounds, sizes, body_size):
    # Some embedded fonts map a ligature to a blank. Allow its omission
    # only if the rest of the printed title matches the bookmark.
    parts = re.split(r"(ffi|ffl|fi|fl|ff)", label)
    pattern = re.compile("".join(f"(?:{part})?" if i % 2 else re.escape(part) for i, part in enumerate(parts)))
    for start in range(len(visible)):
        printed = ""
        previous = None
        for index in range(start, len(visible)):
            el = visible[index]
            box = bounds(el)
            if (el in used or el.find(".//a") is not None
                    or sizes.get(el.get("font"), 0) < 1.15 * body_size
                    or (previous and box[1] - previous[3] > previous[3] - previous[1])):
                break
            printed += _key("".join(el.itertext()))
            if len(printed) > len(label):
                break
            if printed and pattern.fullmatch(printed):
                return visible[start:index + 1]
            previous = box
    return []


def _heading(elements, bounds, text, kind):
    boxes = [bounds(el) for el in elements]
    det = (min(b[0] for b in boxes), min(b[1] for b in boxes),
           max(b[2] for b in boxes), max(b[3] for b in boxes))
    return Layout(det=det, text=text, type=kind, kind=LayoutKind.TITLE)


def _opening_subtitle(below, heading, bounds, families):
    if not below:
        return None
    first = bounds(below[0])
    height = first[3] - first[1]
    if first[1] - heading.det[3] > 2.5 * height:
        return None
    # Small caps use a common baseline but can switch size at each initial.
    row = sorted((el for el in below if abs(bounds(el)[3] - first[3]) <= .25 * height),
                 key=lambda el: bounds(el)[0])
    pieces = []
    right = bounds(row[0])[0]
    for el in row:
        if el.find(".//b") is None and not re.search("bold|demi|black", families.get(el.get("font"), ""), re.I):
            return None
        box = bounds(el)
        if box[0] - right > .2 * height:
            pieces.append(" ")
        pieces.append("".join(el.itertext()))
        right = box[2]
    subtitle = " ".join("".join(pieces).split())
    if subtitle.isupper():
        return _heading(row, bounds, subtitle, "native-subheading"), row
    return None


def bookmark_headings(elements, outline, bounds, sizes, families, body_size):
    """Match complete, contiguous display text on the destination page."""
    if not outline:
        return
    visible = sorted((el for el in elements if "".join(el.itertext()).strip()),
                     key=lambda el: (bounds(el)[1], bounds(el)[0]))
    used = set()
    for title in outline:
        claimed = _title_runs(visible, _key(title), used, bounds, sizes, body_size)
        if not claimed:
            continue
        heading = _heading(claimed, bounds, title, "native-chapter")
        yield heading, claimed
        used.update(claimed)
        below = [el for el in visible if el not in used and bounds(el)[1] >= heading.det[3]]
        subtitle = _opening_subtitle(below, heading, bounds, families)
        if subtitle and _key(subtitle[0].text) not in {_key(item) for item in outline if item != title}:
            yield subtitle
            used.update(subtitle[1])
