"""One-line feedback for interactive PDF conversions."""
from contextlib import contextmanager
from itertools import cycle
import logging
import os
import sys
from threading import Event, Thread
from time import monotonic


@contextmanager
def conversion_spinner():
    stream = sys.stderr
    if not stream.isatty() or os.environ.get("TERM") == "dumb":
        yield
        return

    stopped = Event()
    started = monotonic()
    frames = cycle("|/-\\")
    width = 0

    def draw():
        nonlocal width
        elapsed = int(monotonic() - started)
        line = f"{next(frames)} Converting PDF to EPUB ({elapsed}s)"
        width = len(line)
        stream.write("\r" + line)
        stream.flush()

    def animate():
        while not stopped.wait(0.15):
            draw()

    draw()
    worker = Thread(target=animate, name="pconv-spinner", daemon=True)
    worker.start()
    try:
        yield
    finally:
        stopped.set()
        worker.join()
        stream.write("\r" + " " * width + "\r")
        stream.flush()


@contextmanager
def annotation_warnings():
    """Report repeated pdfinfo link warnings once, after the spinner clears."""
    logger = logging.getLogger("pdf_craft.pdf.poppler")
    seen = Event()

    def collect(record):
        if record.msg == "Poppler %s: %s" and record.args and record.args[0] == "pdfinfo":
            lines = record.args[1].splitlines()
            if lines and all(line.strip() == "Syntax Warning: Bad annotation destination" for line in lines):
                seen.set()
                return False
        return True

    logger.addFilter(collect)
    try:
        yield
    finally:
        logger.removeFilter(collect)
        if seen.is_set():
            print("PDF warning: Poppler found an invalid annotation destination. "
                  "An internal link may be broken.", file=sys.stderr)
