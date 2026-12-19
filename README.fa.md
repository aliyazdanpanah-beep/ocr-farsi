# ParsExtract (راهنمای فارسی)

ابزار متن‌باز برای استخراج متن از اسناد فارسی، به‌عنوان اولین لایهٔ ورود داده در پایپ‌لاین‌های RAG.
فایل‌ها را در `data/` بگذارید؛ برای هر فایل یک JSON ساختاریافته و یک فایل Markdown در `output/` ساخته می‌شود.

> وضعیت: v1.2.5. راهنمای انگلیسی: [README.md](README.md).
> طراحی: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). تغییرات: [CHANGELOG.md](CHANGELOG.md).

## وب‌سایت
[ocr-farsi-docs](https://ocr-farsi-docs.vercel.app/)

## تازه‌ها

- **v1.2.5:** در استخراج ردیف‌های XLSX، کاراکتر `|` انتهایی و محتوای معنادار سلول حفظ می‌شود؛ فقط سلول‌های واقعاً خالیِ انتهایی حذف می‌شوند.
- **v1.2.4:** اگر یک موتور OCR از اعتبارسنجی عبور کرده باشد نهایی محسوب می‌شود و موتور OCR دیگری بی‌دلیل روی صفحه‌های خالی باقی‌ماندهٔ همان سند اجرا نمی‌شود.

تاریخچهٔ کامل: [CHANGELOG.md](CHANGELOG.md).

## روش کار

هر فایل از یک زنجیره عبور می‌کند: **استخراج مستقیم ← OCR محلی ← مدل AI (اختیاری)**.
بعد از هر مرحله، ماژول اعتبارسنجی مستقل خروجی را می‌پذیرد یا رد می‌کند و در صورت رد یا خطا به مرحلهٔ بعد می‌رود.
شکست یک فایل، پردازش بقیه را متوقف نمی‌کند. در PDFهای ترکیبی فقط صفحات بدون متن به OCR می‌روند. سندی که قبلاً قبول شده باشد
فقط به‌خاطر خالی ماندن بعضی صفحه‌ها به AI فرستاده نمی‌شود (ممکن است واقعاً خالی باشند).

فرمت‌های پشتیبانی‌شده: PDF (متنی و اسکن)، DOCX، XLSX، PPTX، TXT، MD، CSV و تصاویر (PNG، JPG، TIFF، WebP، BMP).

- **TIFF چندصفحه‌ای** یک سند است و هر فریم یک صفحه؛ عکس‌های موبایل طبق EXIF صاف می‌شوند؛ اسکن‌های ۱۶ بیتی مقیاس می‌شوند
  (نه بریده) و پس‌زمینهٔ شفاف سفید می‌شود.
- **PPTX** هر اسلاید را یک صفحه می‌دهد: متن (حتی داخل گروه)، جدول‌ها (به‌صورت ردیف‌های `cell | cell` و ساختار در
  `meta.tables`) و یادداشت‌های سخنران در `meta.notes`. شمارهٔ اسلاید، تاریخ و پاورقی نادیده گرفته می‌شوند. اسلایدی که فقط
  تصویر دارد متن ندارد (OCR برای ارائه‌ها پشتیبانی نمی‌شود). فرمت قدیمی `.ppt` پشتیبانی نمی‌شود.

## نصب

نیازمند **Python 3.11+**. نام بستهٔ PyPI برابر `ocr-farsi` است (و نام دستور CLI همچنان `parsextract` می‌ماند).

نصب پایه (استخراج مستقیم PDF/DOCX/XLSX/PPTX/TXT/MD/CSV):

```bash
pip install ocr-farsi
```

اکسترای اختیاری:

```bash
pip install "ocr-farsi[ocr]"   # OCR محلی (pytesseract، Pillow، pypdfium2)
pip install "ocr-farsi[ai]"    # رندر صفحه برای providerهای AI (Pillow، pypdfium2)
pip install "ocr-farsi[bina]"  # موتور اختیاری Bina (ONNX Runtime + مرحلهٔ جداگانهٔ دانلود مدل)
```

نکته‌ها:
- `ocr` فقط پکیج‌های پایتونی را نصب می‌کند. باینری **Tesseract** و دادهٔ زبان فارسی (`fas`) باید جداگانه روی سیستم نصب شوند (بخش [نصب Tesseract](#نصب-tesseract-برای-ocr-محلی)).
- `ai` به‌تنهایی AI را فعال نمی‌کند؛ مسیر AI به‌صورت پیش‌فرض خاموش است و فقط وقتی اجرا می‌شود که آن را فعال کنید.
- `bina` فقط وابستگی‌های پایتونی را نصب می‌کند. فایل‌های مدل Bina جداگانه دانلود می‌شوند و مدل تحت مجوز **CC BY-NC 4.0 (فقط استفادهٔ غیرتجاری)** است (بخش [موتور اختیاری Bina](#موتور-ocr-اختیاری-بینا-فقط-غیرتجاری)).

## شروع سریع

```bash
pip install ocr-farsi
parsextract init

# بررسی نسخه/محیط (اختیاری)
parsextract --version

# فایل‌ها را در data/ بگذارید و پردازش کنید
cp your-files/* data/
parsextract process
parsextract report
```

گزینه‌های رایج:

```bash
parsextract process -v                       # نمایش جزئیات
parsextract process --spacing rules          # off | rules | segment (پیش‌فرض: rules)
parsextract process --bina                   # OCR اختیاری Bina (بعد از راه‌اندازی)
parsextract process --ai                     # فعال‌سازی fallback هوش مصنوعی (ارسال صفحه به endpointهای تنظیم‌شده)
```

فاصله‌گذاری فارسی با `[normalize] spacing` در فایل تنظیمات یا `--spacing off|rules|segment` کنترل می‌شود.
`rules` پیش‌فرض است و نیم‌فاصله/فاصله‌گذاری را اصلاح می‌کند؛ `segment` علاوه بر آن واژه‌های چسبیده را با واژه‌نامهٔ
داخلی جدا می‌کند و `off` رفتار پیشین را حفظ می‌کند. متن پیش از نرمال‌سازی در `text_raw` هر صفحه نگه داشته می‌شود.
جزئیات: [docs/persian-spacing.md](docs/persian-spacing.md).

## حریم خصوصی

AI fallback به‌طور پیش‌فرض **خاموش** است. با `--ai` (یا `ai.enabled = true`) صفحه‌هایی که استخراج محلی نتوانسته بخواند
به endpointهای AI تعریف‌شده در `.env` ارسال می‌شوند. هر ارسال در لاگ ثبت می‌شود (بدون محتوا). endpointها (URL، API key، model)
فقط در `.env` / متغیرهای محیطی هستند و کلیدها در لاگ پوشانده می‌شوند. AI را فقط برای اسنادی فعال کنید که اجازهٔ اشتراک‌گذاری
آن‌ها با provider انتخابی را دارید.

### endpointهای AI

کد هیچ شرکت یا مدل AI را نمی‌شناسد. هر اسلات شماره‌دار در `.env` یک مدل است و شمارهٔ اسلات ترتیب fallback را مشخص می‌کند
(اگر مدلی خطا بدهد یا خروجی‌اش رد شود، مدل بعدی امتحان می‌شود):

```
AI_1_BASE_URL=https://api.groq.com/openai/v1
AI_1_API_KEY=...
AI_1_MODEL=<a vision-capable model of that service>

AI_2_BASE_URL=https://openrouter.ai/api/v1
AI_2_API_KEY=...
AI_2_MODEL=...
```

هر سرویسی که API سازگار با OpenAI داشته باشد کار می‌کند (OpenAI، Groq، OpenRouter، Together، Ollama، vLLM و ...).
سرور محلی روی `localhost` به کلید نیاز ندارد. `AI_<n>_STYLE=gemini` API بومی Google را انتخاب می‌کند و `AI_<n>_NAME`
نام نمایشی در لاگ است. مدل باید تصویر بپذیرد. قبل از اجرای واقعی، با `parsextract doctor` همهٔ اسلات‌ها را با یک تصویر
سادهٔ مصنوعی بررسی کنید. جزئیات و قواعد ایمنی: [docs/ai-endpoints.md](docs/ai-endpoints.md).

#### راه‌اندازی تعاملی

```bash
parsextract ai setup
```

ویزارد API key (بدون نمایش هنگام تایپ)، Base URL، نام مدل، API style (`openai` یا `gemini`) و یک نام اختیاری را می‌پرسد،
خلاصه را با کلید پوشیده نشان می‌دهد و پس از تأیید همان متغیرهای `AI_<n>_*` را در `.env` می‌نویسد. اسلات‌های موجود تغییر
نمی‌کنند؛ endpoint جدید در اسلات آزاد بعدی قرار می‌گیرد و ترتیب fallback حفظ می‌شود. توضیحات و متغیرهای دیگر `.env` حفظ
می‌شوند و فایل به‌صورت اتمی با دسترسی فقط-مالک (در صورت پشتیبانی سیستم‌عامل) نوشته می‌شود. در پایان می‌تواند همان تست
`doctor` را فقط برای endpoint جدید اجرا کند (تصویر مصنوعی، بدون دادهٔ سند). ویزارد به ترمینال نیاز دارد؛ در CI/اسکریپت
همان تنظیم دستی `.env` پشتیبانی می‌شود. کلید را هرگز در آرگومان خط فرمان ندهید.

## موتور OCR اختیاری Bina (فقط غیرتجاری)

```bash
pip install "ocr-farsi[bina]"
parsextract bina download --accept-license   # مجوز مدل CC BY-NC 4.0 است: فقط استفادهٔ غیرتجاری
parsextract bina check
parsextract process --bina                   # ابتدا Bina؛ در صورت شکست، خودکار Tesseract
```

Bina به‌صورت پیش‌فرض خاموش است و همراه پروژه توزیع نمی‌شود. اگر نصب نباشد، خطا بدهد، timeout بخورد یا خروجی‌اش
توسط validator رد شود، پردازش با Tesseract ادامه پیدا می‌کند. جزئیات و شرایط مجوز: [docs/bina.md](docs/bina.md).

## خروجی (schema 1.1)

ببینید: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) §12. مقدار `confidence` فقط وقتی موتور آن را گزارش کند مقدار دارد؛
`text_raw` متن صفحه را پیش از نرمال‌سازی فاصله‌گذاری نگه می‌دارد؛ `internal_quality_score` یک معیار اکتشافی است، نه دقت واقعی.

### Markdown برای RAG

دستور `parsextract process` کنار هر `report.json` یک `report.md` هم می‌نویسد (همان نام و همان پوشه، با هر روشی که متن را
استخراج کرده باشد؛ بدون دستور یا فلگ اضافه). این فایل از همان داده‌ی JSON ساخته می‌شود و برای بارگذاری و chunk مستقیم است:
front matter به‌صورت YAML (منبع، فرمت، SHA-256، زبان، روش استخراج، تعداد صفحه)، یک عنوان `# نام فایل` و سپس بخش‌های
`## Page N` / `## Slide N` / `## Sheet: name` تا بشود chunkها را در عنوان‌ها برید و به صفحه ارجاع داد. صفحه‌گسترده‌ها به جدول Markdown
تبدیل می‌شوند. صفحه‌های بدون متن حذف می‌شوند و در `empty_pages` فهرست می‌شوند. سندی که شکست بخورد `.md` ندارد (فایل قدیمی‌اش پاک
می‌شود). جزئیات: [docs/markdown-output.md](docs/markdown-output.md).

## پوشش واژگانی (Lexicon)

واژه‌های فایل‌های Word، Excel، متن و Markdown که به‌صورت native خوانده می‌شوند، خودکار در `lexicon/lexicon.sqlite`
یاد گرفته می‌شوند (هر فایل یک‌بار، بر اساس SHA-256). برای اسناد دیگر (PDF اسکن‌شده، تصویر، خروجی AI) درصد پوشش
واژگان فارسیِ شناخته‌شده و نسبت حروف غیرفارسی گزارش می‌شود. این مقدار در ترمینال و JSON (`lexicon`) نمایش داده می‌شود
و **هرگز متن را تغییر نمی‌دهد و معیار پذیرش نیست**. خاموش‌کردن: `--no-lexicon`. جزئیات: [docs/lexicon-coverage.md](docs/lexicon-coverage.md).

## تست

```bash
pip install -e ".[dev]"
pytest
```

تست‌های AI با mock اجرا می‌شوند و به اینترنت یا API key نیاز ندارند.

## محدودیت‌های فعلی

- PDFهای فارسی که لایهٔ متنی را به ترتیب بصری ذخیره کرده‌اند: واژه‌های معکوس شناسایی و رد می‌شوند، اما ترتیب معکوس واژه‌ها ممکن است تشخیص داده نشود.
- کیفیت واقعی OCR فارسی تا آماده شدن دیتاست بنچمارک (`benchmarks/`) اندازه‌گیری نشده است.
- پردازش موازی و Resume هنوز پیاده‌سازی نشده‌اند.

## نصب Tesseract (برای OCR محلی)

PDFهای اسکن‌شده و تصویرها با [Tesseract](https://github.com/tesseract-ocr/tesseract) خوانده می‌شوند.
علاوه بر `pip install "ocr-farsi[ocr]"` دو چیز باید روی سیستم باشد:

۱. برنامهٔ **`tesseract`** که در `PATH` پیدا شود
۲. **دادهٔ زبان فارسی** (`fas`). انگلیسی (`eng`) اختیاری است و برای اسناد ترکیبی مفید است.

فایل‌های متنی (DOCX، XLSX، PPTX، TXT، MD، CSV و PDFهایی که از قبل لایهٔ متنی دارند) بدون Tesseract هم کار می‌کنند.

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

بستهٔ `tesseract-lang` دادهٔ همهٔ زبان‌ها از جمله فارسی (`fas`) را دارد.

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
pip install "ocr-farsi[ocr]"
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

## رفع خطا

| پیام ParsExtract | معنی و راه‌حل |
|---|---|
| `tesseract binary not found on PATH` | Tesseract نصب نیست یا پوشه‌اش در `PATH` نیست. دوباره نصب کنید، `PATH` را درست کنید و ترمینال جدید باز کنید. |
| `missing tesseract language data: fas` | برنامه نصب است ولی دادهٔ فارسی نیست. بستهٔ `fas` را نصب کنید یا `fas.traineddata` را دستی اضافه کنید. |
| `pytesseract is not installed` | دستور `pip install "ocr-farsi[ocr]"` را اجرا کنید. |
| OCR رد می‌شود و سند به مرحلهٔ بعد می‌رود | با `parsextract process -v` دلیل هر مرحله را ببینید. |
| `Bina is not ready ...` / بازگشت به Tesseract | `parsextract bina check` را بزنید؛ در صورت نیاز `parsextract bina download --accept-license`. |
| fallback هوش مصنوعی اجرا نمی‌شود | AI پیش‌فرض خاموش است. endpointها را در `.env` تنظیم کنید و با `--ai` اجرا کنید (یا `ai.enabled = true`). |
| `AI slot ... is incomplete` | متغیرهای `AI_<n>_*` نام‌برده‌شده در `.env` را کامل کنید، یا `parsextract ai setup` را اجرا کنید. |
