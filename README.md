# ParsExtract

Open-source, configurable text extraction for **Persian documents**, built as the first
ingestion layer of RAG pipelines. Drop files in `data/`, get one structured JSON per file in `output/`.

> Status: v0.1 (MVP in progress). Persian guide: [README.fa.md](README.fa.md).
> Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How it works

Each file runs through a chain: **native extraction → local OCR → AI provider (opt-in)**.
After every stage an independent validator accepts or rejects the output; a rejected or failed
stage falls through to the next one. One failing document never stops the run.
Mixed PDFs are handled per page: only pages without text are sent to OCR. A document that already passed
validation is never sent to an AI provider just because some of its pages stay empty (they may be blank).

Supported now: PDF (text and scanned), DOCX, XLSX, TXT, MD, CSV, PNG, JPG.

## Quick start

```bash
pip install -e ".[ocr]"        # OCR also needs the Tesseract binary + `fas` language data
parsextract init
cp your-files/* data/
parsextract process            # add --ai to enable AI fallback, -v for details
parsextract report
```

Persian spacing normalisation is controlled by `[normalize] spacing` in the config or
`--spacing off|rules|segment` on the command line. `rules` (default) fixes half-spaces and
punctuation spacing; `segment` additionally splits glued words with a built-in word list; `off`
keeps the previous behaviour. Every page preserves its pre-normalisation text in `text_raw`.

## Privacy

AI fallback is **off by default**. With `--ai` (or `ai.enabled = true`) pages that local
extraction cannot read are sent to the configured providers (`ai.providers`; default `groq` and
`nemotron` via OpenRouter, `openai` and `gemini` are also supported). Every send is logged
(without content). API keys and AI model names live only in `.env` / environment variables;
keys are redacted from logs.

## Output (schema 1.1)

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) §12. `confidence` is `null` unless the engine reports one;
`text_raw` keeps the page text before spacing normalisation; `internal_quality_score` is a
heuristic, **not** accuracy.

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

All AI providers are tested with mocks; no network or API key is needed.

## Known limitations

- Persian PDFs whose text layer is stored in visual order may extract reversed; validation does not detect this yet.
- Real Persian OCR quality is unmeasured until the benchmark dataset (`benchmarks/`) exists.
- No parallel processing, resume, or license file yet (open decisions in the architecture doc).

## Installing Tesseract (for local OCR)

Scanned PDFs and images are read with [Tesseract](https://github.com/tesseract-ocr/tesseract).
ParsExtract needs two things on your machine, in addition to `pip install -e ".[ocr]"`:

1. the **`tesseract` program**, reachable on your `PATH`
2. the **Persian language data** (`fas`). English (`eng`) is optional but useful for mixed documents.

Text-only files (DOCX, XLSX, TXT, MD, CSV, and PDFs that already contain text) work without Tesseract.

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
pip install -e ".[ocr]"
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

### Troubleshooting

| Message from ParsExtract | Meaning and fix |
|---|---|
| `tesseract binary not found on PATH` | Tesseract is not installed or its folder is not in `PATH`. Reinstall, fix `PATH`, open a new terminal. |
| `missing tesseract language data: fas` | The program is installed but Persian data is not. Install the `fas` package or add `fas.traineddata` as above. |
| `pytesseract is not installed` | Run `pip install -e ".[ocr]"`. |
| OCR is skipped and the document goes to the next stage | Run `parsextract process -v` to see the reason for each stage. |

---

## نصب Tesseract (برای OCR محلی)

PDFهای اسکن‌شده و تصویرها با [Tesseract](https://github.com/tesseract-ocr/tesseract) خوانده می‌شوند.
علاوه بر `pip install -e ".[ocr]"` دو چیز باید روی سیستم باشد:

۱. برنامهٔ **`tesseract`** که در `PATH` پیدا شود
۲. **داده زبان فارسی** (`fas`). انگلیسی (`eng`) اختیاری است و برای اسناد ترکیبی مفید است.

فایل‌های متنی (DOCX، XLSX، TXT، MD، CSV و PDFهایی که از قبل لایهٔ متنی دارند) بدون Tesseract هم کار می‌کنند.

### لینوکس

```bash
# Debian / Ubuntu
sudo apt update
sudo apt install tesseract-ocr tesseract-ocr-fas tesseract-ocr-eng

# Fedora
sudo dnf install tesseract tesseract-langpack-fas tesseract-langpack-eng

# Arch
sudo pacman -S tesseract tesseract-data-fas tesseract-data-eng
```

### macOS (با Homebrew)

```bash
brew install tesseract tesseract-lang
```

بستهٔ `tesseract-lang` داده همهٔ زبان‌ها از جمله فارسی (`fas`) را دارد.

### ویندوز

۱. نسخهٔ ویندوز را از [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki) نصب کنید
   (یا دستور `winget install UB-Mannheim.TesseractOCR` را بزنید).
۲. در نصب‌کننده بخش **Additional language data** را باز کنید و **Persian** (و در صورت نیاز **English**) را تیک بزنید.
۳. پوشهٔ نصب (پیش‌فرض `C:\Program Files\Tesseract-OCR`) را به `PATH` اضافه کنید:
   *Start ← «Edit the system environment variables» ← Environment Variables ← Path ← New*.
۴. یک ترمینال **جدید** باز کنید تا `PATH` تازه خوانده شود.

### بررسی نصب

```bash
tesseract --version
tesseract --list-langs
```

در فهرست باید `fas` باشد (و اگر نصب کرده‌اید `eng`). بعد:

```bash
pip install -e ".[ocr]"
parsextract init
# یک PDF اسکن‌شده یا تصویر را در data/ بگذارید
parsextract process -v
```

در خلاصه، برای فایل اسکن‌شده باید `OCR: 1` را ببینید.

### افزودن دستی زبان فارسی (اگر بستهٔ `fas` در توزیع شما نیست)

۱. `tesseract --list-langs` را اجرا کنید. خط اول پوشهٔ داده را نشان می‌دهد، مثلاً
   `/usr/share/tesseract-ocr/5/tessdata/` (در macOS با Homebrew: `$(brew --prefix)/share/tessdata`).
۲. فایل `fas.traineddata` را از مخزن
   [`tessdata_fast`](https://github.com/tesseract-ocr/tessdata_fast) (کوچک‌تر و سریع‌تر) یا
   [`tessdata_best`](https://github.com/tesseract-ocr/tessdata_best) (کندتر و معمولاً دقیق‌تر)
   دانلود و در همان پوشه کپی کنید (ممکن است `sudo` یا دسترسی مدیر لازم باشد).
۳. دوباره `tesseract --list-langs` را اجرا کنید و ببینید `fas` آمده است.

### رفع خطا

| پیام ParsExtract | معنی و راه‌حل |
|---|---|
| `tesseract binary not found on PATH` | Tesseract نصب نیست یا پوشه‌اش در `PATH` نیست. دوباره نصب کنید، `PATH` را درست کنید و ترمینال جدید باز کنید. |
| `missing tesseract language data: fas` | برنامه نصب است ولی داده فارسی نیست. بستهٔ `fas` را نصب کنید یا `fas.traineddata` را دستی اضافه کنید. |
| `pytesseract is not installed` | دستور `pip install -e ".[ocr]"` را اجرا کنید. |
| OCR رد می‌شود و سند به مرحلهٔ بعد می‌رود | با `parsextract process -v` دلیل هر مرحله را ببینید. |