"""A list marker at the beginning of a text line, followed by item text."""
import re

BULLET_GLYPHS = frozenset("•‣▪●◦-*")
BULLET_PREFIX = re.compile(r"^\s*[•‣▪●◦*\-]\s+(?=\S)")
