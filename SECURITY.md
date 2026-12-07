# Security Policy

## Supported versions

ParsExtract is pre-1.0. Only the latest release on `main` receives security fixes.

| Version | Supported |
|---|---|
| latest `0.x` | ✅ |
| older | ❌ |

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Use GitHub's private reporting: open the repository's **Security** tab → **Report a vulnerability**.
Include what you found, the steps or a small *synthetic* file that reproduces it, the version
(`parsextract --version`), your Python version and OS, and the impact you expect.
Do not send real documents, real API keys or other people's data.

What to expect (a volunteer-run project, so these are targets, not guarantees):

- acknowledgement within **<5> days**
- a first assessment within **<14> days**
- a fix or a mitigation plan for confirmed issues as soon as practical, and public credit
  in the release notes if you want it

If you cannot use GitHub's private reporting, open an issue that says only "I have a security
report, please contact me" (no details) and we will arrange a private channel.

## What is in scope

- API keys or other secrets appearing in logs, JSON output, error messages or the last-run report
- Reading or writing files outside the data/output folders (path traversal, symlink escape)
- Crafted input files (PDF, DOCX, XLSX, images, ZIP containers) that crash the tool, hang it, or
  exhaust memory or disk
- Unsafe handling of provider responses or of configuration and `.env` files
- Anything that makes the tool send document content somewhere the user did not enable

## What is out of scope

- Vulnerabilities in third-party libraries (`pypdf`, `python-docx`, `openpyxl`, Pillow, Tesseract…):
  report them upstream. We track them with Dependabot and update when a fixed version exists.
- Content that the user chose to send to an AI provider with `--ai` / `ai.enabled = true`
  (see below), and the providers' own security or privacy practices
- Committing your own `.env`, `data/`, `output/` or dictionary file to a public repository
- Quality problems in extracted text (wrong OCR, missing words) — these are normal bugs

## Notes for users

- **AI fallback is off by default.** When enabled, page images of documents that local extraction
  could not read are sent to the providers you configured. Do not enable it for documents you are
  not allowed to share with those providers. Every send is logged without its content.
- **Keep secrets out of git.** API keys and model names live only in `.env` or environment variables.
  `.env`, `data/`, `output/`, `logs/` and `lexicon/` are git-ignored; keep it that way.
- **The learned dictionary is private data.** `lexicon/lexicon.sqlite` is built from the words of
  your own documents. Treat it like your documents: do not publish or share it.
- **Treat extracted text as untrusted.** A document can contain text written to manipulate an AI
  model or whatever reads your RAG index. ParsExtract does not sanitise meaning.

## Known limitations

- Secret redaction recognises exact configured keys and common key shapes; an unusual key format
  that is not configured through `.env` may not be masked.
- File size is capped (`max_file_size_mb`), but the size of a DOCX/XLSX *after* decompression is
  not checked yet, so a deliberately crafted archive can use a lot of memory.

---

## سیاست امنیتی (فارسی)

آسیب‌پذیری را **علنی** گزارش نکنید. از تب **Security ← Report a vulnerability** در همین ریپو
گزارش خصوصی بفرستید و یک نمونهٔ **ساختگی** برای بازتولید پیوست کنید. سند واقعی، کلید API یا داده‌های
دیگران نفرستید.
حالت AI به‌طور پیش‌فرض خاموش است و با روشن کردنش تصویر صفحه‌های خوانده‌نشده برای ارائه‌دهندهٔ
انتخابی شما ارسال می‌شود. فایل `lexicon/lexicon.sqlite` از واژه‌های اسناد خودتان ساخته می‌شود و
خصوصی است.
