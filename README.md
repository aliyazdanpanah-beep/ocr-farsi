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
