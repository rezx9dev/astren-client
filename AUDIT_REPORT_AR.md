# تقرير الفحص الشامل — Astren Client v1.0 (نسخة مُقوّاة)

> نطاق العمل: فحص سطر بسطر لكل ملفات Python / JS / CSS / HTML / الشل والتوثيق،
> ثم إصلاح كل مشكلة وتناقض مكتشف، ثم قياس الأداء قبل/بعد على نفس الآلة.
> **لم يُفتح قفل Shift GUI** (`AGENTS.md` / `RELEASE_FPS.md`)، ولم يُدّعَ أي رقم FPS
> بدون قياس فعلي على عتاد حقيقي.

---

## 1) نتائج الفحص الآلي (على كامل القاعدة)

| الفحص | النتيجة |
|---|---|
| `pyflakes` (Python) | 18 استيراد غير مستخدم + **15 اسمًا غير معرّف (NameError مؤكد)** |
| فحص أنماط AST (defaults متحركة، `except:` مكشوف، مقارنات هوية) | نظيف بعد الإصلاح |
| `node --check ui/app.js` | ينجح |
| توازن أقواس CSS | 1214 زوج (كان 1315) |
| `bash -n` لكل السكربتات | ناجح |
| `dev.py doctor` | **HEALTHY** — جسر API ‏103/113، ترجمات EN/AR‏ 284/284 بلا انحراف، قفل Shift سليم |
| اختبارات `dev.py test` | **313 اختبارًا — كلها ناجحة** (كانت 299) |

---

## 2) مشاكل حقيقية عُولجت (崩溃 / خطأ منطقي)

### 2.1 — انهيار كامل على macOS (خطوة أولى عند الإقلاع)
`launcher/platform_utils.py` يستخدم `subprocess` **بدون استيراده**، فكل دوال كشف جهاز ماك
ترمي `NameError`:
`classify_macos_model`, `detect_macos_device_family`, `get_macos_power_info`,
`is_macos_rosetta`, `send_macos_notification` — وأيضاً `detect_platform_info()` التي
تُستدعى من `get_bootstrap_state()` (أي: أيقونة نافذة الإقلاع تفشل).
**الحل:** إضافة `import subprocess`.

### 2.2 — Discord Rich Presence لا يعمل أبدًا عند تغيير السيرفر
في `app.py::_emit_event` الشرط كان `hasattr(self, "_discord_rpc")` بينما الاسم الصحيح
`self._rpc` — أي أن معرّف السيرفر داخل اللعبة **لم يصل أبداً** إلى الحضور.
**الحل:** `self._rpc is not None`.

### 2.3 — تعارض في تقييم الأنواع داخل `validators.py`
`resolve_within_dir` كانت تكتب `"Path | str"` بينما `Path` مستورد محلياً داخل الدالة فقط،
أي أن تقييم الـ annotations على مستوى الوحدة كان يرمي `NameError`.
**الحل:** نقل `from pathlib import Path` إلى أعلى الملف وتبسيط التقييم.

### 2.4 — نسخة ويندوز المخزّنة تناقض النسخة الفعلية
`installer/version_info.txt`: التعليق و`FileVersion`/`ProductVersion` يقولان **1.0.0**
لكن `filevers=(2, 4, 0, 0)` و`prodvers=(2, 4, 0, 0)` — أي أن مستكشف ويندوز وSmartScreen
كانا سيعرضان **2.4.0** بينما مثبّت NSIS يقول `VIProductVersion "1.0.0.0"`.
**الحل:** `(1, 0, 0, 0)` في المكانين + اختبار يربط الملف بـ `launcher.__version__`.

### 2.5 — تنظيف الأكواد الميتة والمتبقّية
- 18 استيراداً غير مستخدم في `engine.py` / `fps_optimizer.py` / `game_installer.py`.
- `import tempfile` مكرّر في `shifter_manager.py`.
- متغيرات ميتة: `_pkt_len`, `_pong_len` (crash_doctor), `game_dir` (shift_overlay).
- **44 سطر ترجمة `shiftgui_*` ميتة** في `i18n.py` (EN+AR) لا يستخدمها أي عنصر.

---

## 3) التناقضات التي عُولجت (كود vs توثيق vs واجهة)

| # | التناقض | الحقيقة بعد الفحص | الإجراء |
|---|---|---|---|
| 1 | **الواجهة تقول "ALL 33 MODULES"** بينما الكتالوج 20 موداً فقط | استوديو Shift GUI القديم (`SHIFT_GUI_META`) كان **ميتاً بالكامل**: لا يوجد أي عنصر `shiftgui-*`/`sg-*` في `index.html`، و`loadShiftGuiStudio()` كان مجرد `shiftGuiState = null` | حذف **579 سطر JS** ميت + **591 سطر CSS** ميت (`.shiftgui-*`, `.sg-*`, `.hud-drag-chip`, `.lunar-*`, `#tab-shiftgui`) والاستوديو الحي الوحيد `renderShifterStudio` المدفوع بكتالوج الخلفية |
| 2 | `README`: ثيم **`paper-stone`** | المعرّف الحقيقي `light` ("Pearl Light") — لا يوجد `paper-stone` في أي ملف | تصحيح README |
| 3 | `dev.py` و`DEV_GUIDE.md`: **"16 mod config targets"** | `_CONFIG_TO_MOD_KEYWORD` يحوي **23** إعداداً | التصحيح + اختبار يربط الرقم بالكود |
| 4 | `ONE_PASS_TEST_AR.md`: مجلد `AstrenClient-v2` | المجلد الفعلي `AstrenClient-v1.0` | التصحيح |
| 5 | `COMPATIBILITY.md` / `COMPLETION_STATUS.md` / `RELEASE_AUDIT.md` / `DEV_GUIDE.md` تقول **v2.4 / 2.4.0** | الإصدار `1.0.0` | التصحيح + اختبار يمنع الظهور مجدداً |
| 6 | `ui/app.js` و`build.sh` و`discord_rpc.py` و`build_internal_mod.py` (6 مواضع) تقول **v2.4 / 2.4.0** | — | التصحيح |
| 7 | `IMPROVEMENTS.md`: "57 Python tests" + "Shift GUI remains a separate Qt overlay" + "Rebuilt the internal Java agent" | لا يوجد Qt overlay ولا Java agent في التشغيل؛ الاختبارات الآن 313 | إعادة كتابة الملف |
| 8 | **3 سجلات وحدات مختلفة** لـ Shift GUI (legacy overlay 18، كتالوج المود 20، META في JS 33) | السطح الحي هو كتالوج `shifter_manager` (20) | إلغاء سجل JS الميت بالكامل |

---

## 4) الأداء — قياس قبل/بعد (نفس الآلة، ذاكرة ساخنة)

| المقياس | قبل | بعد | التحسّن |
|---|---|---|---|
| استكشاف `get_rust_core_status()` ×200 | 31.0 ms | **0.15 ms** | **≈204×** |
| `get_bootstrap_state()` ×50 | 32.9 ms | **10.8 ms** | **3.0×** |
| الحلقة الساخنة (RAM+CPU+نسخ+مودات+تحميلات) ×50 | 11.6 ms | **3.6 ms** | **3.2×** |
| سطور اللعبة → عدد استدعاءات WebView IPC (200 سطر) | **200** | **1** | **200×** |
| حفظ إعداد ×20 (كتابة مزدوجة) | 23.9 ms | 22.2 ms | 1.08× (+أيضاً إلغاء إعادة قراءة الملف) |
| استيراد `app` | 134 ms | 136 ms | دون تغيير (لم يُزدف شيء) |
| `ui/app.js` | 5542 سطراً | **4967** | −575 (−10.4%) |
| `ui/styles.css` | 6792 سطراً | **6201** | −591 (−8.7%) |

### ما الذي تغيّر تقنياً؟
1. **تذكّر نتائج فحص Rust/cargo** (`rust_bridge.py`): كانت كل استدعاء يمسح 6 مسارات +
   `PATH` (≈36 عملية `stat`)، والأسوأ أن **تبديل التحميلات يستدعيها باستمرار**.
   الآن الكتل والفشل مخزّنان 10 ثوانٍ، ويُبطل التخزين بعد البناء.
2. **دفع سجلات اللعبة على دفعات** (`app.py`): كان كل سطر `evaluate_js` **محجوباً**
   (round-trip واحد لكل سطر، وسجل ماينكرافت ينفجر بعشرات الأسطر/ثانية أثناء الإقلاع).
   الآن يُخزَّن في buffer ويُرسل حدث واحد `logs_batch` كل 150ms، والطرف JS يقبله.
   `history` يبقى كاملاً فلا يضيع أي سطر.
3. **كتابة الإعداد مرتين** (`config.py`): كان يُسلَّط الملف ثم **يُعاد قراءته من القرص**
   لعمل مرآة `.json.good`. الآن نص واحد يكتب الملفين (نصف عمليات E/I).
   كما أن `get()` لا يعمل `deepcopy` للقيم المجردة (str/int/bool/None).
4. **استوديو ميت**: حذف 579 سطر JS + 591 سطر CSS معدومة الاستخدام.

---

## 5) الاختبارات الجديدة (14 اختباراً في `tests/test_v25_hardening.py`)

1. `subprocess` مستورد فعلاً ودوال ماك لا ترمي `NameError`.
2. `typing.get_type_hints(resolve_within_dir)` ينجح (وقفل الهروب من المجلد).
3. `game_server_changed` يصل فعلاً إلى `self._rpc`.
4. 60 سطر لوج → استدعاء IPC **واحد** يحمل `logs_batch` بـ60 عنصراً، والأحداث غير
   اللوجية تبقى فورية.
5. كاش فحص Rust يمنع إعادة مسح `PATH` (≤ استدعاءَين لـ`shutil.which` لخمس دورات).
6. مرآة `.json.good` مطابقة للملف، والتعافي من ملف تالف.
7. الوثائق تصف v1.0 ولا تحمل `2.4.0` / `(v2.4)`.
8. `README` بلا `paper-stone`، وعدد إعدادات المودات = 23 فعلاً.
9. `IMPROVEMENTS.md` لا يدّعي ميزات محذوفة.
10. استوديو v2.4 المحذوف لا يعود (`SHIFT_GUI_META` / `shiftgui-` / `.shiftgui-`).
11. الكتالوج =20 موداً فريداً، والرندر كتالوجي، ولكل HUD معاينة.
12. `filevers`/`prodvers` في ملف ويندوز = `launcher.__version__`، وNSIS متطابق.
13. لا بقايا `v2.4`/`2.4.0` في المصادر المُصدَّرة.
14. تطابق حدث `logs_batch` بين Python وJavaScript.

بالإضافة إلى ذلك، **شدّدنا** اختبار `test_all_js_dom_ids_exist_in_html`: كان يستثني
`shiftgui-*`/`sg-*` لتفادي الكود الميت، وبات كل معرّف يستدعيه `app.js` يجب أن يوجد فعلاً في
`index.html` (النتيجة الآن 0 نواقص بدون أي استثناء).

---

## 6) ما لم يتغيّر عمداً (وسببه)

- **قفل Shift GUI** (`AGENTS.md`, `RELEASE_FPS.md`): لم يُفعَّل أي overlay/agent، ولم
  تُعرض واجهة legacy. الاستوديو الحي الحالي (`data-tab="shifter"`) مطلوب من `dev.py doctor`
  وسليم.
- **مسار الإعدادات القديم** `obsidian-shiftgui.json` بقي كما هو في `engine.py` لتوافق
  الإعدادات المحفوظة (مذكور في تعليقات الكود ومغطّى باختبارات موجودة).
- **لا ادّعاءات FPS رقمية**: تحسيناتنا على جانب اللانشر (أي/OA/IPC)، أما ضبط الفريمات
  فبقي كما هو: متوافق مع العتاد وقابل للتراجع، دون وعود بأرقام.
- **لم يُختبَر على عتاد حقيقي**: إطلاق ماينكرافت فعلي، FPS حقيقي، OAuth حقيقي، وبناء
  الحزم على ويندوز/macOS/AppImage ما زالت تتطلب جهازاً حقيقياً (كما هو موثّق في
  `COMPATIBILITY.md`).

---

## 7) أوامر التحقق

```bash
python3 dev.py test     # 313 اختباراً + JS + CSS + Shell  → ALL CHECKS PASSED
python3 dev.py doctor   # جسر API + i18n + قفل Shift       → HEALTHY
```
