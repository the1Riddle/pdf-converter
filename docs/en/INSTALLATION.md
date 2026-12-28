# Installation Guide

For the `pconv` CLI, choose [local CPU OCR](#run-pconv-locally-on-cpu), [remote OCR](#remote-ocr), [local NVIDIA GPU OCR](#run-pconv-locally-on-an-nvidia-gpu), or the [experimental AMD Linux path](#try-local-ocr-on-amd-linux). For the Python library, start with [Choose an installation](#choose-an-installation).

## pconv command line (this fork)

### Remote OCR

For a user-wide command in Codespaces or on Linux with uv installed, run:

```bash
uv tool install --force --python 3.12 'git+https://github.com/the1Riddle/pdf-converter.git@feature/pconv-cli'
uv tool update-shell
```

Open a fresh terminal after updating PATH. The tool has its own environment; run these commands as your normal user. To install directly from a local checkout instead, use the virtual environment instructions below.

Install this fork with Python 3.11–3.13. In a virtual environment, run:

```bash
python -m pip install .
pconv init
pconv ~/Downloads/book.pdf
pconv ~/Downloads/book.pdf ~/Books/my-edition.epub
```

With no destination, pconv creates `~/Documents/book.epub`. You can also pass an existing directory. Missing output parent directories are created.

Setup checks Poppler and installs missing system dependencies using apt-get on Debian/Ubuntu or Homebrew on macOS. Other platforms need Poppler installed first (see below). The default backend sends page images to the official DeepSeek OCR service. Set `DEEPSEEK_API_KEY` or enter a key during setup. Prompted keys are saved in the user's pconv configuration. Environment keys are read at conversion time.

To use a vision-capable chat model for page OCR, run `pconv init --provider PROVIDER --model MODEL_ID` with the exact model ID enabled for your account. Providers are `openai` (OPENAI_API_KEY), `google` (GEMINI_API_KEY), and `anthropic` (ANTHROPIC_API_KEY). You may enter the key interactively. Setup selects a single provider for subsequent conversions. These models are asked to transcribe regions with bounding boxes; check reading order and figure placement on a sample page first.

### Run pconv locally on CPU

Use the base package and the system Tesseract executable for scanned text. On Debian/Ubuntu, install the system packages with:

```bash
sudo apt-get install poppler-utils libpoppler-glib8 tesseract-ocr tesseract-ocr-eng
```

Install this branch in an active Python 3.11–3.13 virtual environment, then select CPU once:

```bash
python -m pip install 'git+https://github.com/the1Riddle/pdf-converter.git@feature/pconv-cpu-ocr'
pconv init --local --device cpu
pconv scan.pdf book.epub
```

English is the default. For mixed English and Arabic on Debian/Ubuntu, install the Arabic pack and save the language selection:

```bash
sudo apt-get install tesseract-ocr-ara
pconv init --local --device cpu --ocr-lang eng+ara
```

Use `--ocr-lang ara` for Arabic alone. Setup checks the requested packs against `tesseract --list-langs`. On scans, CPU mode recognizes a printed “Chapter 1” or Roman-numeral chapter marker followed by a display title. It uses the composed page pixels to capture framed illustrations and diagrams, including Arabic lettering within the artwork. Running text is searchable. Small Arabic labels and transliterations can require review. When bilingual OCR mixes scripts in a dense grid of isolated, low-confidence symbols, the converter keeps the scanned grid as an illustration.

Conversions use the saved device, work offline, and require neither a GPU nor PyTorch. The CPU engine preserves recognized bullet items as EPUB lists. Wrapped lines can continue within an item, and the heading and introductory paragraph stay separate. EPUB readers reflow line lengths and list indentation to fit the screen. For multi-column scans, review the EPUB for page numbers or split words interrupting a paragraph. When Poppler’s `pdftohtml` is available, CPU mode also preserves embedded raster illustrations on pages with a text layer and recognizes nearby numbered English figure captions and prominent bold headings. For scanned contents pages with a distinct right-hand number column, CPU mode pairs each entry with its printed page number and keeps wrapped titles together. When at least two chapter titles establish a consistent printed-to-PDF page offset, the EPUB links the entries to their source pages and expands a flat chapter navigation list with subsections. Scanned index pages headed “Index” with term and page-number entries preserve each term on a separate line, with hanging indents for wrapped references in the EPUB.

CPU mode reconstructs tables from aligned PDF text with a numbered caption or bold header. On scans it can infer cells from complete rectangular grid lines. Complex spans and faint or missing rules can lose structure. A small illustration aligned beside a paragraph can share a row with it in the EPUB; narrow readers can stack the pair. Vector-only diagrams, original typography, and equations can lose formatting.

On PDFs with selectable text, CPU mode recognizes code using font information, character spacing, and groups of lines with programming syntax. It preserves line breaks and reconstructs indentation from the printed positions. On scans it can also recognize a listing from successive OCR lines. OCR errors can affect punctuation and indentation. It uses the PDF’s clickable area to keep surrounding prose outside a link. A standalone chapter number and its display title can form one EPUB chapter opening, including titles split across lines. It keeps the visible label on supported PDF links, maps internal page destinations into the EPUB, and makes printed web addresses clickable. Numbered chapter and figure references can also link to a uniquely identified heading or illustration. On image-only scans, recognition depends on the visible text, so a hidden URL behind a label cannot be recovered from the pixels alone.

On Debian 13 with Tesseract 5.5.0 and an AMD EPYC 9V74, the CLI converted a one-page, two-sentence image-only English scan in 2.6 seconds including startup, with approximately 193 MiB peak process RSS. Both sentences appeared in order. The repository's two-column fixture produced readable prose with occasional OCR errors. Chinese body text needs a matching OCR language model.

### Run pconv locally on an NVIDIA GPU

On Linux, run `nvidia-smi` in the terminal where you will run `pconv`. It should list your GPU and driver. In a container or Codespace, the GPU must be visible inside that environment. You will also need sufficient GPU memory for the OCR model and disk space for its weights.

Install the CLI for your user with a current version of uv. The `[local]` extra installs the local OCR runtime, and `--torch-backend auto` lets uv select a PyTorch build for the detected driver. Use the same command to switch an existing remote-only installation to local OCR.

```bash
uv tool install --force --python 3.12 --torch-backend auto \
  'pdf-craft[local] @ git+https://github.com/the1Riddle/pdf-converter.git@feature/pconv-cli'
uv tool update-shell
```

Open a fresh terminal. Check CUDA using the Python interpreter that runs the CLI:

```bash
"$(uv tool dir)/pdf-craft/bin/python" -c 'import torch; print("PyTorch", torch.__version__, "CUDA", torch.version.cuda, "GPU available", torch.cuda.is_available())'
```

Continue when the output includes `GPU available True`. If it prints `False`, check GPU visibility with `nvidia-smi` and repeat the install with a CUDA backend compatible with your driver and PyTorch version. See the [uv PyTorch guide](https://docs.astral.sh/uv/guides/integration/pytorch/) and [PyTorch installation selector](https://pytorch.org/get-started/locally/).

Initialize once while online to check Poppler and download the DeepSeek OCR model. Local mode requires no API key. After setup, conversions use the cached model and can run offline:

```bash
pconv init --local
pconv ~/Downloads/book.pdf
```

The resulting ebook is `~/Documents/book.epub`. To choose the destination, pass it as the second argument, for example `pconv ~/Downloads/book.pdf ~/Books/my-edition.epub`.

### Try local OCR on AMD Linux

ROCm is opt-in while hardware validation is pending. From a checkout of
`feature/pconv-local-accelerators`, use a fresh virtual environment. Install
the ROCm builds of PyTorch and torchvision recommended for your GPU and driver
using the [PyTorch installer](https://pytorch.org/get-started/locally/), then run:

```bash
python -m pip install '.[local]'
python -c 'import torch; print(torch.__version__, torch.version.hip, torch.cuda.is_available())'
pconv init --local --device rocm
```

The probe should print a HIP version and `True`. Local setup downloads the DeepSeek
model. Conversion checks the saved runtime and reads the cached weights. GPU
visibility alone does not verify OCR kernel compatibility. The extractor loads the
model in BF16 and selects eager attention when the optional FlashAttention package
is absent. Start with eager attention for the first hardware run.

For a hardware smoke test, disconnect networking after setup and run the following
commands from the checkout, using fresh output filenames:

```bash
pconv tests/assets/pdf/double_column.pdf double-column-rocm.epub
pconv tests/assets/pdf/figure-caption.pdf figure-caption-rocm.epub
```

Check the EPUB reading order against the two-column original and check figure and
caption placement against the second PDF. Capture an inference kernel trace using
your ROCm profiler. Record GPU model, driver, HIP and package versions, peak GPU
memory, elapsed time and the first failing operation if conversion stops.
CUDA users can continue using `pconv init --local`. To switch runtimes, rerun
setup with the matching PyTorch build and explicit device.

## Choose an installation

For vendor OCR, install:

```bash
python -m pip install pdf-craft
```

Vendor OCR uses a remote service, so CUDA is not required locally. You will still need the provider URL, model name, and credentials in your Python configuration.

For local OCR on a CUDA-capable NVIDIA GPU, install the local extra instead:

```bash
python -m pip install "pdf-craft[local]"
```

The extra supplies the Python runtime for local models. It does not choose a PyTorch wheel for your platform. Install a CUDA-compatible PyTorch build that matches your Python version, driver, and operating system. If you are unsure, use vendor OCR.

## Requirements

- Python `>=3.11,<3.14`
- Poppler for PDF conversion, OCR extraction, and PDF patching. Patching renders
  source pages only to sample local erasure colors; it does not rasterize them into
  the output.
- Ghostscript for PDF patching. It compiles the source page into a visual-only
  layer, so the original text cannot be selected beneath translated text.
- Network and valid credentials for vendor OCR
- A CUDA-capable NVIDIA GPU, matching PyTorch, model storage, and adequate VRAM for local NVIDIA DeepSeek OCR
- Tesseract and English language data for local CPU OCR

PySide6/Qt is installed as a Python dependency. PDF patching also needs suitable
local fonts. Vector inline-formula rendering is optional: when enabled it needs
Matplotlib plus a TeX installation whose `latex` command is available. Without either
runtime, or when one formula cannot render, patching continues with readable plain
text for that formula.

Using a virtual environment is recommended:

```bash
python3.11 -m venv .venv
source .venv/bin/activate  # macOS / Linux
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install pdf-craft
```

## Install Poppler

The default PDF reader uses `pdfinfo` and `pdftoppm` with local and vendor OCR.
Publication page labels use Poppler's GLib API; install `libpoppler-glib8` (or the
distribution's ABI-equivalent package) on Linux. macOS Homebrew Poppler supplies
it; Windows deployments must make the corresponding DLLs discoverable to Python.
Custom handlers provide their own business reads/renders; no automatic full-input
validation runs. See [optional input assertions](ERROR_HANDLING.md#optional-input-assertions).


```bash
# macOS
brew install poppler

# Debian / Ubuntu
sudo apt-get update && sudo apt-get install poppler-utils libpoppler-glib8
```

On Windows, install a Poppler binary distribution and add its `bin` directory to `PATH`. The built-in Poppler adapter is selected automatically; `PDFOptions.pdf_handler` is reserved for async custom handlers.

Check the installation with `pdfinfo -v`.

For direct native reads with a non-PATH installation, use
`pdf_pages_count(path, pdf_handler=DefaultPDFHandler(poppler_path=directory))`
(`DefaultPDFHandler` is imported from `pdf_craft.pdf`). The same directory is
used for reading; invalid directories still fail.

Keep the PDF backends current when upgrading an existing deployment. PDF Craft
requires pypdf 6.21.2 or later within the 6.x series. Poppler is installed
separately: updating the Python package does not update the system tools.

```bash
python -m pip install --upgrade pdf-craft
# macOS
brew update
brew upgrade poppler
# Debian / Ubuntu: update to the versions available in your distribution
sudo apt-get update
sudo apt-get install --only-upgrade poppler-utils libpoppler-glib8
```

Backend upgrades do not guarantee that a previously unsupported document becomes compatible.

## Install Ghostscript for PDF patching

PDF patching requires the Ghostscript command-line executable:

```bash
# macOS
brew install ghostscript

# Debian / Ubuntu
sudo apt-get update && sudo apt-get install ghostscript
```

On Windows, install Ghostscript and add `gswin64c.exe` to `PATH`. Confirm that
`gs --version` (or `gswin64c --version`) works in the same environment that
runs Python.

## Optional: vector inline formulas in patched PDFs

`PatchTextOptions(render_inline_formulas=True)` is the default. When Matplotlib and
TeX are available, inline LaTeX is written back as a vector PDF fragment; otherwise
pdf-craft falls back to readable plain text rather than failing the PDF.

Install Matplotlib in the environment running pdf-craft and install a TeX
distribution that exposes `latex` on `PATH`. This is independent of OCR and is not
required when plain-text formula fallback is acceptable.

## Local OCR setup

Run `nvidia-smi` to confirm that the NVIDIA driver and GPU are visible. Then use the [PyTorch installation selector](https://pytorch.org/get-started/locally/) to install an appropriate CUDA build. Confirm it with:

```bash
python -c "import torch; print(torch.__version__); print(torch.cuda.is_available())"
```

Local OCR requires `True`. Models download on first use by default. To pre-download a model and later run without downloads:

```python
from pdf_craft import DeepSeekOCRLocalConfig, PDFCraft, PDFOptions

PDFCraft().predownload_models(ocr=DeepSeekOCRLocalConfig(models_cache_path="models"))
craft = PDFCraft(pdf=PDFOptions(ocr=DeepSeekOCRLocalConfig(
    models_cache_path="models", local_only=True,
)))
```

## Verify the package

```bash
python -c "import pdf_craft; print(pdf_craft.__file__)"
```

This verifies installation only; it does not download a model or call an OCR service. See the [OCR Backend Guide](OCR_BACKENDS.md) for runtime configuration and [Troubleshooting](TROUBLESHOOTING.md) for common setup failures.
