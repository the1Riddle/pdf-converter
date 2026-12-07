"""English CPU OCR using Tesseract's word boxes in rendered page pixels."""
import csv
from itertools import groupby
from pathlib import Path
import subprocess

from doc_page_extractor.structure import build_structured_page
from doc_page_extractor.types import Layout, LayoutKind, OCRPageResult

from ..metering import check_aborted


def check_tesseract():
    try:
        result = subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                                text=True, encoding="utf-8", check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Install Tesseract OCR and its English language data, then rerun setup.") from error
    if "eng" not in result.stdout.splitlines():
        raise ValueError("Install the English Tesseract language pack (eng.traineddata).")


def paragraph_layouts(stream):
    rows = csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
    words = (row for row in rows if row["level"] == "5" and row["text"].strip())
    for _, paragraph in groupby(words, lambda row: (row["block_num"], row["par_num"])):
        lines = []
        boxes = []
        for _, line in groupby(paragraph, lambda row: row["line_num"]):
            tokens = []
            for row in line:
                tokens.append(row["text"])
                x, y = int(row["left"]), int(row["top"])
                boxes.append((x, y, x + int(row["width"]), y + int(row["height"])))
            lines.append(" ".join(tokens))
        left, top, right, bottom = zip(*boxes)
        yield Layout(det=(min(left), min(top), max(right), max(bottom)), text="\n".join(lines),
                     type="text", kind=LayoutKind.TEXT)


def recognize_page(image, context):
    check_aborted(context.check_aborted)
    directory = Path(context.output_dir_path)
    source = directory / "page.png"
    image.save(source)
    with subprocess.Popen(["tesseract", str(source), str(directory / "page"), "-l", "eng", "tsv"],
                          stderr=subprocess.PIPE, encoding="utf-8", errors="replace") as process:
        try:
            while True:
                check_aborted(context.check_aborted)
                try:
                    _, stderr = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if process.returncode:
            raise RuntimeError(f"Tesseract failed: {stderr.strip()}")
    with (directory / "page.tsv").open(encoding="utf-8", newline="") as stream:
        layouts = list(paragraph_layouts(stream))
    return OCRPageResult(layouts=layouts, source="tesseract", structured=build_structured_page(layouts))
