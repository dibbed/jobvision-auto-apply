# JobVision Auto-Apply

[![CI](https://github.com/dibbed/jobvision-auto-apply/actions/workflows/ci.yml/badge.svg)](https://github.com/dibbed/jobvision-auto-apply/actions/workflows/ci.yml)

Preview JobVision listings with optional Gemini matching. The default does not submit applications; live attempts require explicit action and manual reconciliation. No open-source license is currently granted.


اتوماسیون ارسال رزومه به **مشاغل پیشنهادی** جاب‌ویژن با فیلتر **دورکاری، گلستان و گرگان**.

## پیش‌نیاز

- Python 3.11+
- مرورگر (برای Playwright)

## نصب

```bash
pip install -r requirements.txt
playwright install chromium
```

کپی `.env.example` به `.env` و در صورت تمایل `GEMINI_API_KEY` را پر کنید (اختیاری).

## فیلترها

- **قبول:** آگهی‌هایی که در محل کار یا توضیحات شامل **دورکاری**، **گلستان** یا **گرگان** باشند.
- **حذف:** عنوان‌های **کارآموز** / Intern.

## اجرا

اجرای پیش‌فرض صرفاً پیش‌نمایش است و هیچ رزومه‌ای ارسال یا در فهرست ارسال‌شده ثبت نمی‌کند:

```bash
python jobvision_auto_apply.py --dry-run
```

برای ورود، مرورگر را بدون `--headless` باز کنید و پس از ورود Enter بزنید. وضعیت ورود دوباره بررسی می‌شود.

ارسال واقعی فقط با گزینه صریح `--apply` انجام می‌شود. چون کلیک به‌تنهایی اثبات ارسال نیست، یک تلاش در `data/pending_jobs.json` ثبت و اجرا متوقف می‌شود. ابتدا در حساب جاب‌ویژن نتیجه را بررسی کنید؛ سپس فقط در صورت تأیید واقعی:

```bash
python jobvision_auto_apply.py --confirm-job 123456
```

اگر با بررسی حساب مشخص شد هیچ درخواست ارسالی وجود ندارد، می‌توانید با `--release-pending 123456` وضعیت نامشخص را آزاد کنید. پیش از بررسی واقعی از این دستور استفاده نکنید.

## خروجی‌ها و ایمنی

- `data/sent_jobs.json` و `data/applications.json` با نوشتن اتمیک و قفل اجرای هم‌زمان محافظت می‌شوند؛ CSV یک خروجی بازتولیدشده از JSON است.
- رکوردهای قدیمی با Dry-run ممکن است اشتباه ثبت شده باشند؛ تشخیص خودکار آن‌ها ممکن نیست. پیش از پاک‌سازی با سابقه حساب تطبیق دهید.
- خطا یا پاسخ نامعتبر Gemini در صورت فعال بودن، مانع ارسال می‌شود. عدم تنظیم کلید به معنای غیرفعال بودن فیلتر Gemini است.
- فایل HTML دیباگ حاوی داده شخصی احتمالی است و به‌صورت پیش‌فرض ذخیره نمی‌شود؛ برای فعال‌سازی آگاهانه `DEBUG_HTML_ENABLED=true` تنظیم کنید.
- شرایط استفاده پلتفرم را رعایت کنید. تست‌ها از Mock استفاده می‌کنند و ارسال واقعی ندارند.

## تنظیمات

ثابت‌ها در `config.py` (مثلاً تعداد صفحه، تایم‌اوت، آستانه امتیاز Gemini).

SDK فعلی `google-genai` است. مدل با `GEMINI_MODEL` قابل تنظیم است؛ پیش‌فرض alias رسمی `gemini-flash-latest` است که ممکن است با تغییر نسخه مدل تغییر کند. دسترسی واقعی به مدل با کلید کاربر در این تست‌ها بررسی نشده است. [راهنمای SDK](https://ai.google.dev/gemini-api/docs/migrate)

[Start here: use cases, examples and limitations](docs/START_HERE.md)

## Filtering and navigation safety

Location matching normalizes Persian/Arabic variants, recognizes whole-word internship terms, and rejects explicit remote-work negations. Job links require the expected HTTPS service origin and valid numeric job paths. Ambiguous button-to-job mappings and unexpected navigation origins are rejected. The location extraction remains a DOM heuristic, not a guarantee of matching live job listings. Synthetic labelled cases validate rule behavior, not Gemini accuracy or real-world recruitment performance.

See [local validation evidence](docs/VALIDATION_20261207.md).
