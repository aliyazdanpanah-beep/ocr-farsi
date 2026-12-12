# Bina OCR engine (optional, non-commercial)

ParsExtract can read scans and images with [Bina 0.4 Microscopy](https://huggingface.co/Reza2kn/Bina-0.4-Microscopy),
a small Persian page OCR (printed text, handwriting, forms) that runs on a laptop CPU through ONNX Runtime.
Tesseract stays the default engine and the fallback.

> **Licence: CC BY-NC 4.0 – NON-COMMERCIAL use only.** The Bina model and code are not part of ParsExtract and are
> not bundled with it. You download them yourself, and you are responsible for using them only for non-commercial
> purposes. ParsExtract's own licence does not change this. Do not enable Bina in a commercial product or service.

## Install and setup

```bash
pip install "parsextract[bina]"               # onnxruntime, opencv, rapidfuzz, huggingface_hub, ...
parsextract bina download --accept-license    # fetches the pinned model files into models/bina/ (~80 MB)
parsextract bina check                        # [OK] when everything is in place
```

`--accept-license` is required: it confirms you will use Bina for non-commercial purposes only.
The download is pinned to one upstream commit, because `microscopy.py` from that repository is executed. Only the
ONNX/CPU files are fetched (no PyTorch weights, charts or examples).

Important:
- Installing the Python extra does **not** download the model.
- The model must be downloaded explicitly before use.
- `parsextract bina check` reports whether the model files and Python dependencies are ready.

## Use

```bash
parsextract process --bina
```

For this run the OCR order becomes **Bina → (your other configured engines) → Tesseract**. Every `--bina` run prints
the licence notice. The existing fallback chain does the rest; Tesseract takes over whenever

| Situation | Attempt recorded for Bina |
|---|---|
| model files or Python packages missing | `skipped` (reason shown, e.g. run `bina download`) |
| Bina crashes, cannot load, or times out (`extraction.timeout_seconds`, per page) | `error` (`ocr_failed` / `ocr_timeout`) |
| Bina's text is rejected by the validator (empty, garbled, ...) | `rejected` |

If Bina is not ready, `process --bina` prints a warning and continues with Tesseract; it never stops the run.
`--bina` cannot be combined with `--ai-only` (AI-only runs skip local OCR).

To make it permanent, put it in the config instead of the flag: `[ocr] providers = ["bina", "tesseract"]`.

## Model location and configuration

- Default model directory: `models/bina` (resolved relative to the project base dir unless absolute).
- Config key: `[ocr] bina_model_dir`
- Environment variable: `PARSEXTRACT_BINA_DIR`
- `parsextract bina download --dir <path>` can download to a custom folder for that command; to use that folder during processing, set `bina_model_dir` / `PARSEXTRACT_BINA_DIR` to the same path.

## Options (`[ocr]` in `config/parsextract.toml`)

| Option | Default | Meaning |
|---|---|---|
| `bina_model_dir` | `models/bina` | where the model files live (also `PARSEXTRACT_BINA_DIR`) |
| `bina_reader` | `reader.onnx` | `reader.int8.onnx` is about 1.3x faster for slightly higher error |
| `bina_single` | `false` | main detector only: about 2x faster, clearly weaker on tables |
| `bina_threads` | `4` | ONNX Runtime threads |

`confidence` in the output is filled only with `ocr.compute_confidence = true`; it is a length-weighted mean of the
model's line scores, not a calibrated probability.

## Practical limits and resources

- Runs on CPU via ONNX Runtime (no GPU required by the current integration).
- Model download is roughly ~80 MB (plus Python dependencies).
- Speed/quality trade-offs depend on `bina_reader`, `bina_single`, page complexity, and CPU.
- Very large or dense pages may be slower; the normal extraction timeout applies.

## Known limits (from the model card)

Tables are weak, reading order on busy handwritten forms can be wrong, `+ < >` are often dropped, very dense pages are
detected at 1024 px (crop them first), and historical manuscripts are unsupported. ParsExtract's own quality checks
are heuristics, not accuracy; compare engines on your own documents.
