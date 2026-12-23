# AstrenShifter v1.0.0

Clean-room, **MIT-licensed**, zero-overhead multi-loader Shift GUI & HUD mod for **Astren Client**.

## Design Language — Carbon Studio
- Surfaces: `#0B0C0E`, `#101114`, `#14161A`, `#1C2026`
- Primary Accent: Acid Lime `#C8F560` / `#D6FA82`
- Specular `1px` top hairlines, zero GPU blur passes, zero per-frame heap allocations in HUD rendering.

## Wave 1 Target Matrix (`v1.0.0`)
| Minecraft | Fabric | NeoForge | Forge |
| :--- | :---: | :---: | :---: |
| `1.20.1` | Yes | — | Yes |
| `1.20.4` | Yes | — | — |
| `1.21.1` | Yes | Yes | — |
| `1.21.4` | Yes | Yes | — |
| `1.21.5` | Yes | Yes | — |
| `26.4` | Yes | Yes | — |

AstrenShifter natively targets **Minecraft 1.20.0 – 26.4+** only (zero pre-1.20 legacy code): `src/main/java` for Minecraft 26.x+ (`GuiGraphicsExtractor` + Fabric API 0.170+) and `versions/1.20-1.21/src/main/java` for Minecraft 1.20.x–1.21.x (`GuiGraphics` + `PoseStack` + Fabric API).

## Included Modules (14)
- **HUD**: FPS Counter, CPS Counter (LMB/RMB ring buffer), Keystrokes, Coordinates & Direction, Ping, Armor & Durability, Status Effects (Potions), Clock & Session Timer, Server Address, JVM Memory.
- **PvP / Render / Utility**: ToggleSprint / ToggleSneak, Smooth Zoom (`C` key + scroll wheel), Fullbright (non-destructive gamma override), Custom Vector Crosshair.

## Controls
- `Right Shift` — Open Carbon Studio Shift Menu (live search, category tabs, module cards, settings drawer, profiles)
- `Edit HUD` button (or bound key) — Live Drag & Drop HUD Editor with Snap-to-Grid (`4px`), smart alignment guides, and scroll-to-scale (`0.5x–2.5x`)

## Config Sync
Shares `config/astren-shifter.json` atomically with **Astren Client Launcher**. In-game HUD drag positions and launcher profile toggles stay in sync without overwriting user edits.

## Building
```bash
# Run pure-Java core unit tests (no Minecraft download required)
./gradlew :core:test

# Build active Stonecutter target
./gradlew build

# Build all Wave 1 targets
./gradlew chiseledBuild
```
