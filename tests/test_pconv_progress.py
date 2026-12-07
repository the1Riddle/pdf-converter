from io import StringIO
from threading import Event

import pytest

from pconv_cli.progress import conversion_spinner


class Terminal(StringIO):
    def __init__(self):
        super().__init__()
        self.advanced = Event()

    def isatty(self):
        return True

    def write(self, value):
        count = super().write(value)
        if value.startswith("\r/ "):
            self.advanced.set()
        return count


def test_spinner_animates_and_clears_on_interrupt(monkeypatch):
    terminal = Terminal()
    monkeypatch.setattr("sys.stderr", terminal)
    monkeypatch.delenv("TERM", raising=False)
    with pytest.raises(KeyboardInterrupt):
        with conversion_spinner():
            assert terminal.advanced.wait(2)
            raise KeyboardInterrupt
    assert terminal.getvalue().startswith("\r| Converting PDF to EPUB")
    assert terminal.getvalue().rsplit("\r", 2)[-2].isspace()


@pytest.mark.parametrize("stream,term", [(StringIO(), "xterm"), (Terminal(), "dumb")])
def test_spinner_skips_noninteractive_output(monkeypatch, stream, term):
    monkeypatch.setattr("sys.stderr", stream)
    monkeypatch.setenv("TERM", term)
    with conversion_spinner():
        pass
    assert stream.getvalue() == ""
