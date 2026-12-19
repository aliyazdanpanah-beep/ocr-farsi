[![PyPI version](https://img.shields.io/pypi/v/ocr-farsi)](https://pypi.org/project/ocr-farsi/)
[![Python versions](https://img.shields.io/pypi/pyversions/ocr-farsi)](https://pypi.org/project/ocr-farsi/)
[![Downloads](https://img.shields.io/pypi/dm/ocr-farsi)](https://pypi.org/project/ocr-farsi/)

[![PyPI Deployment](https://img.shields.io/badge/PyPI-Deployed-success)](https://github.com/aliyazdanpanah-beep/ocr-farsi/deployments/activity_log?environments_filter=pypi)

# ParsExtract

Open-source, configurable text extraction for **Persian documents**, built as the first
ingestion layer of RAG pipelines. Drop files in `data/`, get one structured JSON and one Markdown file per file in `output/`.

> Status: v1.2.5. Persian guide: [README.fa.md](README.fa.md).
> Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Changelog: [CHANGELOG.md](CHANGELOG.md).

## Website
[ocr-farsi-docs](https://ocr-farsi-docs.vercel.app/)

## What's new

- **v1.2.5:** XLSX row extraction preserves trailing pipe characters and meaningful cell content; only truly empty trailing cells are removed.
- **v1.2.4:** an OCR engine that has already passed validation is treated as final; another OCR engine is not unnecessarily run over its remaining blank pages.

Full history: [CHANGELOG.md](CHANGELOG.md).
---

## How it works

Each file runs through a chain: **native extraction → local OCR → AI provider (opt-in)**.
After every stage an independent validator accepts or rejects the output; a rejected or failed
stage falls through to the next one. One failing document never stops the run.
Mixed PDFs are handled per page: only pages without text are sent to OCR. A document that already passed
validation is never sent to an AI provider just because some of its pages stay empty (they may be blank).

Supported now: PDF (text and scanned), DOCX, XLSX, PPTX, TXT, MD, CSV, and images (PNG, JPG, TIFF, WebP, BMP).

- **Multi-page TIFF** is one document with one page per frame; phone photos are turned upright by their
  EXIF orientation; 16-bit scans are scaled (not clipped) and transparent backgrounds become white.
- **PPTX** gives one page per slide: text (also inside groups), tables (as `cell | cell` rows, structure in
  `meta.tables`) and speaker notes in `meta.notes`. Slide numbers, dates and footers are skipped. Slides made
  only of pictures have no text (OCR for presentations is not supported). Legacy `.ppt` is not supported.

## Installation

Requires **Python 3.11+**. Install the PyPI package as `ocr-farsi` (the CLI command remains `parsextract`).

Base install (native extraction for PDF/DOCX/XLSX/PPTX/TXT/MD/CSV):

```bash
pip install ocr-farsi
```

Optional extras:

```bash
pip install "ocr-farsi[ocr]"   # local OCR (pytesseract, Pillow, pypdfium2)
pip install "ocr-farsi[ai]"    # page rendering for AI providers (Pillow, pypdfium2)
pip install "ocr-farsi[bina]"  # optional Bina OCR engine (ONNX Runtime + model download step)
```

Notes:
- `ocr` installs Python packages only. The **Tesseract** binary and Persian language data (`fas`) must be installed separately on the system (see [Installing Tesseract](#installing-tesseract-for-local-ocr)).
- `ai` does not enable AI by itself; AI fallback is off by default and only runs when you enable it.
- `bina` installs Python dependencies only. The Bina model files are downloaded separately and are **CC BY-NC 4.0 (non-commercial use only)** (see [Optional Bina OCR engine](#optional-bina-ocr-engine-non-commercial)).

## Quick start

```bash
pip install ocr-farsi
parsextract init

# verify your environment (optional but useful)
parsextract --version

# put files in data/, then process
cp your-files/* data/
parsextract process
parsextract report
```

Common options:

```bash
parsextract process -v                       # verbose details
parsextract process --spacing rules          # off | rules | segment (default: rules)
parsextract process --bina                   # optional Bina OCR (after setup)
parsextract process --ai                     # enable AI fallback (sends pages to configured endpoints)
```

Persian spacing normalisation is controlled by `[normalize] spacing` in the config or
`--spacing off|rules|segment` on the command line. `rules` (default) fixes half-spaces and
punctuation spacing; `segment` additionally splits glued words with a built-in word list; `off`
keeps the previous behaviour. Every page preserves its pre-normalisation text in `text_raw`.
Details: [docs/persian-spacing.md](docs/persian-spacing.md).

## Privacy

AI fallback is **off by default**. With `--ai` (or `ai.enabled = true`) pages that local
extraction cannot read are sent to the AI endpoints you declared in `.env`. Every send is logged
(without content). Endpoints (URL, API key, model) live only in `.env` / environment variables;
keys are redacted from logs. Only enable AI for documents you are allowed to share with the configured provider.

### AI endpoints

The code knows no AI company or model. Each numbered slot in `.env` is one model, and the slot
number is the fallback order (if a model fails or its output is rejected, the next one is tried):

```
AI_1_BASE_URL=https://api.groq.com/openai/v1
AI_1_API_KEY=...
AI_1_MODEL=<a vision-capable model of that service>

AI_2_BASE_URL=https://openrouter.ai/api/v1
AI_2_API_KEY=...
AI_2_MODEL=...
```

Any service with an OpenAI-compatible chat API works (OpenAI, Groq, OpenRouter, Together, Ollama,
vLLM, ...); a local server on `localhost` needs no key. `AI_<n>_STYLE=gemini` selects Google's
native API, `AI_<n>_NAME` sets a label for logs. The model must accept images. Run
`parsextract doctor` to check every slot with one tiny synthetic image before a real run. Details,
safety rules and migration from the old `GROQ_API_KEY`-style variables: [docs/ai-endpoints.md](docs/ai-endpoints.md).

#### Interactive setup

```bash
parsextract ai setup
```

A short wizard asks for the API key (typed hidden), base URL, model name, API style (`openai` or `gemini`) and an
optional name, shows a summary (the key is masked) and, after you confirm, adds the endpoint to `.env` using the
same `AI_<n>_*` variables as above. It never changes or replaces existing slots: the new endpoint takes the next
free slot, so the fallback order stays as it was. Comments and unrelated variables in `.env` are preserved, and the
file is written atomically with owner-only permissions where the OS supports it. Afterwards it can run the
`doctor` check for the new endpoint only (synthetic image, no document data). The wizard needs a terminal; in CI or
scripts keep configuring `.env` by hand, which remains fully supported. Never pass keys as command-line arguments.

## Optional Bina OCR engine (non-commercial)

```bash
pip install "ocr-farsi[bina]"
parsextract bina download --accept-license   # model is CC BY-NC 4.0: non-commercial use only
parsextract bina check
parsextract process --bina                   # Bina first, Tesseract as the automatic fallback
```

Bina is off by default and never bundled. If it is missing, fails, times out, or its output is rejected by the
validator, the run falls back to Tesseract. Details and licence terms: [docs/bina.md](docs/bina.md).

## Output (schema 1.1)

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) §12. `confidence` is `null` unless the engine reports one;
`text_raw` keeps the page text before spacing normalisation; `internal_quality_score` is a
heuristic, **not** accuracy.

### Markdown for RAG

`parsextract process` also writes `report.md` next to every `report.json` (same name and folder, whichever method
extracted the text; no extra command or flag). It is rendered from the same data as the JSON and is meant to be
loaded and chunked directly: YAML front matter (source, format, SHA-256, language, extraction method, page count),
one `# file name` title, then `## Page N` / `## Slide N` / `## Sheet: name` sections, so chunks can be cut at
headings and cited by page. Spreadsheets become Markdown tables. Pages without text are left out and listed in
`empty_pages`. A document that failed gets no `.md` (an old one is removed). Details: [docs/markdown-output.md](docs/markdown-output.md).

## Lexicon coverage

Words from natively read Word, Excel, text and Markdown files are learned automatically into `lexicon/lexicon.sqlite`
(each file once, by SHA-256). Every other completed document (scanned PDF, image, AI output) gets a coverage figure:
the share of its Persian words that the dictionary knows, plus the share of non-Persian letters. It is reported in the
terminal and in the JSON (`lexicon` block) and **never changes the text or decides acceptance**; nothing is auto-corrected.
It measures lexical validity, not accuracy, and is flagged unreliable until the dictionary is large (`[lexicon] min_words`).
Disable with `--no-lexicon`. See [docs/lexicon-coverage.md](docs/lexicon-coverage.md).

## Tests

```bash
pip install -e ".[dev]"
pytest
```

All AI endpoint styles are tested with mocks; no network or API key is needed.

## Known limitations

- Persian PDFs whose text layer is stored in visual order: reversed words are detected and rejected, but a reversed word *order* is not.
- Real Persian OCR quality is unmeasured until the benchmark dataset (`benchmarks/`) exists.
- No parallel processing or resume yet (open decisions in the architecture doc).

## Installing Tesseract (for local OCR)

Scanned PDFs and images are read with [Tesseract](https://github.com/tesseract-ocr/tesseract).
ParsExtract needs two things on your machine, in addition to `pip install "ocr-farsi[ocr]"`:

1. the **`tesseract` program**, reachable on your `PATH`
2. the **Persian language data** (`fas`). English (`eng`) is optional but useful for mixed documents.

Text-only files (DOCX, XLSX, PPTX, TXT, MD, CSV, and PDFs that already contain text) work without Tesseract.

### Linux

```bash
# Debian / Ubuntu
sudo apt update
sudo apt install tesseract-ocr tesseract-ocr-fas tesseract-ocr-eng

# Fedora
sudo dnf install tesseract tesseract-langpack-fas tesseract-langpack-eng

# Arch
sudo pacman -S tesseract tesseract-data-fas tesseract-data-eng
```

### macOS (Homebrew)

```bash
brew install tesseract tesseract-lang
```

`tesseract-lang` contains the language data for all languages, including Persian (`fas`).

### Windows

1. Install the Windows build from [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki)
   (or run `winget install UB-Mannheim.TesseractOCR`).
2. In the installer, open **Additional language data** and tick **Persian** (and **English** if you want it).
3. Add the install folder (by default `C:\Program Files\Tesseract-OCR`) to your `PATH`:
   *Start → "Edit the system environment variables" → Environment Variables → Path → New*.
4. Open a **new** terminal so the new `PATH` is picked up.

### Check that it works

```bash
tesseract --version
tesseract --list-langs
```

The list must contain `fas` (and `eng` if you installed it). Then:

```bash
pip install "ocr-farsi[ocr]"
parsextract init
# put a scanned PDF or an image into data/
parsextract process -v
```

In the summary, a scanned file should show `OCR: 1`.

### Adding Persian by hand (when your package has no `fas` package)

1. Run `tesseract --list-langs`. The first line shows the data folder, for example
   `/usr/share/tesseract-ocr/5/tessdata/` (macOS/Homebrew: `$(brew --prefix)/share/tessdata`).
2. Download `fas.traineddata` from the
   [`tessdata_fast`](https://github.com/tesseract-ocr/tessdata_fast) repository
   (smaller and faster) or [`tessdata_best`](https://github.com/tesseract-ocr/tessdata_best)
   (slower, usually more accurate) and copy it into that folder (you may need `sudo` / administrator rights).
3. Run `tesseract --list-langs` again to confirm `fas` appears.

## Troubleshooting

| Symptom | Meaning and fix |
|---|---|
| `tesseract binary not found on PATH` | Tesseract is not installed or its folder is not in `PATH`. Reinstall, fix `PATH`, open a new terminal. |
| `missing tesseract language data: fas` | The program is installed but Persian data is missing. Install the `fas` package or add `fas.traineddata` as above. |
| `pytesseract is not installed` | Run `pip install "ocr-farsi[ocr]"`. |
| OCR is skipped and the document goes to the next stage | Run `parsextract process -v` to see the reason for each stage. |
| `Bina is not ready ...` / Bina falls back to Tesseract | Run `parsextract bina check`, then `parsextract bina download --accept-license` if needed. |
| AI fallback does nothing | AI is off by default. Configure endpoints in `.env` and run with `--ai` (or set `ai.enabled = true`). |
| `AI slot ... is incomplete` | Check the named `AI_<n>_*` variables in `.env`, or run `parsextract ai setup`. |
