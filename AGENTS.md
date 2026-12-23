# Contributor policy for AstrenClient

## Shift GUI release lock

The Shift GUI is intentionally dormant in the FPS-focused release. Keep its source code only; do not enable its runtime, add it to the launcher UI, install or attach its Java agent, or expose settings to users. Ignore legacy configuration values and environment variables that could activate it.

**Do not activate or expose Shift GUI to any user unless Majed explicitly requests that an agent do so.** Treat this as an owner-only release gate, not a routine implementation decision. If a future task requests general FPS work, preserve this lock. The next release may resume Shift GUI development only after the owner asks for it.

## Performance release

Keep the launcher focused on stable FPS performance. Avoid promising a numeric FPS gain without a benchmark on representative hardware. Prefer reversible, hardware-aware defaults; preserve user settings and provide backups for edits to Minecraft options.
