# Contributing to ParsExtract

Thanks for helping! ParsExtract extracts text from Persian documents (PDF, DOCX, XLSX, PPTX, TXT, MD,
CSV, images) for RAG pipelines. Small, focused contributions are very welcome, and you do not
need to know the whole codebase to help.

## Quick start

Requires Python 3.11+.

```bash
git clone https://github.com/<you>/ocr-farsi.git && cd ocr-farsi
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The test suite needs no API keys and no network. Tesseract and its `fas` language data are only
needed if you want to try real OCR yourself (`pip install -e ".[ocr]"`).

## Where things live

| Area | Folder / file |
|---|---|
| CLI commands | `src/parsextract/cli/` (`commands.py`, `ai_setup.py`) |
| Application wiring / run flow | `src/parsextract/app.py`, `src/parsextract/pipeline/` |
| Config / env / security | `src/parsextract/core/` |
| Native extractors (PDF, DOCX, XLSX, PPTX, text, image) | `src/parsextract/extractors/` |
| OCR providers (Tesseract, Bina) | `src/parsextract/ocr/` |
| AI provider styles / doctor | `src/parsextract/ai/` |
| Persian normalisation, built-in word list | `src/parsextract/normalize/`, `src/parsextract/core/persian_normalizer.py` |
| Validation (`text_sanity`, quality score) | `src/parsextract/validation/` |
| Learned dictionary and coverage percentage | `src/parsextract/lexicon/` |
| JSON output / schema | `src/parsextract/output/` |
| Terminal/reporting/log summary | `src/parsextract/reporting/` |
| File discovery / type detection | `src/parsextract/scanner/` |
| Tests | `tests/` |
| Docs | `docs/`, `README.md`, `README.fa.md` |

Design overview: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How to contribute

1. Look at issues labelled `good first issue` or `help wanted`, and comment that you are taking one.
   For larger changes, open an issue or a Discussion first.
2. Fork, then branch from `main`: `fix/...`, `feat/...`, `docs/...`, `words/...`.
3. Keep the PR small and about one thing.
4. Add or update tests for any behaviour change. Run `pytest` and make sure everything passes.
5. Open the PR and fill in the template: what changed, why, how you tested it, known limitations.

Match the style of the surrounding code (type hints, `from __future__ import annotations`).

## Rules that matter for this project

- **Privacy.** This tool processes private documents. Never put real documents, extracted text,
  API keys, `.env`, `data/`, `output/`, `logs/`, `models/` or `lexicon/*.sqlite` in an issue or a PR. Use
  small synthetic samples, and redact logs before pasting them.
- **Persian details.** Use Persian **ی** and **ک** (not Arabic ي ك), keep ZWNJ (نیم‌فاصله, U+200C)
  where it belongs, and check RTL text in both reading and logical order.
- **Honest numbers.** Quality or coverage figures are *lexical validity*, not accuracy. Say what you
  measured and on what data.
- **No silent auto-correction.** The pipeline reports problems; it does not rewrite extracted words
  to match a dictionary.

## Adding words to the built-in word list

`src/parsextract/normalize/wordlist_fa.py` feeds word splitting, reversed-text detection and the
dictionary seed. Rules and reasons are in the file's docstring, and
`pytest tests/unit/test_wordlist_fa.py` checks them and explains any failure.
Write the words yourself or use a source whose licence allows it; **never copy a copyrighted
dictionary or frequency list**. Add stems, not inflected forms.

## Reporting bugs

Include `parsextract --version`, your Python and OS, the command you ran, and the (redacted)
log or the JSON `errors` block. Security problems: see [SECURITY.md](SECURITY.md), not a public issue.

## Licence

By contributing you agree that your work is released under the project's [MIT licence](LICENSE).

---

## مشارکت (فارسی)

برای شروع: ریپو را فورک کنید، `pip install -e ".[dev]"` و بعد `pytest` را اجرا کنید. کلید API و اینترنت
لازم نیست. یک issue با برچسب `good first issue` بردارید، زیرش کامنت بگذارید، یک برنچ بسازید و
PR کوچک و آزمون‌دار بفرستید. هرگز سند واقعی، متن استخراج‌شده، کلید یا فایل `.env` را در issue یا PR
نگذارید. برای افزودن واژه، فقط واژه‌های خودتان یا منبعی با مجوز سازگار را بنویسید و تست
`tests/unit/test_wordlist_fa.py` را اجرا کنید. سؤال دارید؟ در Discussions بپرسید.
