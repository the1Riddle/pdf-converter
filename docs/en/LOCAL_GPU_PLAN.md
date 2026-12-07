# Local GPU support for pconv

Base this work on PR #1, `feature/pconv-cli` at `5dd7bc4381e9afb5fe87cd15709eaac5f2b55bc8`. Use `feature/pconv-local-accelerators` for the follow-up. While #1 is open, target its head branch for a stacked review. After it merges, reconcile the follow-up with main and review the resulting diff.

## What needs to change

In `pconv_cli/__init__.py`, `initialize()` checks `torch.cuda.is_available()`, downloads the DeepSeek model and saves only `{"backend":"local"}`. On the next invocation, `convert()` independently constructs `DeepSeekOCRLocalConfig(local_only=True)`. The `[local]` extra in `pyproject.toml` delegates the runtime to `doc-page-extractor[local]`. Setup, model caching and extraction must therefore agree on both the engine and the device. The goal is a complete, offline PDF-to-EPUB conversion using a non-NVIDIA GPU.

## 1. Prove one hardware path

Start with AMD ROCm on Linux as a proposed first target because it gives us a chance to reuse the existing PyTorch model and its layout output. Record the exact GPU, OS, driver, Python, torch and extractor versions. Audit the installed extractor and model code for device selection, precision assumptions, compiled extensions and attention kernels. Distinguish HIP and CUDA builds using torch build metadata. A device probe alone cannot establish model compatibility.

On real AMD hardware, cache the weights, disable networking, run a scanned page through the actual extractor and build an EPUB. Capture GPU execution with a profiler, peak memory, elapsed time and extracted regions. If a required kernel blocks inference, record the first failing operation. Evaluate a bounded upstream fix if feasible. Otherwise prototype a layout-capable OCR engine with a local adapter feeding PDF Craft's expected page representation. Require text, region types, bounding boxes and reading order before adopting it. Reuse the EPUB writer in either case.

## 2. Wire the verified engine through the CLI

- Add `pconv init --local --device auto|cuda|rocm` for the first milestone. Bare `--local` uses auto. Reject `--device` outside local setup. Auto prefers the existing CUDA path on compatible NVIDIA systems and considers only verified local combinations.
- Use a shared resolver for setup and conversion. Store the resolved device and engine alongside `backend` after successful preflight and model preparation. Read existing local configurations as the legacy DeepSeek path. Keep provider configurations and their API-key handling compatible.
- Keep model caches distinct when engines or model revisions differ. Conversion reopens the selected cache offline. If the configured device disappears, dependencies are incompatible or weights are missing, identify the fault and print a recovery command. Require explicit user action to switch providers.
- Keep hardware dependencies optional. Test installation in the same isolated environment that runs `pconv`. Publish platform-specific commands only for validated combinations.

## 3. Extend coverage one device family at a time

| Candidate | First experiment | Promotion criterion |
| --- | --- | --- |
| AMD on Linux | Existing DeepSeek extractor on a supported ROCm system | Actual OCR kernels run on AMD and the offline EPUB passes layout checks |
| Apple Silicon on macOS | Probe the same model on MPS. If blocked, evaluate a convertible layout-aware model with Core ML | Verified acceleration on the named device, plus acceptable reading order and figure placement |
| Intel GPU | Evaluate a compatible OCR model through OpenVINO with the GPU explicitly selected | Real Intel GPU execution, offline install/cache instructions and the same fixtures passing |

Treat each OS and device combination as a separate compatibility claim. In particular, Windows needs its own runtime, Poppler installation and end-to-end validation. Document hardware access and test results before prioritizing the second platform. ONNX Runtime lists [execution providers](https://onnxruntime.ai/docs/execution-providers/) and documents [Intel GPU selection](https://onnxruntime.ai/docs/execution-providers/OpenVINO-ExecutionProvider.html) and [Core ML](https://onnxruntime.ai/docs/execution-providers/CoreML-ExecutionProvider.html). Model compatibility and actual device placement need separate verification.

## 4. Release criteria

Extend `tests/test_pconv_providers.py` or adjacent CLI tests for explicit and automatic selection, legacy configs, remote configurations, missing runtimes, unavailable devices and failed setup preserving a working config. Exercise setup and conversion in fresh processes to catch settings that fail to persist.

Run clean-install hardware smoke tests on NVIDIA and the first supported non-NVIDIA GPU. After initial setup, convert a scanned page and a multipage, two-column PDF with a figure and caption while outbound networking is disabled. Inspect the EPUB for expected text, reading order and image placement. Compare with the current CUDA output on the same files, and record differences, runtime, memory and evidence of GPU execution. Keep mocked CLI tests in regular CI and record reproducible hardware runs for release review.

Update `README.md`, `docs/en/INSTALLATION.md` and CLI help with the tested hardware matrix, install command, cache requirements and recovery steps. Ship the first verified backend independently of later platform experiments.
