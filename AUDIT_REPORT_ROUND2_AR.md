# تقرير الجولة الثانية — تدقيق مركّز (AstrenClient v1.0 / AstrenShifter 1.0.0)

تاريخ التنفيذ: 2026-12-18 — النطاق: **ثلاثة محاور فقط**، دون كسر أي سلوك قائم.

---

## 1. القبول (Acceptance)

| البند | النتيجة |
|---|---|
| `python3 dev.py test` | **`Ran 340 tests … OK (skipped=2)`** + `ALL CHECKS PASSED` (الجولة الأولى: 313 → **+27 اختبارًا جديدًا**) |
| `python3 dev.py doctor` | **`Status: HEALTHY`** — 103 نداء JS / 113 method جسر (missing **0**)، i18n **284 EN / 284 AR (drift 0)**، HTML i18n **219 (missing 0)**، Shift Lock **OK**، Shifter2.5 **MIT clean-room**، cargo **NOT FOUND** |
| `node tests/test_shift_studio.js` | `catalog parity, refresh, filter and inspector passed` |
| `node --check ui/app.js` / `bash -n *.sh` | سليم |
| دعم الإصدارات | **1.20+ فقط** (لم يُضف أي إصدار أقدم) |
| ثيمة Carbon Studio | **صفر `backdrop-filter: blur`**، صفر متغيّرات بنفسجية |
| قفل واجهة Shift | `SHIFT_GUI_META` / `renderShiftGuiStudio` / `shiftgui-` / `#tab-shiftgui` / `.hud-drag-chip` **غير موجودة** |
| توقيعات 26.4 / Fabric 0.170.0 | **لم تُمس** (`GuiGraphicsExtractor`, `extractRenderState`, `KeyEvent`, `MouseButtonEvent`, `setScreenAndShow`, `KeyMappingHelper.registerKeyMapping`, `HudElementRegistry`, `MouseHandler.onButton`) |

---

## 2. المحور الأول — مود AstrenShifter

### 2.1 صيد NPE ودورة الحياة (8 ملفات)

| # | الخطر | قبل | بعد |
|---|---|---|---|
| 1 | **استبدال الشاشة يُبطل المود كله**: `openFlag` كان يُمسح بواسطة `onClose()` فقط، فإذا استُبدلت الشاشة (الخروج من سيرفر، شاشة تعطّل، شاشة من مود آخر) بقي `true` → الهيد مخفي إلى ما لا نهاية، أو Right Shift لا يفتح القائمة إلى ما لا نهاية | `onClose()` فقط | `public static void syncOpenFromScreen(Object current)` في الشاشتين + استدعاء في **أول سطر** من `HudOverlayRenderer.render()` قبل أي `return` → تصلّح نفسها كل فريم |
| 2 | `render(g, mc)` يفحص `mc.player` دون فحص `g`/`mc` | — | `if (g == null \|\| mc == null) return;` |
| 3 | `mc.getDebugOverlay().showDebugScreen()` عند وجود F3 | حارس صفر | `var dbg = ...; if (dbg != null && ...)` |
| 4 | `GameRendererFovMixin`: `double base = cir.getReturnValue()` يفكّ تغليف `Double` قد يكون `null` → NPE داخل mixin = تعطّل اللعبة | تغليف مباشر | `Double base` + `if (base == null) return;` (الشجرتان) |
| 5 | مسارات الخروج من السيرفر: `mc.player`/`mc.level`/`getConnection()` | **محميّة بالفعل** (`renderScoreboard`، `renderCoords`، `renderArmor`، `renderPotions`، `readPing`, `renderCustomCrosshair`) | تم التحقق فقط — لا تغيير |
| 6 | تغيير حجم الشاشة: `HudLayoutEngine.resolveRect` + `snapDragPosition` | **مقفولة بالفعل** على حدود الشاشة (`clampInt`، `toNormalized` 0..1) | لا تغيير مطلوب |
| 7 | حدود التمرير: `computeMaxScroll` + قمع `scrollOffset`/`drawerScrollOffset` في كل إطار | **صحيحة** (+ قصّ `enableScissor`) | لا تغيير |
| 8 | الحفظ الذرّي: `ConfigManager.save()` → `createTempFile` + `ATOMIC_MOVE` مع `AtomicMoveNotSupportedException` fallback + `finally delete` | **سليم** (لا تلف JSON ممكن) | أُضيف فقط **تجنّب الكتابة عند غياب التغيير** |

### 2.2 تقليل تخصيص `String` لكل فريم في `HudOverlayRenderer.java`

الشجرتان (`src/main` لـ 26.4 و `versions/1.20-1.21`) متطابقتان حرفيًا عدا رموز API المعروفة.

* **بنك memo لكل ودجت** (حقل واحد لكل ودجت، مفتاحه قيم primitive، **صفر تخصيص عند الإصابة**):
  `fps`, `clock`, `cps`, `reach`, `combo`, `ping`, `memory`, `compass`, `coords`, `potions`, `keystrokes`.
* **`refreshScoreView`**: كان `listPlayerScores(obj).stream().filter().sorted().limit(12).toList()` + `getString()` لكل صف **كل إطار (~240 مرة/ثانية)** → الآن **5 مرات/ثانية** (دلو 200 مللي + هوية الـ Objective)، ويُخزَّن العنوان والقيم جاهزة.
* **`potionLabels`**: تسميات التأثيرات + `String.format` لكل تأثير كل إطار → **4 مرات/ثانية** (المدة تتحرك مرة/ثانية أصلًا).
* **الساعة**: `LocalTime.now().format(...)` كل إطار → **مرة/دقيقة** (النص لا يتغير إلا عند تغيّر الدقيقة).
* **`ModuleRegistry.hudModules()`**: كان يبني `ArrayList` + ينسخ 16 مرجعًا **كل إطار** → مخزّن (`hasHudWidget` نهائي).
* **`ModuleRegistry.filter()`**: memo مفتاح/قيمة **محصور بـ 32 مدخلًا مع كنس**، والانتماء يعتمد فقط على (فئة، نص بحث) — حالة `enabled` تُقرأ حيّة من الـ module فلا يمكن أن تتقادم القائمة.
* **`ShifterModule.matchesSearch`**: 4 × `toLowerCase()` لكل module لكل إطار أثناء الكتابة في مربع البحث (~80 سلسلة/إطار) → `regionMatches(true, …)` **بصفر تخصيص**.

### 2.3 مراجعة `ShifterMenuScreen` + `HudEditorScreen`

* **السحب والإفلات**: `mouseDragged` يستخدم `snapDragPosition` الذي يقفل الإحداثيات داخل الشاشة ✓، و`dragging` يُصفّر في `mouseReleased` ✓.
* **الحفظ**: كل نقرة تمرّ على `client.saveConfig()` → ذرّي ✓. أُضيف استثناء الكتابة عند:
  * تمرير الماوس على ودجت والقيمة مسكونة عند 0.5x/2.5x (`if (m.scale != prevScale)`).
  * أزرار `+/-` للـ scale والـ slider عند بلوغ الحد (`if (s.asDouble() != prevVal)`).
* **الشريط الجانبي**: `catMods.stream().filter(enabled).count()` لكل فئة كل إطار → حلقة `for` عادية (صفر تخصيص Stream).

---

## 3. المحور الثاني — البناء التلقائي وواجهة المستخدم

### 3.1 `launcher/shifter_manager.py :: auto_build_shifter_jar()`

| البند | الحالة | الإجراء |
|---|---|---|
| مسافات في المسارات | **آمن** — `subprocess.run(cmd)` بقائمة argv (لا `shell=True`)، `-cp` عبر `os.pathsep.join`، المصدر كعناصر منفصلة | تم التثبيت باختبار |
| تنظيف الملفات المؤقتة | **عطل**: `tmp_jar = target_cache / f".{out_jar.name}.tmp"` اسم ثابت، وإذا فشل `zipfile` يبقى ملف ناقص في مجلد الكاش للأبد (واسم ثابت = تصادم بين عمليتي بناء متزامنتين) | **`tempfile.mkstemp(prefix=f".{out_jar.name}.", suffix=".tmp")` فريد** + `finally: tmp_jar.unlink(missing_ok=True)` (لا فعل بعد نجاح `os.replace`) |
| تنظيف المجلد المؤقت للبناء | **سليم** — `with tempfile.TemporaryDirectory(...)` ينظّف ذاتيًا حتى عند الاستثناء | تم التحقق |
| تكافؤ `sys._MEIPASS` (AppImage/EXE/DMG) | **سليم** — `_app_bundle_root()` تقرأ `sys._MEIPASS` وإلا `Path(__file__).parent.parent` | تم التحقق + اختبار |
| اكتشاف `javac` على 3 أنظمة | **سليم** — `javac.exe` على Windows، `/Library/Java/JavaVirtualMachines` على macOS، `/usr/lib/jvm` على Linux، مع `JAVA_HOME`/`ProgramFiles` | لا تغيير |
| مصادر مود داخل الحزمة المجمّدة | **سليم** — `AstrenClient.spec` يشحن الجذور الأربعة (راجع المحور الثالث) | تم التحقق |

### 3.2 `ui/app.js`

| البند | النتيجة |
|---|---|
| سقف عناصر `logs_batch` في DOM | **موجود مسبقًا** عند **500**: `while (box.childNodes.length > 500) box.removeChild(box.firstChild);` وإعادة البناء من `renderConsoleBox()` ≤500، وحلقة `state.consoleLogs` نفسها مقصوصة بـ 500 مع `shift()`. **لم أرفعه إلى 1000 عمداً** (500 يكفي ويقلل الذاكرة)، وأضفت **اختبارًا** يثبّت السقفين معًا. |
| تسريب مستمعين عند تبديل التبويب | فحص **كامل** لـ 57 استدعاء `addEventListener`: كلها إمّا داخل `wireEvents()` (تُستدعى مرة واحدة)، أو محميّة بـ `dataset.bound`، أو مربوطة بعُقد تُعاد بناؤها (`innerHTML = ""`)، أو تُزيل نفسها (`onUp`/`onKey`). **العثر الوحيد**: زر BIND كان يكدّس مستمع `window.keydown` عند النقر المتكرر قبل ضغط مفتاح → **إصلاح**: `bindBtn._keyRecorder` يزيل المستمع السابق قبل إضافة جديد. |

---

## 4. المحور الثالث — التغليف و CI

| الملف | النتيجة |
|---|---|
| `AstrenClient.spec` | **سليم**: يشحن `ui/`, `assets/`, `launcher/assets/shifter/`, **جذور AstrenShifter الأربعة** (شرط شرطية على وجودها)، و`bin/astren-core*`. | ملفات الطرف الثالث | كلها معلّنة (`webview`, `minecraft_launcher_lib`, `PIL`, `psutil`, `requests` + `gi`/`WebKit2` للـ Linux + `objc`/`AppKit`/`WebKit` لمك) | `PySide6`/`PyQt6` مستثناة **وبشكل آمن** (كل استخدامها داخل `try/except`). |
| `.github/workflows/build-appimage.yml` | **عطل حقيقي**: تشغّل `bash build_appimage.sh` دون تثبيت `appimagetool` ودون `APPIMAGETOOL_SHA256`، والسكربت **يرفض** تنزيل الأداة غير الموثّقة → `exit 1` → خطوة AppImage **حمراء دائمًا**. **إصلاح**: أُضيفت خطوة تثبيت `appimagetool` (نفس التي يستخدمها `zip-to-release.yml`). |
| `.github/workflows/zip-to-release.yml` | **سليم**: يغطّي `build-windows` (NSIS) + `build-linux` (AppImage + Setup) + `build-macos` (DMG + Portable) + `create-draft-release`، ويثبّت appimagetool قبل `build_appimage.sh`. |
| `installer/AstrenClientSetup.nsi` | **سليم**: كل المسارات نسبية إلى مجلد السكربت (`..\dist`, `..\LICENSE`, `..\bin`) ✓، منطق `IfFileExists … 0 +N` صحيح ✓، `RequestExecutionLevel user` متوافق مع `InstallDir $LOCALAPPDATA` ✓، `VIProductVersion "1.0.0.0"` ✓. |
| `installer/version_info.txt` | `filevers/prodvers = (2,5,0,0)` ✓ (مُصلَح في الجولة الأولى). |
| `build_appimage.sh` / `build_exe.ps1` / `build_macos.sh` | مسارات متسقة (`dist/`, `build/`, `bin/`)، `set -euo pipefail`، وكل الملفات المطلوبة موجودة (`assets/astren-client.desktop`, `scripts/build_internal_mod.py`, `ui/icons/astren-256.png`). |
| **ما لم يُختبَر** | لا يوجد Gradle/شبكة/ملف `26.4.jar` هنا → **لا يُجمَّع المود**؛ لا يوجد `cargo` → لا يُبنى الرست كور. |

---

## 5. القياسات

### 5.1 ميكرو-بنش Java (JDK 21.0.13.1، 300,000 تكرار/عملية)

يقيس **نفس العملية** قبل (التعبير الذي كان ينفَّذ كل إطار) وبعد (المسار المخزَّن الآن). المسار «بعد» يشمل تكلفة استدعاء واجهة (~3–5 ns) لكلا الطرفين.

| العملية | قبل (ns/op) | بعد (ns/op) | قبل (B/op) | بعد (B/op) | التسرّع |
|---|---:|---:|---:|---:|---:|
| صفوف وترتيب السكوربورد | 453.6 | 30.0 | **776.0** | **0.0** | 15.1× |
| الساعة `HH:mm` | 132.1 | 8.1 | **224.0** | **0.0** | 16.3× |
| Reach `%.2f blocks` (`String.format`) | 582.5 | 7.3 | **784.0** | **0.0** | 79.5× |
| نص FPS | 42.0 | 3.9 | **56.0** | **0.0** | 10.7× |
| قراءة الذاكرة | 137.1 | 4.3 | **56.0** | **0.0** | 31.8× |
| تسميات الجرعات ×3 | 1423.2 | 4.2 | **2184.0** | **0.0** | 336.9× |
| سطر البوصلة | 59.9 | 5.2 | **136.0** | **0.0** | 11.5× |
| `hudModules()` | 104.5 | 3.6 | **160.0** | **0.0** | 28.7× |
| فلتر القائمة (نص بحث) | 2804.1 | 128.6 | **3976.0** | **40.7** | 21.8× / 97.8× أقل بايت |

**حصيلة الإطار الواحد** (كل ودجات الهيد مفعّلة، دون القائمة):
`2935 ns → 67 ns` (**≈44×**) و`4376 B → 0 B`.
أي **≈1.05 MB/ثانية من القمامة الصغيرة (young-gen) كانت تُنتَج وتوقَف** عند 240 إطار/ثانية.
مع القائمة مفتوحة: `8352 B → 41 B` للإطار.

### 5.2 قياسات أخرى

| القياس | القيمة |
|---|---|
| `javac` على كامل حزمة `core/` (بلا Minecraft) | **exit 0** — كل تغييرات Java في `core/` مُجمَّعة فعليًا |
| عدد أخطاء `javac` غير «missing symbol» على ملفات الشاشة/المود | **0** (نفس عددها قبل التعديل: 8 و10 — أخطاء `@Override` بسبب غياب classpath) |
| فروقات الشجرتين بعد التعديل | **فارغة** عدا الرموز المعروفة (`GuiGraphics`/`g.text`↔`g.drawString`/`pushPose`↔`pushMatrix`/`identifier`↔`location`) |
| اتزان أقواس/أقواس دائرية لكل ملفات Java المعدَّلة | متطابق |
| سقف سجل المكوّن | 500 (سلسلة + DOM) |

---

## 6. الفروقات (13 ملفًا معدَّلًا + ملف اختبار جديد)

| الملف | أسطر قبل → بعد |
|---|---|
| `astren-shifter/src/main/.../render/HudOverlayRenderer.java` | 428 → **600** (+172) |
| `astren-shifter/versions/1.20-1.21/.../render/HudOverlayRenderer.java` | 428 → **600** (+172) |
| `astren-shifter/src/main/.../render/ShifterMenuScreen.java` | +15 (sync) +6 (صفحة) +9 (تجنّب الكتابة) |
| `astren-shifter/src/main/.../render/HudEditorScreen.java` | +15 (sync) +4 (تجنّب الكتابة) |
| `astren-shifter/versions/1.20-1.21/...` (نفس الملفات الأربعة) | مطابقة |
| `astren-shifter/**/mixin/GameRendererFovMixin.java` (×2) | +3 |
| `astren-shifter/core/.../ModuleRegistry.java` | 160 → **186** (+26) |
| `astren-shifter/core/.../ShifterModule.java` | 103 → **118** (+15) |
| `launcher/shifter_manager.py` | 874 → **886** (+12) |
| `ui/app.js` | 4967 → **4976** (+9) |
| `.github/workflows/build-appimage.yml` | +9 (خطوة appimagetool) |
| `tests/test_v25_round2.py` | **جديد — 27 اختبارًا** |

---

## 7. ما لم يتغيّر عمداً

* **لا** ادّعاءات أرقام FPS (لا يوجد بنش على عتاد حقيقي).
* **لا** كشف لواجهة Shift GUI القديمة المخمدة (`AGENTS.md` / `RELEASE_FPS.md`).
* **لا** توقيعات Minecraft 26.4 / Fabric 0.170.0 تغيّرت.
* **لا** سلوك واجهة/مظهر تغيّر: نفس الثيمة، نفس التخطيط، نفس أسماء الوحدات الـ 20.
* الملفات المعدَّلة في Java **متطابقة بين الشجرتين** (الفارق بينهما كان ويظل رموز API فقط).

---

---

## 8. إصلاح عاجل بعد التسليم — كرش ماينكرافت عند الإقلاع (PowerState.HIDDEN)

**العطل:** `No enum constant dynamic_fps.impl.PowerState.HIDDEN` + `exit code 4294967295`.
**السبب:** `launcher/fps_optimizer.py` كان يكتب `"hidden"` داخل `states` في `config/dynamic_fps.json`، بينما Dynamic FPS **3.11.11** أعاد تسمية الثابت إلى `invisible`.

| # | ما تم | الملف |
|---|---|---|
| 1 | المولّد يكتب **`invisible`** بدل `hidden` | `launcher/fps_optimizer.py` (السطر 1385) |
| 2 | **ترحيل تلقائي قبل الإطلاق**: `migrate_dynamic_fps_power_states()` تنقل المفتاح القديم `states.hidden` → `states.invisible` **مع الحفظ الحرفي للقيمة**، وتُستدعى (أ) عند كل إقلاع قبل تجهيز الأوامر وبشرط أن تعمل حتى لو كان `auto_tune` مطفأ، و(ب) داخل `_heal_broken_mod_configs` فتغطي مسارات ULTRA-PERF و`tune_performance_mod_configs`. الكتابة ذرّية (`_write_text_atomic`)، والدالة تعيد `False` على الملف المفقود/التالف/المُرحَّل مسبقًا فلا إعادة كتابة | `launcher/fps_optimizer.py` + `launcher/engine.py` (`build_launch_command`) |
| 3 | **قاعدة تشخيص وإصلاح** في Crash Doctor: `DYNAMICFPS_STATE_RULE` أول قاعدة في `CRASH_RULES`، وتُفحص **قبل** استشارة نواة Rust حتى لا تُصنَّف كعطل مود عام، وزر الإصلاح `heal_dynamic_fps` → `LauncherBridge.heal_dynamic_fps_config()` | `launcher/crash_doctor.py` + `app.py` + `ui/app.js` |
| 4 | **17 اختبارًا** في `tests/test_dynamic_fps_states.py`: منع رجوع `hidden` في المصدر وفي الملف المُولَّد، الترحيل مع حفظ القيمة، التكرار (idempotency) وعدم إعادة الكتابة، الملفات المفقودة/التالفة، خطاف ما قبل الإطلاق، القاعدة (مع محاكاة نواة Rust تعيد تشخيصًا عامًا تفوز فيه قاعدتنا)، وزر الإصلاح | `tests/test_dynamic_fps_states.py` |

**النتائج:** `python3 dev.py test` → **`Ran 357 tests … OK (skipped=2)`** + `ALL CHECKS PASSED` (340 → **357**)؛ `python3 dev.py doctor` → **HEALTHY** (جسر **104 JS / 114 Python، missing 0**)؛ `node --check ui/app.js` سليم.

*الملفات المُسلَّمة: `client_work/AstrenClient-v1.0-round2.zip` (تحديث الجولة الثانية، يحوي هذا التقرير داخل الشجرة)، مع بقاء `client_work/AstrenClient-v1.0-hardened.zip` (الجولة الأولى) للمقارنة.*
