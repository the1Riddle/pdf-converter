# CPU-only OCR for pconv

Build on `feature/pconv-local-accelerators` at `6135a3f`. The proposed interface is:

```sh
pconv init --local --device cpu
pconv scan.pdf book.epub
```

The device choice applies to subsequent conversions, including on machines that also have GPUs. For the first release, CPU selects Tesseract with the English language pack. The existing EPUB pipeline still owns PDF rendering, page assembly and output. Success means a real scanned PDF becomes a readable EPUB offline on a CPU-only machine.

## 1. Dispatch before GPU setup

In `pconv_cli/__init__.py`, accept `cpu` as an explicit local device. Both initialization and conversion must select the local engine before calling the torch-based GPU resolver or constructing a DeepSeek config. Reuse the existing saved settings shape:

```json
{"backend": "local", "engine": "tesseract", "device": "cpu"}
```

Validate Poppler, the Tesseract executable and the required language data before replacing the user's config. Give an actionable installation error if any are missing. CPU setup uses system OCR data and skips the DeepSeek model download. On conversion, construct a typed Tesseract OCR config from the saved settings. Reject inconsistent engine/device pairs. Preserve legacy local configs, CUDA, explicit ROCm and remote provider behavior. Keep automatic selection as defined on the parent branch.

## 2. Integrate CPU recognition at the page boundary

Add a CPU config in `pdf_craft/ocr_config.py` and route it through the page extraction pipeline to a Tesseract adapter. Trace all config-type checks, engine names used for page caching, and device-number scheduling as well as `pdf_craft/pdf/page_extractor.py`. CPU pages must reach the adapter with no GPU discovery, vendor client or DeepSeek model preparation. Separate cached OCR results by engine so a prior GPU conversion cannot mask CPU results.

Feed the rendered page image to Tesseract and parse TSV word rows. Group words by block, paragraph and line, preserve the OCR reading order and convert image-pixel boxes to the coordinate convention required by the existing page representation. Emit ordinary text regions for the first milestone. Handle empty pages, Unicode, OCR subprocess errors and cancellation with the existing page error and cleanup behavior. Evaluate figures, captions and tables separately before claiming layout fidelity.

## 3. Prove CPU-only operation

- Exercise init and conversion in separate processes from a clean base installation with Poppler, Tesseract and English data. Exclude torch and the GPU extra. Block outbound networking during conversion. These conditions catch accidental model downloads and GPU imports.
- Verify explicit CPU selection on a simulated GPU-equipped host by making GPU probing and DeepSeek construction fail the test if invoked. Cover missing language data, failed reinitialization preserving the old config, CPU/GPU cache separation and existing CLI provider tests.
- Run a real image-only scan containing known sentences. Open the resulting EPUB, check sentence and paragraph order, and record CPU model, page count, elapsed seconds per page and peak memory. Then inspect the existing two-column and figure-caption fixtures. Record reading-order and figure limitations in the installation guide.
- Update CLI help, README and installation docs with the tested command, OS packages and language-pack requirement. Keep setup offline-capable once those packages are installed.

## If the same DeepSeek weights must run on CPU

Treat this as a separate experiment behind the same device contract. In doc-page-extractor 1.2.4 the loader enumerates CUDA devices and explicitly calls `model.to(torch.bfloat16).cuda(device_number)`. A CLI flag alone cannot change that call. A DeepSeek CPU port needs device-aware loading and input tensor placement, a CPU-compatible dtype and attention implementation, and an audit of the downloaded model's inference code for other CUDA operations. Benchmark memory, page time and output quality on real CPU hardware before exposing that engine choice. The Tesseract milestone can ship independently.
