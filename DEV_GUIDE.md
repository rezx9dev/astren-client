# دليل التطوير السريع — Astren Client v1.0

تم تنظيم المشروع بشكل معياري لتسهيل القراءة والتعديل والاختبار بأمر واحد.

## أوامر التطوير السريعة (`dev.py` / `Makefile`)

| الأمر | الوظيفة |
|---|---|
| `python3 dev.py test` (أو `make test`) | تشغيل جميع اختبارات Python + فحص JavaScript + فحص توازن CSS + فحص سكربتات Shell |
| `python3 dev.py doctor` (أو `make doctor`) | فحص أدوات البيئة + تطابق جسر `ui/app.js` مع `app.py` + تطابق مفاتيح الترجمة `EN/AR` |
| `python3 dev.py fps-report` (أو `make fps`) | عرض ملخص إعدادات الفريمات وعدد خيوط البناء وإعدادات المودات الـ 16 |
| `python3 dev.py build-rust` (أو `make rust`) | بناء نواة Rust الأصلية (`astren-core`) |
| `python3 dev.py run` (أو `make run`) | تشغيل اللانشر مباشرة |
| `python3 dev.py clean` (أو `make clean`) | تنظيف ملفات `__pycache__` و `*.pyc` |

## خريطة الملفات الأساسية

- **`app.py`**: نقطة الدخول وجسر `LauncherBridge` الذي يربط الواجهة بـ Python.
- **`launcher/fps_optimizer.py`**: وحدة تحسين الفريمات المستقلة (أعلام JVM، بيئة Linux/GPU، تحسين `options.txt`، وإعدادات 23 مود أداء مع النسخ الاحتياطي التلقائي `.orig.bak`).
- **`launcher/engine.py`**: إدارة النسخ (Instances)، المودات، المودباكات، وتشغيل اللعبة.
- **`launcher/rust_bridge.py`** + **`rust_core/src/main.rs`**: المهام السريعة بلغة Rust (التجزئة، فك الضغط الآمن، فحص السيرفرات، الأرشفة، وتحليل الأعطال) مع بديل تلقائي في Python.
- **`launcher/config.py`**: الثوابت وحزمة مودات الفريمات `FPS_BOOST_SUITE` وحفظ الإعدادات.
- **`ui/index.html`**, **`ui/app.js`**, **`ui/styles.css`**: واجهة المستخدم (الوضع الداكن/الفاتح، العربي RTL، ووضع Lite UI).

## كيفية إضافة ميزة جديدة في 3 خطوات

1. أضف المنطق البرمجي في الوحدة المناسبة داخل `launcher/` (مثلاً `launcher/fps_optimizer.py` لتحسينات الأداء).
2. عرّف الدالة على `LauncherBridge` داخل `app.py` واستدعها من `ui/app.js` عبر `window.pywebview.api.<method>()`.
3. شغّل `python3 dev.py doctor` ثم `python3 dev.py test` للتأكد من عدم وجود أي تعارض.
