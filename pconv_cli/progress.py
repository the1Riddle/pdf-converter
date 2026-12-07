"""One-line feedback for interactive PDF conversions."""
from contextlib import contextmanager
from itertools import cycle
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
