"""Resolve PDF page references against the XHTML files actually packaged."""
from collections import defaultdict
import posixpath
import re
from xml.etree import ElementTree as ET

NS = "{http://www.w3.org/1999/xhtml}"
HEADINGS = {NS + f"h{level}" for level in range(1, 7)}
DIRECTIONAL_BLOCKS = HEADINGS | {NS + "p"}
ARABIC_LETTER = re.compile(r"[ؠ-ي]")
REFERENCE = r"(?:Fig(?:ure|\.)|Chapter)\s+(?:[A-Z]+[-–])?\d+(?:[.-]\d+)*"
TOKENS = re.compile(r"https?://[^\s<>\"']+|www\.[^\s<>\"']+|\b" + REFERENCE + r"\b", re.I)
CAPTION = re.compile("^(" + REFERENCE + r")(?=[.:\s]|$)", re.I)


def key(label):
    return re.sub(r"^fig\.\s*", "figure ", " ".join(label.lower().split())).replace("–", "-")


def _link_text(parent, where, text, names, filename):
    """Wrap matched ranges, preserving siblings, inline formatting and punctuation."""
    insert_at = 0 if where is None else list(parent).index(where) + 1
    last = where
    def put(value):
        if last is None:
            parent.text = value
        else:
            last.tail = value
    cursor = 0
    for match in TOKENS.finditer(text):
        label = match[0]
        if re.match(r"https?://|www\.", label, re.I):
            label = label.rstrip(".,;:!?")
            for opening, closing in (("(", ")"), ("[", "]")):
                while label.endswith(closing) and label.count(closing) > label.count(opening):
                    label = label[:-1]
            href = "https://" + label if label.lower().startswith("www.") else label
        else:
            targets = names.get(key(label), [])
            if len(targets) != 1:
                continue
            href = _href(filename, targets[0][1:])
        put(text[cursor:match.start()])
        last = ET.Element(NS + "a", href=href)
        last.text = label
        parent.insert(insert_at, last)
        insert_at += 1
        cursor = match.start() + len(label)
    put(text[cursor:])


def _href(source, target):
    filename, anchor = target
    return (posixpath.relpath(filename, posixpath.dirname(source)) if filename != source else "") + "#" + anchor


def restore_book_links(documents):
    pages = {}
    names = defaultdict(list)
    target_elements = set()
    for filename, root in documents.items():
        body = root.find(NS + "body")
        if body is None:
            continue
        page = None
        previous = None
        # Occurrence markers identify the PDF page even when the only content
        # on the destination page is an illustration.
        asset_page = None
        for i, block in enumerate(list(body)):
            asset_marker = block.find(NS + "span[@data-pconv-asset-page]")
            if asset_marker is not None:
                asset_page = int(asset_marker.attrib["data-pconv-asset-page"])
                body.remove(block)
                continue
            if asset_page is not None:
                page = asset_page
                if page not in pages:
                    anchor = block.get("id") or f"pconv-page-{page}"
                    block.set("id", anchor)
                    pages[page] = (filename, anchor)
                asset_page = None
            for owner in block.iter():
                for marker in owner.findall(NS + "span[@data-pconv-page]"):
                    page = int(marker.attrib["data-pconv-page"])
                    owner.remove(marker)
                    if page not in pages:
                        anchor = owner.get("id") or f"pconv-page-{page}"
                        owner.set("id", anchor)
                        pages[page] = (filename, anchor)
                for marker in owner.findall(NS + "span[@data-pconv-page-start]"):
                    page = int(marker.attrib.pop("data-pconv-page-start"))
                    if page not in pages:
                        anchor = f"pconv-page-{page}"
                        marker.set("id", anchor)
                        pages[page] = (filename, anchor)
            code = block.find(NS + "code[@class='pconv-listing']")
            if code is not None and block.tag == NS+"p" and not (block.text or "").strip() and not (code.tail or "").strip():
                block.tag = NS+"pre"
            text = "".join(block.itertext()).strip()
            if block.tag in DIRECTIONAL_BLOCKS and ARABIC_LETTER.search(text):
                block.attrib.setdefault("dir", "auto")
            caption = CAPTION.match(text)
            if caption and (block.tag in HEADINGS
                            or (previous is not None and previous.find(".//"+NS+"img") is not None)):
                target = block if block.tag != NS+"p" else previous
                anchor = target.get("id") or f"pconv-reference-{i}"
                target.set("id", anchor)
                names[key(caption[1])].append((page, filename, anchor))
                target_elements.add(block)
            previous = block

    for filename, root in documents.items():
        body = root.find(NS + "body")
        if body is None:
            continue
        def walk(parent):
            if parent.tag in (NS+"code", NS+"pre", NS+"a", NS+"script", NS+"style"):
                return
            original = list(parent)
            labels = {} if parent in target_elements else names
            if parent.text:
                _link_text(parent, None, parent.text, labels, filename)
            for child in original:
                href = child.get("href", "")
                internal = re.fullmatch(r"#pconv-target-(\d+)", href)
                if child.tag == NS+"a" and internal:
                    page = int(internal[1])
                    matches = [entry[1:] for entry in names.get(key("".join(child.itertext())), [])
                               if entry[0] == page]
                    target = matches[0] if len(matches) == 1 else pages.get(page)
                    if target:
                        child.set("href", _href(filename, target))
                    else:
                        child.tag = NS+"span"
                        del child.attrib["href"]
                else:
                    walk(child)
                if child.tail:
                    _link_text(parent, child, child.tail, labels, filename)
        walk(body)
    return pages
