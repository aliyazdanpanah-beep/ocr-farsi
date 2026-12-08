# AI endpoints: any model, configured only in `.env`

این سند طراحی بخش AI را توضیح می‌دهد: چرا provider های مخصوص هر شرکت حذف شدند، `.env` چه شکلی دارد، و چه قواعد
ایمنی و کیفیتی رعایت می‌شود. جایگزین بخش AI در `ARCHITECTURE.md` (§۱۱) است.

## تصمیم

ما نمی‌دانیم کاربر از کدام شرکت و کدام مدل استفاده می‌کند. پس کد **هیچ شرکت یا مدلی را نمی‌شناسد** و فقط دو چیز را می‌شناسد:
اسلات‌هایی که کاربر در `.env` تعریف کرده، و *API style* (شکل درخواست/پاسخ) هر اسلات. قبلاً سه کلاس تقریباً یکسان
(`groq`، `nemotron`، `openai`) فقط در آدرس و نام فرق داشتند؛ همه‌ی آن‌ها اکنون یک style به نام `openai` هستند.

## قرارداد `.env`

هر اسلات یک مدل است. **شماره‌ی اسلات ترتیب fallback است** (کمترین شماره اول).

| متغیر | الزام | معنی |
|---|---|---|
| `AI_<n>_BASE_URL` | بله | آدرس پایه، مثلاً `https://api.groq.com/openai/v1`. با یا بدون مسیر نهایی (`/chat/completions`) پذیرفته می‌شود |
| `AI_<n>_API_KEY` | بله، جز برای `localhost` | کلید؛ فقط در هدر ارسال می‌شود، هرگز در URL |
| `AI_<n>_MODEL` | بله | نام مدل، عیناً همان که سرویس می‌خواهد (می‌تواند `/` و `:` داشته باشد) |
| `AI_<n>_STYLE` | خیر | `openai` (پیش‌فرض) یا `gemini` |
| `AI_<n>_NAME` | خیر | برچسب در لاگ و JSON؛ پیش‌فرض `ai<n>` |

```
AI_1_BASE_URL=https://api.groq.com/openai/v1
AI_1_API_KEY=...
AI_1_MODEL=...

AI_2_BASE_URL=http://localhost:11434/v1     # سرور محلی، بدون کلید
AI_2_MODEL=...
```

شماره‌ها لازم نیست پشت‌سرهم باشند. تنظیمات مشترک (`ai.enabled`، `max_pages`، `max_retries`، `temperature`، `max_tokens`)
در `config/parsextract.toml` هستند و هرگز URL، کلید یا نام مدل در TOML نمی‌آید.

### آدرس سرویس‌های رایج

آدرس‌ها را از مستندات خود سرویس تأیید کنید؛ این‌ها فقط نمونه‌اند.

| سرویس | style | `BASE_URL` |
|---|---|---|
| OpenAI | `openai` | `https://api.openai.com/v1` |
| Groq | `openai` | `https://api.groq.com/openai/v1` |
| OpenRouter | `openai` | `https://openrouter.ai/api/v1` |
| Together | `openai` | `https://api.together.xyz/v1` |
| Ollama (محلی) | `openai` | `http://localhost:11434/v1` |
| Gemini (API بومی) | `gemini` | `https://generativelanguage.googleapis.com/v1beta` |

مدل باید **تصویر بپذیرد** (vision). مدل فقط‌متنی یا خطا می‌دهد یا متن بی‌ربط.

## Style ها

- `openai`: `POST {base}/chat/completions` با پیام شامل متن و `image_url` (data URI)، هدر `Authorization: Bearer`.
- `gemini`: `POST {base}/models/{model}:generateContent` با `inline_data`، هدر `x-goog-api-key`.

افزودن style جدید (مثلاً Anthropic Messages) یعنی یک کلاس کوچک در `ai/providers/` و یک خط در `STYLE_REGISTRY` و `AI_STYLES`؛
تست `test_every_declared_style_has_a_provider_class` این دو را هم‌راستا نگه می‌دارد.

## ایمنی (چون URL را کاربر می‌دهد)

- فقط `https`؛ `http` فقط برای `localhost` / `127.0.0.1` / `::1`. `file://`، `ftp://`، نام کاربری/رمز داخل URL و URL بدون host رد می‌شوند.
  پیام خطا هرگز خود URL را تکرار نمی‌کند.
- این بررسی هم هنگام راه‌اندازی و هم دوباره درست قبل از هر ارسال انجام می‌شود (`urllib` خودش `file://` را هم باز می‌کند).
- redirect دنبال **نمی‌شود**: ریدایرکت معمولاً یعنی مسیر پایه اشتباه است (مثلاً `/v1` جا افتاده)، و دنبال کردنش می‌تواند هدر کلید را به آدرس دیگری بفرستد.
- هشدار «AI فعال است» نام اسلات، host و مدل را چاپ می‌کند، هرگز کلید را.
- همه‌ی کلیدها از لاگ، JSON خروجی و پیام‌های خطا redact می‌شوند.

## Fail-fast

وقتی AI فعال است، هر اسلات ناقص خطای روشن می‌دهد (exit code 2) و اسلات بی‌صدا نادیده گرفته نمی‌شود:

- `AI slot 2 is incomplete: AI_2_API_KEY not set`
- `AI_1_BASE_URL: plain http is only allowed for localhost; use https://`
- `unknown variable AI_1_BASEURL (known for this slot: ...)` (غلط املایی در نام متغیر، حتی وقتی AI خاموش است)
- اگر فقط متغیرهای قدیمی (`GROQ_API_KEY` و ...) باشند، پیام مهاجرت داده می‌شود.

اسلات ناقص وقتی AI خاموش است مانع اجرا نمی‌شود.

## کیفیت

مدل دلخواه یعنی کیفیت متغیر، پس موارد زیر برای سرویس‌های مختلف عمل می‌کنند:

- `temperature = 0` برای رونویسی قطعی. اگر مدل آن را نپذیرد (بعضی مدل‌های reasoning)، درخواست یک بار بدون آن تکرار می‌شود و برای صفحه‌های بعدی هم یادآوری می‌شود.
- `max_tokens`: اگر سرور `max_completion_tokens` بخواهد، نام پارامتر عوض می‌شود. پاسخی که به سقف رسیده (`finish_reason=length`
  یا `MAX_TOKENS`) **رد می‌شود** تا صفحه‌ی ناقص پذیرفته نشود و pipeline به اسلات بعدی برود. برای صفحه‌های متراکم `ai.max_tokens` را بالا ببرید.
- متن پاسخ می‌تواند رشته، لیستی از part ها، یا `null` باشد؛ `error` با HTTP 200 هم خطای روشن می‌شود.
- هر پاسخ همچنان از Validator عبور می‌کند. اعتبارسنج، نه provider، تصمیم می‌گیرد پاسخ پذیرفته شود.
- نام میزبان و مدل در `extraction.provider` ثبت می‌شود (مثلاً `api.groq.com/<model>`).

مدل‌های رایگان (`:free`) و کوچک ممکن است حروف غیرفارسی یا بی‌ربط تولید کنند (نگاه کنید به `lexicon-coverage.md`).
این طراحی کیفیت یک مدل را تضمین نمی‌کند؛ فقط اجازه می‌دهد هر مدلی وصل شود.

## `parsextract doctor`

برای هر اسلات یک تصویر مصنوعی کوچک (متن `ParsExtract 2468`، بدون هیچ داده‌ی سند) می‌فرستد و می‌گوید: آدرس در دسترس است؟
کلید پذیرفته شد؟ مدل شناخته می‌شود؟ مدل تصویر را خواند؟ خروجی هر اسلات `OK`، `WARN` یا `FAIL` است و خطاها نام متغیر مشکل‌دار را می‌گویند.
Exit code `1` است اگر هر اسلاتی `FAIL` شود.

**محدودیت:** doctor کیفیت فارسی را نمی‌سنجد. تصویر آزمایشی لاتین است، چون ساختن تصویر فارسی با اتصال درست حروف به فونت و
کتابخانه‌ی shaping نیاز دارد. سنجش واقعی نیازمند `benchmarks/` با متن مرجع است (هنوز وجود ندارد).

## مهاجرت از نسخه‌ی قبل

| قبلاً | اکنون |
|---|---|
| `GROQ_API_KEY` + `GROQ_MODEL` | `AI_1_BASE_URL=https://api.groq.com/openai/v1` + `AI_1_API_KEY` + `AI_1_MODEL` |
| `OPENROUTER_API_KEY` + `NEMOTRON_MODEL` | `AI_2_BASE_URL=https://openrouter.ai/api/v1` + `AI_2_API_KEY` + `AI_2_MODEL` |
| `OPENAI_API_KEY` + `OPENAI_MODEL` | `AI_n_BASE_URL=https://api.openai.com/v1` + کلید + مدل |
| `GEMINI_API_KEY` + `GEMINI_MODEL` | `AI_n_STYLE=gemini` + `AI_n_BASE_URL=https://generativelanguage.googleapis.com/v1beta` + کلید + مدل |
| `ai.providers = [...]` در TOML | حذف شد؛ ترتیب اسلات‌ها ترتیب fallback است |

متغیرهای قدیمی دیگر خوانده نمی‌شوند. اگر فقط آن‌ها تنظیم باشند و AI فعال شود، پیام مهاجرت نشان داده می‌شود.

## تصمیم‌های رد شده

- **نام‌گذاری شرکت‌ها در `.env`** (`GROQ_*`، `OPENAI_*`، ...): هر شرکت جدید یعنی تغییر کد.
- **حدس style از روی آدرس برای همه‌ی سرویس‌ها:** شکننده است؛ پیش‌فرض `openai` و `STYLE` صریح برای استثناها.
- **لیست مجاز نام مدل‌ها:** نام مدل‌ها مدام عوض می‌شود و کد نباید آن‌ها را بشناسد.
- **تنظیمات اضافه در هر اسلات** (هدر سفارشی، پارامتر دلخواه): فعلاً لازم نیست؛ وقتی سرویس واقعی نیاز داشت اضافه می‌شود.
