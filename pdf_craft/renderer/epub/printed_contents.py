"""Connect reflowable printed contents with the chapters and source pages in the EPUB."""
import posixpath
import re
import unicodedata
from xml.etree import ElementTree as ET

from .book_links import NS, _href

DIRECTORY_CSS = b"""
div.alt-wrapper table.pconv-directory {
  width: 100%; table-layout: auto; border-collapse: collapse;
}
div.alt-wrapper table.pconv-directory :is(td, th) {
  border: 0; background: transparent; padding: .15em 0;
  font: inherit; text-align: start; vertical-align: baseline;
}
div.alt-wrapper table.pconv-directory th {
  padding-top: .85em; font-weight: bold;
}
div.alt-wrapper table.pconv-directory td:last-child {
  width: 1%; padding-inline-start: 1.25em; white-space: nowrap;
  text-align: end; vertical-align: bottom; font-variant-numeric: tabular-nums;
}
div.alt-wrapper table.pconv-directory td.pconv-section { font-weight: bold; }
"""


def _text(node):
    return " ".join("".join(node.itertext()).split())


def _key(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def _list_item(items, label, href, index=None):
    item = ET.Element(NS + "li")
    ET.SubElement(item, NS + "a", href=href).text = label
    items.insert(len(items) if index is None else index, item)
    return item


def link_printed_contents(documents, pages, nav, nav_name):
    """Extend a flat chapter TOC only where printed and physical numbering agree."""
    toc = nav.find(".//" + NS + "nav[@{http://www.idpf.org/2007/ops}type='toc']/" + NS + "ol")
    if toc is None or toc.find(".//" + NS + "ol") is not None:
        return False
    # Identify directory pages by source page, so other numeric tables later
    # in the same XHTML cannot be mistaken for continuations.
    by_anchor = {target: pg for pg, target in pages.items()}
    directory = {}
    for file, root in documents.items():
        for block in root.findall("./" + NS + "body/*[@id]"):
            pg = by_anchor.get((file, block.get("id")))
            if pg is not None:
                table = block.find(".//" + NS + "table[@class='pconv-directory']")
                if table is not None:
                    directory[pg] = (file, table)
    first = next((pg for pg in sorted(directory) if any(
        _key(_text(th)) in ("tableofcontents", "contents")
        for th in directory[pg][1].iter(NS + "th"))), None)
    if first is None:
        return False

    # Match by the display title. An OCR label like "CHAPTER IO" can still
    # map to the independently identified Chapter 10 heading.
    chapters = {}
    for li in toc.findall(NS + "li"):
        a = li.find(NS + "a")
        if a is None:
            continue
        m = re.fullmatch(r"(Chapter\s+(?:\d+|[ivxlcdm]+))\s*:\s*(.+)", _text(a), re.I)
        if m:
            path, _, fragment = a.get("href", "").partition("#")
            file = posixpath.normpath(posixpath.join(posixpath.dirname(nav_name), path))
            if file not in documents:
                continue
            heading = (documents[file].find(f".//*[@id='{fragment}']") if fragment
                       else documents[file].find(".//" + NS + "h1"))
            if heading is not None:
                chapters.setdefault(_key(m[2]), []).append((li, file, heading.get("id"), m[1]))
    physical = {}
    for page, target in pages.items():
        physical.setdefault(target, []).append(page)

    rows = []
    offsets = set()
    matches = set()
    pg = first
    marker = None
    while pg in directory:
        file, table = directory[pg]
        for tr in table.iter(NS + "tr"):
            cells = list(tr)
            if len(cells) == 1:
                marker = cells[0] if re.match(r"chapter\s+", _text(cells[0]), re.I) else None
            elif len(cells) == 2 and _text(cells[1]).isdecimal():
                printed = int(_text(cells[1]))
                candidates = chapters.get(_key(_text(cells[0])), [])
                chapter = candidates[0] if marker is not None and len(candidates) == 1 else None
                if chapter:
                    _, dest, anchor, _ = chapter
                    pg_numbers = physical.get((dest, anchor), [])
                    if len(pg_numbers) == 1:
                        offsets.add(pg_numbers[0] - printed)
                        matches.add(dest)
                rows.append((file, cells[0], printed, marker, chapter))
                marker = None
        pg += 1
    if (len(matches) < 2 or len(offsets) != 1
            or any(marker is not None and chapter is None for _, _, _, marker, chapter in rows)):
        return False

    offset = offsets.pop()
    first_chapter = next(chapter[0] for _, _, _, _, chapter in rows if chapter)
    insert_at = list(toc).index(first_chapter)
    _list_item(toc, "Table of Contents", _href(nav_name, pages[first]), insert_at)
    insert_at += 1
    sublist = None
    seen_chapter = False
    for file, cell, printed, marker, chapter in rows:
        target = pages.get(printed + offset)
        if target is None:
            continue
        label = _text(cell)
        if chapter:
            seen_chapter = True
            li, dest, anchor, number = chapter
            if anchor:
                target = dest, anchor
            marker.clear()
            marker.set("colspan", "2")
            marker.text = number.upper()
            cell.set("class", "pconv-section")
            sublist = ET.SubElement(li, NS + "ol")
        elif seen_chapter and re.fullmatch(r"appendix(?: [a-z0-9]+)?|bibliography|index", label, re.I):
            li = _list_item(toc, label, _href(nav_name, target))
            sublist = ET.SubElement(li, NS + "ol") if label.casefold().startswith("appendix") else None
            cell.set("class", "pconv-section")
        elif sublist is not None:
            _list_item(sublist, label, _href(nav_name, target))
        else:
            _list_item(toc, label, _href(nav_name, target), None if seen_chapter else insert_at)
            insert_at += 1
        cell[:] = []
        cell.text = None
        ET.SubElement(cell, NS + "a", href=_href(file, target)).text = label
    for item in toc.iter(NS + "li"):
        child = item.find(NS + "ol")
        if child is not None and not len(child):
            item.remove(child)
    return True
