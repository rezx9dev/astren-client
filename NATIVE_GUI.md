# AstrenShifter v1.0 (Replaces Dormant v2.4 Java Agent)

In **Astren Client v1.0**, the legacy `-javaagent` raw OpenGL overlay (`native_gui/` + `astrenclient-core-internal.jar`) remains **permanently disabled** (`native_gui = False` in `launcher/engine.py`).

It is replaced by **`AstrenShifter`** (`astren-shifter/` + `launcher/shifter_manager.py`):
- Clean-room **MIT-licensed** multi-loader mod (Fabric, NeoForge, Forge — Wave 1: MC `1.20.1`–`26.4`).
- Native `GuiGraphics` / `DrawContext` rendering in Astren Client's **Carbon Studio** theme (`#0B0C0E` + `#C8F560`).
- Zero `-javaagent` flags, zero GPU blur passes, atomic `config/astren-shifter.json` sync with the launcher.
