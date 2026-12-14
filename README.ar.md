[English](README.md) · [العربية](README.ar.md)

# سِرْب (Sirb)

**سِرْب (Sirb)** هو منسّق وكلاء ذكاء اصطناعي مفتوح المصدر يعمل محلياً على جهازك، يدير مشروعك البرمجي كشركة برمجيات صغيرة من وكلاء البرمجة.

أنت تقود العمل بصفتك **المدير التنفيذي (CEO)**، وينظّم سِرْب أدوات الذكاء الاصطناعي لديك في أدوار متخصصة: مدير المنتج (`pm`)، القائد التقني (`lead`)، المنفّذ (`builder`)، المراجع (`reviewer`)، ضمان الجودة (`qa`)، والعمليات (`devops`)، إلى جانب أدوار اختيارية مثل `db-architect` و`designer` و`security` و`docs`. يوفّر سِرْب لوحة تحكم ويب محلية (`127.0.0.1`)، وحالة مسجّلة مدعومة بـ git (`state: v2`)، وتوزيعاً ذكياً للنماذج عبر المزوّدين بحيث يعمل كل دور بالنموذج المناسب لمستواه مع مراجعة من عائلة نماذج مختلفة ونسخ احتياطية تلقائية.

![لوحة تحكم سِرْب](docs/console.png)

## المتطلبات

- **Python 3.9+** مع مكتبة `PyYAML` ([`requirements.txt`](requirements.txt))
- **git** (و`bash` على macOS/Linux، أو PowerShell على Windows)
- أداة برمجة بالذكاء الاصطناعي واحدة على الأقل مسجّلة الدخول على جهازك:
  - **Claude Code** (`claude`)
  - **OpenAI Codex CLI** (`codex`)
  - **Antigravity CLI** (`agy`)
  - **OpenCode** (`opencode`)

## التثبيت

انسخ المستودع وشغّل المثبّت مرة واحدة على جهازك:

**macOS / Linux:**
```bash
git clone https://github.com/pinsay-dev/sirb.git
cd sirb
./install.sh
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/pinsay-dev/sirb.git
cd sirb
.\install.ps1
```

الأمر الرئيسي هو `sirb`، مع توفّر `company` كاسم بديل للتوافق. يقوم المثبّت بربط الأوامر `sirb` و`company` و`agency` في `~/.local/bin` (وعلى Windows في `%LOCALAPPDATA%\sirb\bin`)، وإضافة المهارات إلى مجلدات إعدادات أدوات الذكاء الاصطناعي المثبّتة لديك.

للتحقق من التثبيت:
```bash
sirb where
```

## التحديث

لتحديث نسختك وإعادة تشغيل لوحات التحكم المحلية العاملة:

```bash
sirb update
```

يقوم `sirb update` بتنفيذ `git pull --ff-only` في مجلد الحزمة وإعادة تشغيل لوحات التحكم على نفس المنافذ (أو مرّر `--no-restart` للإبقاء عليها). يمكنك أيضاً تشغيل `git pull --ff-only` مباشرة داخل مجلد المستودع.

## إطلاق شركتك الأولى

داخل أي مستودع git لمشروعك:

```bash
cd path/to/your-product
sirb start
```

يقوم `sirb start` (أو `company start`) بفتح لوحة التحكم على شاشة **Start a company** وطباعة عنوانها المحلي. يرشدك المعالج خطوة بخطوة لإعداد اسم المشروع وأدوات الذكاء الاصطناعي وعائلة نموذج القائد وأسئلة التهيئة لكل دور، مع توضيح مصدر الإجابات المقترحة مسبقاً.

وإذا فضّلت الطرفية، يمكنك تشغيل `company start --terminal` أو الطلب من أداة الذكاء الاصطناعي لديك **"start company"** (والتي تستخدم `company onboarding <role>`).

افتراضياً، ينشئ سِرْب مستودع حالة مسجّلة محلياً (`state: v2`) خارج مشروعك (`~/company-data/<product>`) لحفظ مجلدات العمل والتسليمات وسجل الأحداث، مع إبقاء `company/company.yml` داخل مستودع المشروع. يمكنك استخدام `sirb start --files` لإبقاء ملفات الحالة داخل المستودع نفسه.

لفتح لوحة التحكم في أي وقت:

```bash
sirb open
```

## أدوات الذكاء الاصطناعي المدعومة

| الأداة | تسجيل الدخول | التحقق |
|---|---|---|
| Claude Code | `claude auth login` | `claude auth status` |
| OpenAI Codex CLI | `codex login` | `codex login status` |
| Antigravity CLI | شغّل `agy` مرة واحدة وسجّل الدخول | `agy models` |
| OpenCode | `opencode auth login` | `opencode auth list` |

## الخط العربي (اختياري)

يأتي سِرْب مزوّداً بخط **Noto Sans Arabic** (`ui/assets/noto-sans-arabic/` بترخيص SIL OFL 1.1) ليعمل التصميم العربي (RTL) مباشرة دون اتصال بالإنترنت. إذا كنت تمتلك نسختك المحلية من خط **Thmanyah Sans**، يمكنك توجيه سِرْب إلى مجلد ملفات `.woff2` الخاص بك دون نسخها داخل المستودع:

```bash
sirb fonts arabic /path/to/thmanyah-woff2-folder
```

## الترخيص والمساهمة والأمان

- **الترخيص:** [Apache License 2.0](LICENSE) — راجع [`NOTICE`](NOTICE) لإشعارات المكونات والخطوط التابعة لأطراف ثالثة.
- **المساهمة:** راجع [`CONTRIBUTING.md`](CONTRIBUTING.md) لمعرفة طريقة الإعداد المحلي وتشغيل الاختبارات وقواعد المشروع.
- **الأمان:** راجع [`SECURITY.md`](SECURITY.md) للاطلاع على نموذج الأمان المحلي وطريقة الإبلاغ عن الثغرات بشكل خاص.
