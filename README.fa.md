# ParsExtract (راهنمای فارسی)

ابزار متن‌باز برای استخراج متن از اسناد فارسی، به‌عنوان اولین لایهٔ ورود داده در پایپ‌لاین‌های RAG.
فایل‌ها را در `data/` بگذارید؛ برای هر فایل یک JSON ساختاریافته در `output/` ساخته می‌شود.

## روش کار

هر فایل از یک زنجیره عبور می‌کند: **استخراج مستقیم ← OCR محلی ← مدل AI (اختیاری)**.
بعد از هر مرحله، ماژول اعتبارسنجی مستقل خروجی را می‌پذیرد یا رد می‌کند و در صورت رد یا خطا به مرحلهٔ بعد می‌رود.
شکست یک فایل، پردازش بقیه را متوقف نمی‌کند. در PDFهای ترکیبی فقط صفحات بدون متن به OCR می‌روند.

فرمت‌های پشتیبانی‌شده: PDF (متنی و اسکن)، DOCX، XLSX، PPTX، TXT، MD، CSV و تصاویر (PNG، JPG، TIFF، WebP، BMP).

- **TIFF چندصفحه‌ای** یک سند است و هر فریم یک صفحه؛ عکس‌های موبایل طبق EXIF صاف می‌شوند؛ اسکن‌های ۱۶ بیتی مقیاس می‌شوند
  (نه بریده) و پس‌زمینه‌ی شفاف سفید می‌شود.
- **PPTX** هر اسلاید را یک صفحه می‌دهد: متن (حتی داخل گروه)، جدول‌ها (به‌صورت ردیف‌های `cell | cell` و ساختار در
  `meta.tables`) و یادداشت‌های سخنران در `meta.notes`. شماره‌ی اسلاید، تاریخ و پاورقی نادیده گرفته می‌شوند. اسلایدی که فقط
  تصویر دارد متن ندارد (OCR برای ارائه‌ها پشتیبانی نمی‌شود). فرمت قدیمی `.ppt` پشتیبانی نمی‌شود.

## شروع سریع

```bash
pip install -e ".[ocr]"      # OCR فارسی به باینری Tesseract و داده زبان fas نیاز دارد
parsextract init
parsextract process          # برای فعال‌سازی AI: --ai   |   جزئیات بیشتر: -v
parsextract report
```

در پایان، گزارشی مثل «Success rate» و تعداد فایل‌های موفق از کل فایل‌های قابل‌پردازش نمایش داده می‌شود
(فایل‌های پشتیبانی‌نشده جداگانه شمرده می‌شوند).

فاصله‌گذاری فارسی با `[normalize] spacing` در فایل تنظیمات یا `--spacing off|rules|segment` کنترل می‌شود.
`rules` پیش‌فرض است و نیم‌فاصله/فاصله‌گذاری را اصلاح می‌کند؛ `segment` علاوه بر آن واژه‌های چسبیده را با واژه‌نامهٔ
داخلی جدا می‌کند و `off` رفتار پیشین را حفظ می‌کند. متن پیش از نرمال‌سازی در `text_raw` هر صفحه نگه داشته می‌شود.

## حریم خصوصی

AI fallback به‌طور پیش‌فرض **خاموش** است. فقط با `--ai` یا `ai.enabled = true` محتوای صفحاتی که استخراج محلی نتوانسته بخواند
به سرویس‌های خارجی ارسال می‌شود و هر ارسال در لاگ ثبت می‌شود. مدل‌های AI فقط در `.env` و به‌صورت اسلات‌های شماره‌دار
(`AI_1_BASE_URL`، `AI_1_API_KEY`، `AI_1_MODEL`، سپس `AI_2_*` برای مدل بعدی) تعریف می‌شوند؛ هر سرویسی که API سازگار با
OpenAI دارد کار می‌کند و ترتیب شماره‌ها همان ترتیب fallback است. با `parsextract doctor` پیش از اجرای واقعی همه‌ی اسلات‌ها
آزمایش می‌شوند. جزئیات: [docs/ai-endpoints.md](docs/ai-endpoints.md). کلیدها از لاگ‌ها حذف می‌شوند.

برای تنظیم بدون ویرایش دستی `.env`:

```bash
parsextract ai setup
```

ویزارد کلید API (بدون نمایش هنگام تایپ)، Base URL، نام مدل، API style (`openai` یا `gemini`) و یک نام اختیاری را می‌پرسد،
خلاصه را با کلید پوشیده نشان می‌دهد و پس از تأیید شما همان متغیرهای `AI_<n>_*` را در `.env` می‌نویسد. endpoint جدید در
اسلات آزاد بعدی قرار می‌گیرد و اسلات‌های موجود و ترتیب fallback تغییر نمی‌کنند؛ توضیحات و متغیرهای دیگر `.env` حفظ می‌شوند.
در پایان می‌توان اتصال را با همان آزمون `doctor` (تصویر مصنوعی، بدون داده‌ی سند) آزمایش کرد. ویزارد ترمینال لازم دارد؛ در CI و
اسکریپت‌ها `.env` را مثل قبل دستی تنظیم کنید. کلید را هرگز در آرگومان خط فرمان ندهید.

## موتور OCR اختیاری بینا (فقط غیرتجاری)

```bash
pip install -e ".[bina]"
parsextract bina download --accept-license   # مجوز مدل CC BY-NC 4.0 است: فقط استفاده‌ی غیرتجاری
parsextract process --bina                   # ابتدا بینا؛ در صورت شکست، خودکار Tesseract
```

بینا به‌صورت پیش‌فرض خاموش است و همراه پروژه توزیع نمی‌شود. اگر نصب نباشد، خطا بدهد، timeout بخورد یا خروجی‌اش
توسط validator رد شود، پردازش با Tesseract ادامه پیدا می‌کند. جزئیات و شرایط مجوز: [docs/bina.md](docs/bina.md).

## تنظیمات

اولویت: آرگومان CLI ← `config/parsextract.toml` ← متغیرهای محیطی/.env ← پیش‌فرض.
نمونه در `config/parsextract.toml`.

## تست

```bash
pip install -e ".[dev]" && pytest
```

تست‌های AI با mock اجرا می‌شوند و به اینترنت یا API key نیاز ندارند.

## محدودیت‌های فعلی

- کیفیت OCR فارسی هنوز با دیتاست Benchmark اندازه‌گیری نشده است.
- PDFهایی که لایه متنی را به ترتیب بصری ذخیره کرده‌اند ممکن است معکوس استخراج شوند.
- پردازش موازی، Resume و فایل مجوز هنوز اضافه نشده‌اند.

## نصب Tesseract (برای OCR محلی)

PDFهای اسکن‌شده و تصویرها با [Tesseract](https://github.com/tesseract-ocr/tesseract) خوانده می‌شوند.
علاوه بر `pip install -e ".[ocr]"` دو چیز باید روی سیستم باشد:

۱. برنامهٔ **`tesseract`** که در `PATH` پیدا شود
۲. **داده زبان فارسی** (`fas`). انگلیسی (`eng`) اختیاری است و برای اسناد ترکیبی مفید است.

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