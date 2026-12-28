"""Turn adjacent printed index entries into a reflowable list after page anchors are resolved."""
from xml.etree import ElementTree as ET

from .book_links import NS


INDEX_CSS = b"""
ul.pconv-index { list-style: none; padding: 0; margin: .6em 0; text-align: start; }
ul.pconv-index > li {
  list-style: none; padding-inline-start: 1.4em; text-indent: -1.4em;
  margin: .15em 0; text-align: start;
}
.pconv-index-range { white-space: nowrap; }
ul.pconv-index > li.pconv-index-group { margin-block-start: .85em; }
"""


def group_index_entries(root):
    body = root.find(NS + "body")
    if body is None:
        return False
    current = None
    changed = False
    for paragraph in list(body):
        marker = next((child for child in paragraph if child.tag == NS + "span" and
                       child.get("class") in ("pconv-index-heading", "pconv-index-entry", "pconv-index-group")), None)
        if paragraph.tag != NS + "p" or marker is None:
            current = None
            continue
        role = marker.attrib.pop("class")
        if role == "pconv-index-heading":
            paragraph.tag = NS + "h2"
            current = None
            changed = True
            continue
        if current is None:
            current = ET.Element(NS + "ul", {"class": "pconv-index"})
            body.insert(list(body).index(paragraph), current)
        body.remove(paragraph)
        paragraph.tag = NS + "li"
        if role == "pconv-index-group":
            paragraph.set("class", (paragraph.get("class", "") + " pconv-index-group").strip())
        current.append(paragraph)
        changed = True
    return changed
