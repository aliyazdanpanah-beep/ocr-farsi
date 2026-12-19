# Markdown output

`parsextract process` writes two files for every document that was extracted successfully, in the same
folder and with the same naming rules:

```
output/report.json     the full result (schema 1.1)
output/report.md       the same text, laid out for RAG
```

If two inputs would share a name (`report.pdf` and `report.docx`) both keep their extension, for JSON and
Markdown alike: `report.pdf.md`, `report.docx.md`. There is no command or option for this; it happens on every
run, whatever method extracted the text (native, OCR, Bina, AI).

The Markdown is rendered from the very same dictionary as the JSON, so the two cannot disagree. It uses the
normalized page text (`text`), not `text_raw`.

## Layout

```markdown
---
source: "report.pdf"
path: "dir/report.pdf"
format: "pdf"
sha256: "…"
document_id: "…"
language: "fa"
extraction_method: "ocr"
extraction_provider: "tesseract"
pages: 12
empty_pages: [3, 7]
generator: "parsextract 1.2.6"
---

# report.pdf

## Page 1

text of the first page…

## Page 2

…
```

* **Front matter**: every value is written as JSON, which is valid YAML, so it can be parsed by any YAML reader and
  attached to every chunk as metadata. `language` and `empty_pages` appear only when they have a value.
* **Title**: the file name, as one `#` heading.
* **Sections**: `## Page N` for PDF and images (PNG, JPG, TIFF, WebP, BMP), `## Slide N` for PPTX and
  `## Sheet: <name>` for XLSX. DOCX, TXT, MD and CSV are one flow of text and have no section headings.
  Cut your chunks at `##` headings to keep page citations.
* **Spreadsheets**: each sheet is a Markdown table; the first row is the header. `|` inside a cell is written `\|`
  and a line break `<br>`, so a cell can never break the table.
* **Empty pages**: pages (or sheets) without text are left out and listed in `empty_pages`, so numbering stays
  honest and no empty section gets ingested.

## Escaping

Text is kept as it is, except for lines that Markdown would read as structure: `#` headings, horizontal rules
(`---`, `***`, `___`), setext underlines (`===`, a lone `-`), code fences and a leading `<`. Those get a backslash
(`\# not a heading`) so a stray line from a scan cannot split a chunk or turn the previous line into a heading.
A source `.md` file is already Markdown, so its text is written unchanged.

## Failures

* A document that failed gets **no** Markdown, and a `.md` left by an earlier successful run is removed, because a
  stale file would be ingested as if it were current. The JSON (with `status: "failed"`) is always written.
* If the Markdown file cannot be written (disk full, permissions), that document is reported as failed with the
  error code `markdown_write_failed`; the JSON stays and the other documents continue.

## Limits

* Tables inside DOCX and PPTX are not converted to Markdown tables: their rows appear in the text as
  `cell | cell` lines, as in the JSON. Only XLSX sheets become tables.
* Line breaks of the page text are kept as they are (scanned pages have one line per printed line), so a
  paragraph can span several lines.
