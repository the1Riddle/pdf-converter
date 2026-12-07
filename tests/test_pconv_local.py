import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from pconv_cli import config_path, main


def set_runtime(monkeypatch, runtime, available=True):
    version = SimpleNamespace(hip="test" if runtime == "rocm" else None,
                              cuda="test" if runtime == "cuda" else None)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        version=version, cuda=SimpleNamespace(is_available=lambda: available)))


@pytest.mark.parametrize(("runtime", "flags"), [
    ("cuda", []), ("cuda", ["--device", "cuda"]), ("rocm", ["--device", "rocm"]),
])
def test_local_setup_and_conversion(tmp_path, monkeypatch, runtime, flags):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    set_runtime(monkeypatch, runtime)
    with patch("pconv_cli.setup_poppler"), patch("pdf_craft.PDFCraft") as craft:
        assert main(["init", "--local", *flags]) == 0
        saved = json.loads(config_path().read_text())
        assert saved == {"backend": "local", "engine": "deepseek-ocr", "device": runtime}
        warm = craft.return_value.predownload_models.call_args.kwargs["ocr"]
        source = tmp_path / "scan.pdf"
        source.touch()
        assert main([str(source), str(tmp_path / "scan.epub")]) == 0
        offline = craft.call_args.kwargs["pdf"].ocr
        assert offline.local_only and offline.models_cache_path == warm.models_cache_path


@pytest.mark.parametrize(("runtime", "device", "available"), [
    ("rocm", "auto", True), ("cuda", "rocm", True), ("rocm", "cuda", True),
    ("cpu", "cuda", False), ("rocm", "rocm", False),
])
def test_failed_setup_preserves_config(tmp_path, monkeypatch, runtime, device, available):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    set_runtime(monkeypatch, runtime, available)
    path = config_path()
    path.parent.mkdir()
    path.write_text('{"backend":"deepseek"}')
    with patch("pconv_cli.setup_poppler"), patch("pdf_craft.PDFCraft") as craft:
        assert main(["init", "--local", "--device", device]) == 1
        craft.assert_not_called()
    assert path.read_text() == '{"backend":"deepseek"}'


def test_legacy_cuda_and_changed_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config_path().parent.mkdir()
    config_path().write_text('{"backend":"local"}')
    source = tmp_path / "scan.pdf"
    source.touch()
    args = [str(source), str(tmp_path / "scan.epub")]
    with patch("pdf_craft.PDFCraft") as craft:
        set_runtime(monkeypatch, "cuda")
        assert main(args) == 0
        craft.reset_mock()
        set_runtime(monkeypatch, "rocm")
        assert main(args) == 1
        craft.assert_not_called()


def test_device_requires_local():
    with pytest.raises(SystemExit) as exc:
        main(["init", "--device", "rocm"])
    assert exc.value.code == 2
