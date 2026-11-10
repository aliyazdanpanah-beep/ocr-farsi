# معماری سیستم ParsExtract

نسخه سند: 0.1
مبنا: «سند مرجع توسعه ParsExtract» + «نیازمندی‌های اولیه Persian OCR»
هدف این سند: نقشه فنی برای شروع کدنویسی (لایه‌ها، رابط‌ها، جریان داده، تست، ترتیب پیاده‌سازی)

---

## ۱. خلاصه یک‌پاراگرافی

ParsExtract یک ابزار CLI متن‌باز پایتونی است که فایل‌های پوشه `data/` را اسکن می‌کند، برای هر فایل
یک **زنجیره استخراج (Strategy Chain)** اجرا می‌کند (Native ← OCR محلی ← AI Provider)، بعد از هر مرحله
خروجی را **اعتبارسنجی** می‌کند، و در صورت قبولی برای هر سند یک فایل JSON در `output/` می‌نویسد.
شکست یک سند هیچ‌وقت کل اجرا را متوقف نمی‌کند. در پایان گزارش درصد موفقیت و تعداد فایل‌ها نمایش داده می‌شود.

---

## ۲. اصول معماری (قواعدی که کد باید رعایت کند)

1. **جداسازی مسئولیت‌ها:** منطق تجاری فقط در `core/pipeline/validation`؛ CLI فقط هسته را صدا می‌زند.
2. **وابستگی به رابط، نه پیاده‌سازی:** Pipeline فقط `Extractor`، `OCRProvider`، `AIProvider` را می‌شناسد؛
   نام Providerها (OpenAI/Gemini/...) هرگز داخل منطق Pipeline هاردکد نمی‌شود.
3. **موفقیت فنی ≠ موفقیت محتوایی:** هر Extractor فقط «نتیجه خام» می‌دهد؛ تصمیم قبول/رد با Validator است.
4. **ایزوله بودن سندها:** خطای یک سند → ثبت در همان سند → ادامه با سند بعدی.
5. **شفافیت:** هر تلاش (attempt) با علت رد/قبول ثبت می‌شود و هم در ترمینال و هم در لاگ پایدار دیده می‌شود.
6. **حریم خصوصی:** AI fallback فقط با فعال‌سازی صریح؛ هر ارسال به سرویس خارجی لاگ می‌شود؛ API Key هرگز لاگ نمی‌شود.
7. **آماده برای موازی‌سازی:** MVP ترتیبی است، ولی هیچ state سراسری مشترک بین سندها وجود ندارد.
8. **اتمیک بودن خروجی:** نوشتن JSON به‌صورت `temp file → rename`.
9. **ورودی فقط خواندنی:** ابزار هیچ‌وقت فایل ورودی را تغییر یا حذف نمی‌کند.

---

## ۳. نمای کلی لایه‌ها

```
┌──────────────────────────────────────────────────────────────────┐
│                           CLI Layer                              │
│        parsextract init | process | report  (Typer/argparse)     │
└───────────────────────────────┬──────────────────────────────────┘
                                │ فقط فراخوانی هسته
┌───────────────────────────────▼──────────────────────────────────┐
│                        Application Core                          │
│  ┌──────────┐   ┌──────────────┐   ┌──────────────────────────┐  │
│  │ Config   │   │ Scanner      │   │ Orchestrator (Pipeline)  │  │
│  │ Loader   │   │ (discovery + │──▶│  - انتخاب Strategy Chain │  │
│  │          │   │  detection)  │   │  - اجرای مرحله‌به‌مرحله   │  │
│  └──────────┘   └──────────────┘   │  - Fallback + State      │  │
│                                    └───────┬──────────────────┘  │
│                                            │                     │
│        ┌───────────────────┬───────────────┼──────────────┐      │
│        ▼                   ▼               ▼              ▼      │
│  ┌───────────┐      ┌────────────┐   ┌───────────┐  ┌─────────┐  │
│  │ Extractors│      │ OCR Engines│   │ AI        │  │Validator│  │
│  │ (Native)  │      │ (محلی)     │   │ Providers │  │(Quality │  │
│  │ pdf/docx/ │      │            │   │ OpenAI/   │  │ Gate)   │  │
│  │ xlsx/text │      │            │   │ Gemini    │  │         │  │
│  └───────────┘      └────────────┘   └───────────┘  └─────────┘  │
│                                            │                     │
│                                            ▼                     │
│                               ┌──────────────────────┐           │
│                               │ Output Writer (JSON) │           │
│                               └──────────────────────┘           │
│                                                                  │
│   Reporter (Terminal live + JSONL log + Summary)  ◀── همه اجزا    │
└──────────────────────────────────────────────────────────────────┘
```

جهت وابستگی (فقط به سمت پایین/داخل):

```
cli → pipeline → (extractors, ocr, ai, validation, output, reporting) → core (models, interfaces, config, exceptions)
```

`core` به هیچ ماژول دیگری وابسته نیست.

---

## ۴. ساختار پوشه‌ها

```
parsextract/
├── data/                      # ورودی کاربر
├── output/                    # خروجی JSON
├── logs/                      # لاگ پایدار (JSONL)
├── config/
│   └── parsextract.toml       # تنظیمات پروژه
├── .env.example               # فقط نام متغیرها
├── .gitignore                 # شامل .env, output/, logs/
├── pyproject.toml
├── README.md  (+ README.fa.md)
├── CONTRIBUTING.md / CODE_OF_CONDUCT.md / LICENSE
│
├── src/parsextract/
│   ├── cli/
│   │   ├── commands.py        # init / process / report
│   │   └── output.py          # قالب‌دهی نمایش ترمینال
│   ├── core/
│   │   ├── models.py          # Document, Attempt, ExtractionResult, ...
│   │   ├── interfaces.py      # Extractor, OCRProvider, AIProvider, Validator
│   │   ├── config.py          # بارگذاری و ادغام تنظیمات
│   │   ├── exceptions.py
│   │   └── security.py        # path traversal, محدودیت حجم
│   ├── scanner/
│   │   ├── discovery.py       # پیمایش data/
│   │   └── file_detection.py  # magic bytes + پسوند + ساختار
│   ├── extractors/
│   │   ├── base.py
│   │   ├── pdf.py             # native PDF
│   │   ├── docx.py
│   │   ├── xlsx.py
│   │   ├── text.py            # txt / md (+ encoding detection)
│   │   └── image.py           # تصویر → ارجاع به OCR
│   ├── ocr/
│   │   ├── base.py
│   │   └── providers/         # tesseract, easyocr, paddleocr, ...
│   ├── ai/
│   │   ├── base.py
│   │   └── providers/         # openai_provider.py, gemini_provider.py
│   ├── pipeline/
│   │   ├── orchestrator.py    # حلقه اصلی پردازش
│   │   ├── strategy.py        # ساخت زنجیره برای هر فرمت
│   │   ├── fallback.py        # قواعد انتقال به مرحله بعد
│   │   └── state.py           # State Machine سند
│   ├── validation/
│   │   ├── checks.py          # چک‌های ریز (خالی، کاراکتر نامعتبر، ...)
│   │   └── quality.py         # ترکیب چک‌ها → تصمیم + امتیاز داخلی
│   ├── output/
│   │   ├── schemas.py         # Pydantic / dataclass اسکیما
│   │   └── json_writer.py     # نوشتن اتمیک
│   └── reporting/
│       ├── logger.py          # ترمینال + JSONL
│       └── summary.py         # درصد موفقیت و آمار نهایی
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── fixtures/
│   └── conftest.py
└── benchmarks/
    ├── datasets/
    ├── ground_truth/
    └── evaluate.py            # CER / WER
```

---

## ۵. جریان پردازش (Flow)

### ۵.۱ سطح مجموعه

```
parsextract process
      │
      ▼
 بارگذاری Config (CLI > فایل > env > پیش‌فرض)
      │
      ▼
 Scanner.discover(data/)  ──▶ لیست فایل‌ها
      │
      ▼
 FileDetector.identify(file) ──▶ FileInfo(format, supported?, encrypted?, size)
      │
      ├── پشتیبانی‌نشده/خراب/رمزدار ──▶ سند با status=UNSUPPORTED/FAILED + دلیل
      │
      ▼  (برای هر سند پشتیبانی‌شده، به‌صورت مستقل)
 Orchestrator.process_document(doc)
      │
      ▼
 JSONWriter.write(result)     ◀── برای موفق و ناموفق، هر دو
      │
      ▼
 Reporter.final_summary()  ──▶  «100% فایل‌ها استخراج شدند (۱۰ از ۱۰)»
```

### ۵.۲ سطح یک سند (Strategy Chain + Fallback)

```
            ┌──────────────────────┐
            │ Strategy Chain سند   │   مثال PDF: [native_pdf, ocr, ai]
            └──────────┬───────────┘
                       ▼
            ┌──────────────────────┐
            │ مرحله i را اجرا کن   │◀─────────────────────────┐
            └──────────┬───────────┘                          │
                       ▼                                      │
              خطای فنی / Timeout؟ ──بله──▶ ثبت Attempt(failed)│
                       │نه                  │                 │
                       ▼                    │                 │
              Validator.check(result)       │                 │
                       │                    │                 │
              ┌────────┴────────┐           │                 │
            PASS             REJECT         │                 │
              │                 └───────────┴─▶ مرحله بعدی هست؟
              ▼                                   │بله ───────┘
   ثبت Attempt(success)                           │خیر
   status = COMPLETED                             ▼
   خروجی → Writer                       status = FAILED
                                        خطای ساختاریافته → Writer
```

قاعده: **تا اولین مرحله‌ای که Validator قبول کند ادامه بده؛ اگر همه رد شدند → FAILED با لیست کامل دلایل.**

---

## ۶. Strategy Chain به تفکیک فرمت

| فرمت | مرحله ۱ | مرحله ۲ | مرحله ۳ | نکته |
|------|---------|---------|---------|------|
| PDF متنی | native_pdf | ocr | ai | اگر متن معنادار بود OCR لازم نیست |
| PDF اسکن‌شده | native_pdf (تشخیص نبود متن) | ocr | ai | تشخیص صفحه‌به‌صفحه ممکن است |
| PDF ترکیبی | native هر صفحه | OCR فقط صفحات ناموفق | ai | ادغام نتایج در سطح صفحه |
| تصویر (PNG/JPG) | ocr | ai | — | Native ندارد |
| DOCX | docx (پاراگراف + جدول) | — | — | OCR مسیر مناسب نیست؛ در صورت خرابی → FAILED |
| XLSX | xlsx (شیت/ردیف/ستون) | — | — | ساختار شیت‌ها حفظ شود |
| TXT / MD | text (با تشخیص encoding) | — | — | بدون OCR |

ترتیب و فعال بودن مراحل از Config قابل تغییر است.

---

## ۷. رابط‌ها (Interfaces) — قراردادهای اصلی

```python
# core/interfaces.py (طرح اولیه)

class Extractor(Protocol):
    name: str
    supported_formats: set[str]
    def can_handle(self, info: FileInfo) -> bool: ...
    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult: ...

class OCRProvider(Protocol):
    name: str
    def is_available(self) -> bool: ...            # آیا نصب/تنظیم شده؟
    def recognize(self, images: Iterable[PageImage], lang: str) -> ExtractionResult: ...

class AIProvider(Protocol):
    name: str
    def is_configured(self) -> bool: ...           # آیا API Key هست؟
    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult: ...

class Validator(Protocol):
    def validate(self, result: ExtractionResult, info: FileInfo) -> ValidationReport: ...
```

نکته: OCR محلی و AI هر دو در Pipeline به‌صورت «Extractor» مرحله‌ای (adapter) پیچیده می‌شوند
تا Orchestrator فقط با یک رابط یکنواخت کار کند.

---

## ۸. مدل داده (Core Models)

```
FileInfo            : path, relative_path, format, size, sha256, supported, reason
ExtractionContext   : config, languages, timeout, page_limit, logger
PageContent         : page_number, text, confidence|None, meta
ExtractionResult    : pages[], method, provider, technical_ok, error|None, duration_ms
ValidationReport    : passed, score(داخلی), checks[], reasons[]
Attempt             : method, provider, status(success|rejected|error), reason, duration_ms
DocumentResult      : document_id, source, status, attempts[], pages[], metrics, errors[]
RunSummary          : total, supported, unsupported, success, failed, by_method{}, success_rate, duration
```

---

## ۹. State Machine هر سند

```
DISCOVERED ──▶ PROCESSING ──▶ NATIVE_ATTEMPT ──▶ VALIDATING ──▶ COMPLETED
                    │               │ reject           │
                    │               ▼                  │ reject
                    │          OCR_FALLBACK ───────────┤
                    │               │ reject           │
                    │               ▼                  │
                    │          AI_FALLBACK ────────────┘
                    │               │ reject
                    ▼               ▼
               UNSUPPORTED        FAILED
```

برای هر گذار، علت (`reason`) در تاریخچه Attempts ذخیره می‌شود.

---

## ۱۰. اعتبارسنجی (Validation / Quality Gate)

ماژول مستقل از Extractorها. چک‌های اولیه MVP:

- خروجی خالی یا تقریباً خالی نباشد (حداقل طول معنادار)
- نسبت صفحات پردازش‌شده به صفحات مورد انتظار
- شناسایی صفحات خالی/مشکوک
- نسبت کاراکترهای نامعتبر (مثل `�`) کمتر از آستانه
- نسبت حروف فارسی به کل (برای سندی که انتظار فارسی می‌رود)
- حفظ ارقام و نشانه‌ها در حد ممکن
- اعتبار ساختار خروجی

خروجی: `ValidationReport(passed, score, reasons)`.
**امتیاز داخلی** را «دقت واقعی» معرفی نکن؛ دقت علمی فقط در `benchmarks/` با CER/WER و Ground Truth محاسبه می‌شود.
آستانه‌ها در Config قابل تنظیم‌اند و مقدار پیش‌فرض باید با دیتاست نماینده تعیین شود.

**«درصد استخراج» که به کاربر نمایش داده می‌شود:**

```
success_rate = اسناد موفق / اسناد قابل پردازش
نمونه: «100% — ۱۲ از ۱۲ فایل استخراج شد (۲ فایل پشتیبانی‌نشده جداگانه گزارش شد)»
```

---

## ۱۱. Providerهای AI و حریم خصوصی

- Providerهای اولیه: OpenAI، Gemini (از طریق API Key در `.env`؛ بدون اتصال محلی مثل Ollama)
- ثبت Provider با **Registry** (نام ← کلاس)، نه `if provider == "gemini"` در Pipeline
- Retry با backoff + Timeout + رعایت نرخ درخواست
- پیش‌فرض: AI fallback **خاموش** (یا نیازمند فعال‌سازی صریح)؛ `--no-ai` همیشه غیرفعال‌کننده
- هر ارسال به سرویس خارجی در لاگ ثبت شود (بدون محتوای سند و بدون کلید)
- خطاهای Provider قبل از لاگ، پاک‌سازی (sanitize) شوند
- به‌دلیل وابستگی به پلن رایگان نشدن: Provider باید جایگزین‌پذیر باشد؛ ترتیب AI در Config تعیین می‌شود

---

## ۱۲. قرارداد خروجی (JSON)

برای هر سند یک فایل در `output/` (نام‌گذاری: حفظ ساختار پوشه‌های ورودی یا افزودن `document_id` برای جلوگیری از برخورد نام‌ها).

```json
{
  "schema_version": "1.1",
  "document_id": "stable-document-id",
  "source": { "filename": "...", "relative_path": "...", "format": "pdf", "sha256": "..." },
  "status": "success",
  "language": "fa",
  "extraction": {
    "method": "ocr",
    "provider": "نام واقعی موتور",
    "attempts": [
      { "method": "native_pdf", "status": "rejected", "reason": "no_meaningful_text" },
      { "method": "ocr", "status": "success" }
    ]
  },
  "content": { "pages": [ { "page_number": 1, "text": "...", "text_raw": "...", "confidence": null } ] },
  "metrics": { "total_pages": 1, "processed_pages": 1, "failed_pages": 0, "duration_ms": 1200 },
  "errors": []
}
```

- `confidence` فقط وقتی موتور واقعاً بدهد، وگرنه `null`
- `text_raw` متن پیش از نرمال‌سازی فاصله‌گذاری است؛ `text` نسخهٔ نرمال‌شده.
- XLSX: شیت‌ها و ردیف/ستون؛ DOCX: پاراگراف‌ها و جدول‌ها
- خروجی ناموفق هم JSON ساختاریافته با `status: "failed"` و `errors[]` دارد
- نوشتن اتمیک (فایل موقت → rename)

---

## ۱۳. گزارش‌دهی

**۱) ترمینال زنده:** شماره سند در مجموعه، نوع فایل، روش در حال امتحان، علت رد، انتقال به fallback،
نتیجه اعتبارسنجی، مدت، موفقیت/شکست.

**۲) لاگ پایدار:** `logs/*.jsonl` با سطوح DEBUG/INFO/WARNING/ERROR؛ هر Attempt یک رکورد.

**۳) خلاصه پایانی:**

```
---------------- PROCESSING SUMMARY ----------------
Total: N | Successful: X | Failed: Y | Unsupported: Z
Native: a | OCR: b | AI: c
Success rate: XX%  (X of N processable files)
Output: output/
-----------------------------------------------------
```

اعداد باید از داده واقعی ساخته شوند؛ `parsextract report` همین خلاصه را از آخرین اجرا نشان می‌دهد.

---

## ۱۴. پیکربندی

اولویت (بالا ← پایین): آرگومان CLI ← `config/parsextract.toml` ← متغیرهای محیطی/.env ← پیش‌فرض‌ها

موارد قابل تنظیم: مسیرهای data/output، ترتیب Extractor/Provider، فعال/غیرفعال AI،
آستانه کیفیت، Timeout/Retry، تعداد Worker، سقف حجم و صفحات، زبان‌ها، سطح لاگ، سیاست فایل‌های موقت،
و حالت فاصله‌گذاری فارسی:

```toml
[normalize]
spacing = "rules"   # off | rules | segment
```

`off` رفتار پیشین، `rules` نرمال‌سازی قاعده‌محور (پیش‌فرض) و `segment` علاوه بر آن
جداسازی واژه‌های چسبیده با واژه‌نامهٔ داخلی است. بازنویسی CLI: `--spacing off|rules|segment`.

نمونه `.env.example`:

```
OPENAI_API_KEY=
GEMINI_API_KEY=
```

---

## ۱۵. امنیت و پایداری

- جلوگیری از Path Traversal برای مسیرهای ورودی/خروجی (`core/security.py`)
- سقف حجم فایل، تعداد صفحات و زمان پردازش
- فایل خراب/رمزدار/ناشناخته → وضعیت و دلیل روشن، نه نادیده‌گرفتن بی‌صدا
- `.env` در `.gitignore`؛ کلید هرگز در لاگ یا خروجی
- پاک‌سازی فایل‌های موقت طبق Config

---

## ۱۶. استراتژی تست (pytest)

```
tests/
├── unit/
│   ├── test_file_detection.py     # فرمت‌ها + فایل ناشناخته/خراب
│   ├── test_extractors_*.py       # هر Extractor مستقل
│   ├── test_validation.py         # Quality Gate
│   ├── test_fallback.py           # منطق انتقال بین مراحل
│   ├── test_state_machine.py
│   ├── test_json_writer.py        # اسکیما + نوشتن اتمیک
│   ├── test_config_priority.py
│   ├── test_security.py           # path traversal, محدودیت‌ها
│   └── test_summary.py            # محاسبه درصد موفقیت
├── integration/
│   ├── test_pipeline_end_to_end.py
│   ├── test_cli_process.py
│   └── test_providers_mocked.py   # OpenAI/Gemini با mock
├── fixtures/                      # PDF متنی/اسکن/ترکیبی، DOCX، XLSX چندشیتی، تصویر، فایل خراب/خالی
└── conftest.py
```

- تست‌های عادی **بدون اینترنت و بدون هزینه** (همه Providerهای AI با Mock)
- تست واقعی Provider: جدا، اختیاری، با marker مثل `@pytest.mark.external` و نیازمند API Key
- سناریوهای حتمی: موفقیت مرحله ۱؛ شکست ۱ و موفقیت ۲؛ شکست همه مراحل؛ خطای یک سند بدون توقف بقیه؛ نشت نکردن کلید در لاگ

---

## ۱۷. کتابخانه‌های کاندید (باید قبل از قطعی‌شدن بررسی شوند)

| حوزه | کاندیدها | ملاحظه |
|------|----------|--------|
| PDF متنی | pypdf / pdfplumber / PyMuPDF | مجوز PyMuPDF (AGPL) روی مجوز پروژه اثر دارد |
| OCR فارسی | Tesseract (fas)، EasyOCR، PaddleOCR | مقایسه دقت روی دیتاست فارسی + مجوز + وابستگی نصب |
| DOCX | python-docx | |
| XLSX | openpyxl | |
| Encoding | charset-normalizer | |
| CLI | Typer یا argparse | |
| لاگ/نمایش | logging + Rich | |
| مدل داده | Pydantic یا dataclasses | |
| تست | pytest, pytest-mock | |

ترتیب نهایی موتورهای OCR فارسی با **Benchmark** تعیین شود، نه حدس.

---

## ۱۸. ترتیب پیاده‌سازی پیشنهادی (از پایین به بالا)

1. **اسکلت پروژه:** `pyproject.toml`، ساختار پوشه‌ها، `.gitignore`، CI ساده با pytest
2. **core:** models، interfaces، exceptions، config
3. **scanner:** discovery + file_detection (+ تست)
4. **extractors ساده:** text (txt/md) ← docx ← xlsx
5. **validation:** چک‌های پایه + Quality Gate
6. **output:** schemas + json_writer اتمیک
7. **pipeline:** state، strategy، fallback، orchestrator (ابتدا با Extractor ساختگی برای تست منطق)
8. **reporting:** ترمینال، JSONL، summary (درصد موفقیت)
9. **CLI:** init / process / report
10. **PDF native + OCR محلی فارسی + تصویر**
11. **AI Providerها:** interface + OpenAI + Gemini (با Mock تست)
12. **Benchmark:** CER/WER، دیتاست و Ground Truth
13. **بعداً:** موازی‌سازی، Resume با hash، Plugin interface، API اختیاری

معیار قبول MVP همان ۱۰ بند سند مرجع است (کشف فایل، انتخاب مسیر، fallback، گزارش ترمینال،
JSON معتبر، ایزوله بودن خطاها، دلیل شکست، تست‌های سبز، عدم نشت کلید، نصب تکرارپذیر).

---

## ۱۹. تفاوت‌های دو سند و تصمیم پیشنهادی

| موضوع | نیازمندی اولیه | سند مرجع | تصمیم در این معماری |
|-------|----------------|----------|---------------------|
| ترتیب مراحل | A: کتابخانه پایتون ← B: GPT ← C: Gemini (ترتیب نوشتاری ناهمگون) | Native ← OCR ← AI | زنجیره قابل تنظیم؛ پیش‌فرض: Native/OCR محلی ← AI (ترتیب AIها در Config) |
| AI رایگان | استفاده از مدل رایگان | وابستگی به پلن رایگان ممنوع | Provider جایگزین‌پذیر؛ «رایگان» فقط یک گزینه، نه فرض معماری |
| نام خروجی | هم‌نام ورودی با پسوند json | مدیریت برخورد نام‌ها | هم‌نام + حفظ مسیر نسبی یا `document_id` در صورت برخورد |
| «هر نوع فایل» | پشتیبانی از همه فرمت‌ها | MVP مرحله‌ای | فرمت‌های MVP مشخص؛ بقیه با وضعیت UNSUPPORTED و دلیل |
| درصد موفقیت | درصد فایل‌های استخراج‌شده | تعریف روشن، جدا از Quality Score | `موفق / قابل‌پردازش` + نمایش جدا برای پشتیبانی‌نشده‌ها |

---

## ۲۰. تصمیم‌های باز (قبل از کد نهایی)

- انتخاب موتور(های) OCR فارسی و مجوز آن‌ها
- الگوریتم و آستانه‌های Quality Gate
- Schema نهایی JSON و سیاست نسخه‌بندی
- پیش‌فرض AI fallback (خاموش یا نیازمند رضایت)
- حداقل نسخه Python و سیستم‌عامل‌های پشتیبانی‌شده
- مجوز Open Source پروژه
