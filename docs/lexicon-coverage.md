# Lexicon coverage (v1.1.0)

ParsExtract can build a local Persian lexicon from trusted native documents and report lexical coverage for other extracted documents.

This feature is implemented in `src/parsextract/lexicon/` and is enabled by default.

## What it does

1. Learns Persian words from natively extracted documents in configured formats (default: `docx`, `xlsx`, `txt`, `md`).
2. Stores the lexicon in a local SQLite database (`lexicon/lexicon.sqlite` by default).
3. For evaluated documents (e.g. scanned PDF/image/AI output), reports:
   - lexical coverage (`known_tokens / total_tokens`, 0..1 or `null`)
   - unknown token sample
   - foreign-letter ratio
   - reliability note/flag based on dictionary size and token count

It does **not** auto-correct text and does **not** affect validation/acceptance decisions.

## How learning works (implemented)

- Learning is triggered only for native extraction results (`result.is_native`) and only for formats listed in `lexicon.learn_from`.
- Each file is learned once by content hash (SHA-256) (`already_learned` on repeats).
- A token becomes "known" when its count reaches `min_count` (default `2`).
- Matching is case-insensitive for the stored token and includes a conservative suffix/prefix matching path (`lexicon/matching.py`).
- The built-in Persian word list (`normalize/wordlist_fa.py`) is also counted as known.

## Configuration

In `config/parsextract.toml`:

```toml
[lexicon]
enabled = true
path = "lexicon/lexicon.sqlite"
learn_from = ["docx", "xlsx", "txt", "md"]   # allowed: pdf, docx, xlsx, pptx, txt, md, csv
min_count = 2
min_words = 2000
```

CLI:
- `--no-lexicon` disables lexicon learning/reporting for a run.

Validation/constraints (from `core/config.py`):
- `min_count >= 1`
- `min_words >= 0`
- `learn_from` values must be in `pdf, docx, xlsx, pptx, txt, md, csv`
- `path` must not be empty

Notes:
- Images are not a learn source.
- Default learn sources are conservative (`docx,xlsx,txt,md`) to avoid learning OCR/AI noise. You may include `pdf`/`csv`/`pptx` explicitly if you trust those native texts.

## Output (JSON)

When lexicon is active, document JSON may include a `lexicon` block:

- `action`: `learned`, `already_learned`, or `evaluated`
- for `evaluated`: `coverage`, `known_tokens`, `tokens`, `dictionary_size`, `reliable`, `note`, `unknown_sample`, `pages` (if multi-page), `foreign_letter_ratio`
- for `learned`: `dictionary_size`, `tokens`, `new_words`

See `src/parsextract/output/schemas.py` (`lexicon_to_dict`) for the exact shape.

## Privacy

`lexicon/lexicon.sqlite` is built from your documents and may contain sensitive vocabulary/statistics. It is local project data; keep it out of git (the default `.gitignore` includes `lexicon/*`).

## Limitations

- Coverage is **lexical validity**, not extraction accuracy.
- Small dictionaries produce unreliable percentages (`reliable` can be false; see `min_words` / low-token notes).
- Domain mismatch reduces coverage (e.g. legal lexicon vs medical documents).
- Matching is heuristic and intentionally conservative; it can miss valid words and can accept some near matches.
- OCR/AI garbage may lower coverage, but lexicon never rewrites content.

## Troubleshooting

- If lexicon DB cannot be opened/written, processing continues and lexicon is disabled for that run with a warning.
- Use `--no-lexicon` to isolate issues or skip lexicon work.
