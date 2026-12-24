# تقرير التدقيق — الجولة 3 (تحديث واجهة Shift داخل اللعبة + إنقاص كود Shift GUI الميت)

التاريخ: 2026-12-18 · المشروع: AstrenClient v1.0.0 · الأساس: `AstrenClient-v1.0-round2.zip`
الحالة النهائية: **`javac` على `astren-shifter/core` = exit 0 · CoreSelfTest = ALL 31 CHECKS PASSED ·
`python3 dev.py test` = 366 اختباراً ناجحاً ( skipped=2 ) + ALL CHECKS PASSED · `dev.py doctor` = HEALTHY ·
`node --check ui/app.js` = OK · `pyflakes` نظيف**

---

## 1. المحور الأول — إزالة كود Shift GUI الميت

### 1.1 ما حُذف فعلياً (7 ملفات + مجلد)

| الملف | السبب |
|---|---|
| `launcher/shift_overlay.py` | واجهة Shift GUI القديمة (Overlay/Studio) — لا يقرأها أي نشاط حي |
| `launcher/assets/astrenclient-core-internal.jar` | نسخة v2.4 من الوكيل: تُبنى من مصادر v2.4 ولا تخدم المود الجديد — تُغذّى العدّاد خطأً |
| `scripts/build_internal_mod.py` | سكربت بناء الوكيل الداخلي الميت (كان يستدله CI) |
| `ui/icons/shiftgui.svg` | أيقونة التبويب الميت — استُبدلت بـ `shifter.svg` |
| `tests/test_overlay_reliability.py` | يختبر `launcher.shift_overlay` المحذوف |
| `tests/test_native_gui.py` | يختبر `native_gui.py` + `tools/test_native_gui.py` المحذوفين في الجولة 1 |
| `tests/test_agent_runtime.py` + `tests/native_stubs/` | يستورد `scripts.build_internal_mod` ويلزم `native_gui` المفقودين — يفشل دائماً |
| `launcher/assets/` (أصبح فارغاً) | مجلد الأصول لم يعد له أي ملف |

### 1.2 ما أُبقي كما هو (كما طلبت)

- **قفل `-javaagent`** داخل `build_launch_command()` (منع إعادة تفعيل التحقق الميت) — مصون ومعه اختباره في `tests/test_in_game_launch.py::test_launch_has_shift_gui_lock_and_no_agent`.
- **`native_gui = False`** في `engine.py` (يمنع رفع الواجهة الأصلية).
- `INTERNAL_MOD_FILENAME` و `_is_internal_obsidian_mod` و `supports_obsidian_internal_mod` — لفلترة أي JAR قديم `astrenclient-core-internal.jar` قد يصل إلى `mods/` من مثبّت قديم (حماية إضافية).
- `launcher/shifter_manager.py`، `dev.py` (مسار الاختباران)، و `tests/test_shift_studio.js` (لا يعتمد على الملفات المحذوفة).

### 1.3 ما عُدّل

- `launcher/engine.py`: حُذفت الدوال الميتة الثلاث (`get/save_shift_gui_config`, `DEFAULT_SHIFT_GUI_CONFIG`, `ensure_obsidian_internal_mod`, `INTERNAL_MOD_ASSET`) — استُبدلت باستيرادات حيّة (`_detect_mrpack_loader`, `read_obsidian_telemetry`).
- 6 ملفات اختبار حُذف منها تعريفات الوكيل الميتة (مع إبقاء الاختبارات التي تتحقق من «عدم وجوده» وتمليكها لتسمية الـ mods).
- `.github/workflows/build-appimage.yml`: حُذفت خطوتا «Rebuild internal agent» اللتان تفشلان الآن (السكربت محذوف).

**نتيجة:** لا شيء حيّ يقرأ الملفات المحذوفة، والقفل الأهم (`-javaagent`) + `native_gui = False` سليمان.

---

## 2. المحور الثاني — ترقية واجهة Shift داخل اللعبة (Carbon Studio)

### 2.1 ما أُضيف

| الملف | الإضافة |
|---|---|
| `astren-shifter/src/main/java/.../render/CarbonUi.java` (**جديد**) | بنك حركات صغير ثابت (128 خانة، بدون أي استيراد من Minecraft): `step(key, target, dt)` لليّن الحركة، `keyName()` لعرض المفاتيح، وقراءة `Shift/Ctrl` عبر `GLFW.glfwGetCurrentContext()` مباشرة (بدون أي توقيع من Minecraft) |
| نسخته في `versions/1.20-1.21/...` | مطابق بايت-لب-بايت |
| `core/CarbonTheme.java` | 5 درجات فقط: **Carbon Lime / Cyan / Amber / Coral / Ice** — بدون أي بنفسجي + دوال `lerp/clamp01` |
| `core/HudLayoutEngine.java` | إضافة **محاذاة إلى حواف الشاشة** (يمين/يسار/أعلى/أسفل) بجانب محاذاة المنتصف والمجاورين من الجولة 2 |
| `CarbonDraw.java` (شجرتان) | `togglePill` متحرك بإبهام منزلق، `headerGradient` خفيف (شرائح `fill` مكدّسة بدل الـ shader)، `keybindChip` بنص مقصوص ومتوسّط، شريط تمرير 2px بدل 3px، تباين بطاقات أعلى، شارة «HUD» أوضح |
| `ShifterMenuScreen.java` (شجرتان) | فتح/غلق بـ fade + تكبير خفيف (`openT` ease-out)، لين تمرير العمود، لين hover/toggle لكل بطاقة، زر مفتاح بجانب كل وحدة يعرض المفتاح الحالي ويُسجّل ضغطة جديدة، صف «Accent Color» بداخل الدرج يطابق الاستوديو |
| `HudEditorScreen.java` (شجرتان) | **Ctrl+Z** لـ 16 خطوة تراجع (وحدة واحدة + رفع دفعة)، عدّاد تغيير الحجم المؤقت (1.5 ثانية)، تثبيت الحدود عند تغيير الدقة |

### 2.2 ما عُدّل في الواجهة

- **الدرج (Settings):** النقر على الشريط يقفز إلى القيمة مباشرة، وسحب مع `Shift` يعطي دقة ×0.25، وصف «Accent Color» بأزرار Swatch.
- **شريط البحث يختفي** أثناء حركة الفتح/الغلق (حتى لا تُرسم عناصر خارج القماش) — سلوك موجود أصلاً، موثّق الآن بـ `setVisible(openT >= 0.999f)`.
- **الشريط الجانبي:** خط فاصل بين القائمة والمحتوى أوضح (`0x26FFFFFF`).
- **مفاتيح الاختصار:** ESC يُغلق القائمة بحركة سلسة بدل القفز المفاجئ.
- **استوديو اللانشر** (`ui/app.js`): مطابقة للألوان الخمسة نفسها (لم يتغير كوده — الدرجات تأتي من `launcher/shifter_manager.py`).

### 2.3 الألوان

```
#C8F560 Carbon Lime · #38BDF8 Cyan · #FBBF24 Amber · #F87171 Coral · #7DD3FC Ice
```
متطابقة 1:1 بين `CarbonTheme.ACCENT_SWATCHES` (Java) و `CARBON_ACCENT_SWATCHES` (Python) و `catalog.swatches` في الاستوديو — يتحقق منها اختبار جديد.

**صفر بنفسجي** في: `CarbonTheme.java`، `ui/styles.css`، `ui/app.js` (حُذفت 4 بدائل `#9161FF` → `#C8F560`).

---

## 3. ما لم يُغيَّر (القيود)

- **كل توقيعات Minecraft 26.4 / Fabric API 0.170.0:** `GuiGraphicsExtractor`, `extractRenderState`, `KeyEvent`, `MouseButtonEvent`, `setScreenAndShow`, `KeyMappingHelper.registerKeyMapping`, `HudElementRegistry`, `MouseHandler.onButton`.
- أعمدة `ShifterModule` لا تزال: `anchor`, `x`, `y`, `w`, `h`, `scale`, `visible` — لا حقول `animX/animY/fade` جديدة (الحركة في شاشة الرسم فقط = صفر ضغط على الكائن وصفر GC).
- `ShifterConfig` (10 عمود)، `ModuleSetting` و`ConfigManager.save()` الذرّي، واختبارات Dynamic FPS الـ17 وإصلاحات الجولتين 1 و2.
- لا `backdrop-filter` ولا `blur(` في الواجهة، ودعم 1.20+ فقط.

---

## 4. اختبارات جديدة

`tests/test_shifter_ui_round3.py` — **19 اختباراً**:
1. الملفات المحذوفة غائبة فعلاً + لا ميّت يستوردها + القفل (`-javaagent`, `native_gui = False`) موجودان + CI لا يبني الوكيل بعد الآن.
2. تطابق الدرجات الخمسة بين Java و Python + صفر بنفسجي + صفر blur.
3. وجود `CarbonUi.java` ومطابقته بين الشجرتين + فتح/غلق متحرك + لين hover/toggle + لين التمرير + تدرّج الرأس + شريط تمرير 2px.
4. شريحة المفتاح + التقاط المفتاح + النقر للقفز + الخطوة الدقيقة مع Shift + عدد صفوف متزامن بين الرسم والنقر (3× لكل شجرة).
5. مكدّس Ctrl+Z + العدّاد المؤقت + تثبيت الحدود عند تغيير الدقة + محاذاة حواف الشاشة في `HudLayoutEngine`.

**النتيجة النهائية: 366 اختباراً ناجحاً ( skipped=2 ) · HEALTHY · `javac` core exit 0 · CoreSelfTest 31/31.**
