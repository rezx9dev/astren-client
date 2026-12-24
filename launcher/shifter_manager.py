"""AstrenShifter v1.0 — Clean-room MIT Multi-Loader Shift GUI & HUD Manager.

Synchronizes launcher Carbon Studio settings (20 flagship modules, typed per-module
settings, 6 curated profiles, HUD coordinates/scales, and JSON profile import/export)
atomically with `config/astren-shifter.json` and manages `astren-shifter-*.jar`
lifecycle in instance `mods/` directories. Never injects `-javaagent` or legacy
`astrenclient-core-internal.jar`.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
import os
import re
import shutil
from pathlib import Path
from typing import Any

SHIFTER_VERSION = "1.0.0"
SHIFTER_SCHEMA_VERSION = 2
SHIFTER_CONFIG_FILENAME = "astren-shifter.json"
SHIFTER_JAR_PREFIX = "astren-shifter-"

# Carbon Studio accent swatches: Carbon Lime / Cyan / Amber / Coral / Ice.
# Exactly five, zero purple/violet, byte-identical with CarbonTheme.ACCENT_SWATCHES
# in astren-shifter/core (in-game menu) so the launcher studio matches 1:1.
CARBON_ACCENT_SWATCHES: tuple[str, ...] = (
    "#C8F560",
    "#38BDF8",
    "#FBBF24",
    "#F87171",
    "#7DD3FC",
)

# Canonical 45 flagship modules + typed settings — synced 1:1 with ModuleRegistry.java
SHIFTER_MODULES: tuple[dict[str, Any], ...] = (
    {
        "id": "fps", "name": "FPS Counter", "desc": "Live frame rate + 1% Low stability readout",
        "category": "hud", "hud": True, "default_enabled": True,
        "x": 0.015, "y": 0.02, "anchor": "top_left", "w": 96, "h": 20,
        "settings": [
            {"key": "show_low", "label": "Show 1% Low FPS", "kind": "toggle", "default": True},
            {"key": "style", "label": "Display Style", "kind": "choice", "default": "pill", "choices": ["pill", "minimal", "brackets"]},
        ],
    },
    {
        "id": "cps", "name": "CPS Counter", "desc": "Zero-GC left & right clicks per second tracker",
        "category": "pvp", "hud": True, "default_enabled": True,
        "x": 0.015, "y": 0.065, "anchor": "top_left", "w": 86, "h": 20,
        "settings": [
            {"key": "show_rmb", "label": "Show Right Click", "kind": "toggle", "default": True},
            {"key": "separator", "label": "Separator", "kind": "choice", "default": "|", "choices": ["|", "/", "-"]},
        ],
    },
    {
        "id": "keystrokes", "name": "Keystrokes", "desc": "WASD, Space & LMB/RMB live input caps with CPS",
        "category": "pvp", "hud": True, "default_enabled": True,
        "x": 0.015, "y": 0.12, "anchor": "top_left", "w": 102, "h": 104,
        "settings": [
            {"key": "show_mouse", "label": "Show LMB / RMB", "kind": "toggle", "default": True},
            {"key": "show_space", "label": "Show Spacebar", "kind": "toggle", "default": True},
            {"key": "show_cps", "label": "Embed CPS in LMB/RMB", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "coords", "name": "Coordinates", "desc": "X / Y / Z position, facing direction, biome & Nether coords",
        "category": "hud", "hud": True, "default_enabled": True,
        "x": 0.015, "y": 0.34, "anchor": "top_left", "w": 146, "h": 54,
        "settings": [
            {"key": "show_biome", "label": "Show Biome", "kind": "toggle", "default": True},
            {"key": "show_direction", "label": "Show Facing", "kind": "toggle", "default": True},
            {"key": "show_nether", "label": "Show Nether Coords", "kind": "toggle", "default": False},
        ],
    },
    {
        "id": "direction", "name": "Compass HUD", "desc": "Sleek top-bar cardinal compass with degree markers",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.36, "y": 0.015, "anchor": "top_center", "w": 170, "h": 22,
        "settings": [
            {"key": "show_degrees", "label": "Show Degrees", "kind": "toggle", "default": True},
            {"key": "width", "label": "Bar Width", "kind": "slider", "default": 170.0, "min": 120.0, "max": 260.0, "step": 10.0},
        ],
    },
    {
        "id": "ping", "name": "Ping", "desc": "Live multiplayer latency with color-coded quality indicator",
        "category": "pvp", "hud": True, "default_enabled": True,
        "x": 0.88, "y": 0.02, "anchor": "top_right", "w": 74, "h": 20,
        "settings": [
            {"key": "color_coded", "label": "Color-Coded Ping", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "armor", "name": "Armor & Durability", "desc": "Live equipped armor pieces & held item durability %",
        "category": "pvp", "hud": True, "default_enabled": True,
        "x": 0.86, "y": 0.66, "anchor": "bottom_right", "w": 86, "h": 92,
        "settings": [
            {"key": "show_percent", "label": "Show Durability %", "kind": "toggle", "default": True},
            {"key": "show_mainhand", "label": "Include Mainhand", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "potions", "name": "Status Effects", "desc": "Active potion effects with Roman amplifiers & timers",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.82, "y": 0.10, "anchor": "top_right", "w": 128, "h": 64,
        "settings": [
            {"key": "show_timers", "label": "Show Remaining Time", "kind": "toggle", "default": True},
            {"key": "show_amplifier", "label": "Show Level (I/II/III)", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "reach", "name": "Reach Display", "desc": "Live attack hit distance in blocks with decay timer",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.78, "anchor": "bottom_left", "w": 96, "h": 20,
        "settings": [
            {"key": "decay", "label": "Decay Seconds", "kind": "slider", "default": 3.0, "min": 1.0, "max": 8.0, "step": 0.5},
        ],
    },
    {
        "id": "combo", "name": "Combo Counter", "desc": "Consecutive PvP hit streak counter",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.82, "anchor": "bottom_left", "w": 92, "h": 20,
        "settings": [
            {"key": "timeout", "label": "Reset Seconds", "kind": "slider", "default": 3.5, "min": 1.5, "max": 8.0, "step": 0.5},
        ],
    },
    {
        "id": "scoreboard", "name": "Clean Scoreboard", "desc": "Carbon Studio sidebar styling with red-numbers toggle",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.84, "y": 0.34, "anchor": "top_right", "w": 120, "h": 88,
        "settings": [
            {"key": "hide_numbers", "label": "Hide Red Numbers", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "clock", "name": "Clock & Session", "desc": "Local 12h/24h clock and active session playtime",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.065, "anchor": "top_right", "w": 108, "h": 20,
        "settings": [
            {"key": "format_24h", "label": "24-Hour Format", "kind": "toggle", "default": True},
            {"key": "show_session", "label": "Show Session Timer", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "server_ip", "name": "Server Address", "desc": "Current multiplayer host or Singleplayer badge",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.42, "y": 0.065, "anchor": "top_center", "w": 134, "h": 20,
        "settings": [
            {"key": "hide_port", "label": "Hide Default Port", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "memory", "name": "JVM Memory", "desc": "Live heap usage in megabytes with utilization %",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.92, "anchor": "bottom_left", "w": 110, "h": 20,
        "settings": [
            {"key": "show_percent", "label": "Show Percentage", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "togglesprint", "name": "Toggle Sprint", "desc": "Persistent toggleable sprint & sneak with HUD indicator",
        "category": "pvp", "hud": True, "default_enabled": True,
        "x": 0.015, "y": 0.87, "anchor": "bottom_left", "w": 112, "h": 20,
        "settings": [
            {"key": "toggle_sneak", "label": "Enable Toggle Sneak", "kind": "toggle", "default": False},
            {"key": "show_hud", "label": "Show Status Pill", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "zoom", "name": "Smooth Zoom", "desc": "Exponential smooth camera zoom on C key + scroll wheel",
        "category": "render", "hud": False, "default_enabled": True,
        "x": 0.50, "y": 0.50, "anchor": "top_center", "w": 0, "h": 0,
        "settings": [
            {"key": "zoom_fov", "label": "Target FOV", "kind": "slider", "default": 24.0, "min": 10.0, "max": 50.0, "step": 2.0},
            {"key": "scroll_zoom", "label": "Scroll Wheel Zoom", "kind": "toggle", "default": True},
            {"key": "smooth_cam", "label": "Smooth Sensitivity", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "fullbright", "name": "Fullbright", "desc": "Non-destructive max gamma lighting in caves & night",
        "category": "render", "hud": False, "default_enabled": True,
        "x": 0.50, "y": 0.50, "anchor": "top_center", "w": 0, "h": 0,
        "settings": [
            {"key": "gamma", "label": "Brightness Boost", "kind": "slider", "default": 15.0, "min": 2.0, "max": 15.0, "step": 1.0},
        ],
    },
    {
        "id": "crosshair", "name": "Custom Crosshair", "desc": "Crisp vector reticle (Cross, Dot, Circle, Chevron)",
        "category": "pvp", "hud": False, "default_enabled": False,
        "x": 0.50, "y": 0.50, "anchor": "top_center", "w": 0, "h": 0,
        "settings": [
            {"key": "style", "label": "Reticle Style", "kind": "choice", "default": "cross", "choices": ["cross", "dot", "circle", "chevron"]},
            {"key": "size", "label": "Arm Length", "kind": "slider", "default": 4.0, "min": 2.0, "max": 12.0, "step": 1.0},
            {"key": "gap", "label": "Center Gap", "kind": "slider", "default": 2.0, "min": 0.0, "max": 8.0, "step": 1.0},
            {"key": "outline", "label": "Dark Outline", "kind": "toggle", "default": True},
            {"key": "dynamic_target", "label": "Highlight on Entity", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "freelook", "name": "360° Freelook", "desc": "Hold Left Alt to orbit camera without turning your body",
        "category": "utility", "hud": False, "default_enabled": False,
        "x": 0.50, "y": 0.50, "anchor": "top_center", "w": 0, "h": 0,
        "settings": [
            {"key": "hold_mode", "label": "Hold Key Mode", "kind": "toggle", "default": True},
            {"key": "invert_pitch", "label": "Invert Vertical", "kind": "toggle", "default": False},
        ],
    },
    {
        "id": "timechanger", "name": "Time & Weather", "desc": "Client-side Day / Sunset / Midnight & Clear Sky override",
        "category": "render", "hud": False, "default_enabled": False,
        "x": 0.50, "y": 0.50, "anchor": "top_center", "w": 0, "h": 0,
        "settings": [
            {"key": "time_preset", "label": "Sky Time", "kind": "choice", "default": "sunset", "choices": ["day", "noon", "sunset", "midnight"]},
            {"key": "clear_weather", "label": "Force Clear Weather", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "speedometer", "name": "Speedometer", "desc": "Live movement speed in blocks/sec or km/h with EMA smoothing",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.73, "anchor": "bottom_left", "w": 96, "h": 20,
        "settings": [
            {"key": "include_y", "label": "Include Vertical (3D)", "kind": "toggle", "default": False},
            {"key": "unit", "label": "Speed Unit", "kind": "choice", "default": "b/s", "choices": ["b/s", "km/h"]},
        ],
    },
    {
        "id": "biome", "name": "Biome Display", "desc": "Dedicated compact pill showing your current biome",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.68, "anchor": "bottom_left", "w": 118, "h": 20,
        "settings": [
            {"key": "uppercase", "label": "Uppercase Label", "kind": "toggle", "default": False},
        ],
    },
    {
        "id": "daycounter", "name": "Day Counter", "desc": "World survival day counter with Dawn/Day/Dusk/Night phase",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.11, "anchor": "top_right", "w": 108, "h": 20,
        "settings": [
            {"key": "show_phase", "label": "Show Day Phase", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "saturation", "name": "Hunger & Saturation", "desc": "Exact food level and hidden saturation readout",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.63, "anchor": "bottom_left", "w": 112, "h": 20,
        "settings": [
            {"key": "show_ratio", "label": "Show /20 Max", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "health_bar", "name": "Health & Absorption", "desc": "Numeric HP readout with golden absorption hearts bonus",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.38, "y": 0.82, "anchor": "bottom_center", "w": 114, "h": 20,
        "settings": [
            {"key": "show_percent", "label": "Show HP Percent", "kind": "toggle", "default": False},
        ],
    },
    {
        "id": "item_counter", "name": "Item Counter", "desc": "Live inventory counter for Arrows, Pearls, Gapples & Totems",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.56, "anchor": "bottom_right", "w": 96, "h": 20,
        "settings": [
            {"key": "track_item", "label": "Tracked Item", "kind": "choice", "default": "arrows", "choices": ["arrows", "pearls", "gapples", "totems"]},
        ],
    },
    {
        "id": "target_hud", "name": "Target HUD", "desc": "Shows name, live HP bar & distance of the entity you look at",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.54, "y": 0.56, "anchor": "top_center", "w": 138, "h": 36,
        "settings": [
            {"key": "show_distance", "label": "Show Distance", "kind": "toggle", "default": True},
            {"key": "show_bar", "label": "Show Health Bar", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "entity_count", "name": "Entity Counter", "desc": "Live loaded entity count with lag-spike threshold color",
        "category": "render", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.16, "anchor": "top_right", "w": 102, "h": 20,
        "settings": [
            {"key": "warn_threshold", "label": "Warn Above", "kind": "slider", "default": 150.0, "min": 50.0, "max": 500.0, "step": 25.0},
        ],
    },
    {
        "id": "light_level", "name": "Light Level", "desc": "Block & sky light level at feet with mob-spawn risk alert",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.21, "anchor": "top_right", "w": 114, "h": 20,
        "settings": [
            {"key": "show_warning", "label": "Mob Spawn Alert", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "stopwatch", "name": "Stopwatch", "desc": "In-game speedrun & PvP match timer with tenths precision",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.42, "y": 0.11, "anchor": "top_center", "w": 104, "h": 20,
        "settings": [
            {"key": "running", "label": "Timer Running", "kind": "toggle", "default": True},
            {"key": "show_tenths", "label": "Show Tenths", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "fps_graph", "name": "Frame Time Graph", "desc": "Real-time 60-frame frametime sparkline & average ms readout",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.52, "anchor": "bottom_left", "w": 128, "h": 36,
        "settings": [
            {"key": "target_ms", "label": "Target Frame ms", "kind": "slider", "default": 16.0, "min": 4.0, "max": 33.0, "step": 2.0},
        ],
    },
    {
        "id": "low_health_vignette", "name": "Low Health Alert", "desc": "Subtle crimson screen-edge pulse when HP drops low",
        "category": "pvp", "hud": False, "default_enabled": False,
        "x": 0.50, "y": 0.50, "anchor": "top_center", "w": 0, "h": 0,
        "settings": [
            {"key": "threshold", "label": "HP Threshold", "kind": "slider", "default": 6.0, "min": 2.0, "max": 12.0, "step": 1.0},
            {"key": "intensity", "label": "Pulse Intensity", "kind": "slider", "default": 0.45, "min": 0.15, "max": 0.85, "step": 0.05},
        ],
    },
    {
        "id": "hurt_indicator", "name": "Combat Status", "desc": "Live time since last hit taken & active combat tag",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.26, "anchor": "top_right", "w": 106, "h": 20,
        "settings": [
            {"key": "show_timer", "label": "Show Seconds", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "attack_cooldown", "name": "Attack Cooldown", "desc": "Live melee swing charge bar (0-100% READY) for perfect crits",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.44, "y": 0.76, "anchor": "bottom_center", "w": 114, "h": 26,
        "settings": [
            {"key": "show_percent", "label": "Show Charge %", "kind": "toggle", "default": True},
            {"key": "only_charging", "label": "Hide When Ready", "kind": "toggle", "default": False},
        ],
    },
    {
        "id": "xp_progress", "name": "XP & Level", "desc": "Current XP level with live progress bar toward next level",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.44, "y": 0.86, "anchor": "bottom_center", "w": 112, "h": 26,
        "settings": [
            {"key": "show_bar", "label": "Show Progress Bar", "kind": "toggle", "default": True},
            {"key": "show_percent", "label": "Show Percentage", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "chunk_coords", "name": "Chunk & Region", "desc": "Live chunk coordinates, in-chunk offset & region file",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.46, "anchor": "top_left", "w": 132, "h": 20,
        "settings": [
            {"key": "show_relative", "label": "Show In-Chunk Pos", "kind": "toggle", "default": True},
            {"key": "show_region", "label": "Show Region File", "kind": "toggle", "default": False},
        ],
    },
    {
        "id": "player_count", "name": "Online Players", "desc": "Live multiplayer server player count badge",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.31, "anchor": "top_right", "w": 96, "h": 20,
        "settings": [
            {"key": "show_label", "label": "Show Label", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "air_supply", "name": "Breath / Oxygen", "desc": "Underwater oxygen progress bar with low-air drowning alert",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.44, "y": 0.70, "anchor": "bottom_center", "w": 114, "h": 26,
        "settings": [
            {"key": "always_show", "label": "Always Show", "kind": "toggle", "default": False},
            {"key": "warn_percent", "label": "Low Air Alert %", "kind": "slider", "default": 35.0, "min": 10.0, "max": 70.0, "step": 5.0},
        ],
    },
    {
        "id": "held_item", "name": "Held Item Info", "desc": "Active mainhand item name, enchant badge & durability bar",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.38, "y": 0.76, "anchor": "bottom_center", "w": 136, "h": 26,
        "settings": [
            {"key": "show_durability", "label": "Show Durability Bar", "kind": "toggle", "default": True},
            {"key": "show_count", "label": "Show Stack Count", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "potion_counter", "name": "Healing & Pots", "desc": "Live inventory count for Splash Pots, Soups, Rockets & Carrots",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.51, "anchor": "bottom_right", "w": 104, "h": 20,
        "settings": [
            {"key": "track_type", "label": "Tracked Item", "kind": "choice", "default": "pots", "options": ["pots", "soups", "rockets", "carrots"]},
        ],
    },
    {
        "id": "inventory_slots", "name": "Inventory Space", "desc": "Live free/used inventory slots with full-bag warning color",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.86, "y": 0.46, "anchor": "bottom_right", "w": 108, "h": 20,
        "settings": [
            {"key": "show_free", "label": "Show Free Slots", "kind": "toggle", "default": True},
            {"key": "warn_slots", "label": "Warn Below Slots", "kind": "slider", "default": 4.0, "min": 1.0, "max": 12.0, "step": 1.0},
        ],
    },
    {
        "id": "pitch_yaw", "name": "Pitch & Yaw", "desc": "Precision camera Yaw & Pitch angles for parkour & speedruns",
        "category": "utility", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.41, "anchor": "top_left", "w": 138, "h": 20,
        "settings": [
            {"key": "decimals", "label": "Decimal Places", "kind": "choice", "default": "1", "options": ["0", "1", "2"]},
        ],
    },
    {
        "id": "elytra_hud", "name": "Elytra Flight", "desc": "Altitude, vertical climb rate & equipped Elytra durability bar",
        "category": "hud", "hud": True, "default_enabled": False,
        "x": 0.82, "y": 0.40, "anchor": "top_right", "w": 132, "h": 26,
        "settings": [
            {"key": "always_show", "label": "Show Without Elytra", "kind": "toggle", "default": False},
            {"key": "show_durability", "label": "Show Durability Bar", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "cps_peak", "name": "Peak CPS", "desc": "Tracks session peak LMB & RMB clicks per second",
        "category": "pvp", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.095, "anchor": "top_left", "w": 116, "h": 20,
        "settings": [
            {"key": "show_rmb_peak", "label": "Include RMB Peak", "kind": "toggle", "default": True},
        ],
    },
    {
        "id": "fps_stability", "name": "FPS Stability", "desc": "Live 1% Low to FPS smoothness ratio & stutter health badge",
        "category": "render", "hud": True, "default_enabled": False,
        "x": 0.015, "y": 0.58, "anchor": "bottom_left", "w": 120, "h": 20,
        "settings": [
            {"key": "show_ratio", "label": "Show Smoothness %", "kind": "toggle", "default": True},
        ],
    },
)

SHIFTER_MODULE_MAP: dict[str, dict[str, Any]] = {m["id"]: m for m in SHIFTER_MODULES}

# 6 Curated presets — synced 1:1 with ProfilePresets.java
SHIFTER_PRESETS: dict[str, tuple[str, ...]] = {
    "pvp": ("fps", "cps", "cps_peak", "keystrokes", "ping", "armor", "reach", "combo", "attack_cooldown", "target_hud", "togglesprint", "zoom", "fullbright", "crosshair"),
    "esports": ("fps", "fps_stability", "cps", "keystrokes", "ping", "armor", "togglesprint", "crosshair"),
    "bedwars": ("fps", "cps", "keystrokes", "ping", "armor", "potions", "direction", "held_item", "inventory_slots", "togglesprint", "zoom", "fullbright", "freelook"),
    "crystal": ("fps", "cps", "ping", "armor", "potions", "potion_counter", "combo", "low_health_vignette", "hurt_indicator", "scoreboard", "togglesprint", "fullbright", "crosshair"),
    "fps": ("fps", "fps_stability", "fps_graph", "memory", "fullbright", "togglesprint"),
    "survival": ("fps", "coords", "direction", "clock", "armor", "potions", "xp_progress", "air_supply", "elytra_hud", "saturation", "zoom", "fullbright", "timechanger"),
    "minimal": ("fps", "togglesprint", "zoom"),
}

_WAVE1_LOADERS = frozenset({"fabric", "neoforge", "forge"})
_VALID_ANCHORS = frozenset({"top_left", "top_center", "top_right", "bottom_left", "bottom_center", "bottom_right"})
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def parse_mc_version_tuple(mc_version: str) -> tuple[int, int, int] | None:
    """Parse MC version string (e.g. '1.21.4', '26.4', '1.20.1-fabric') into (major, minor, patch)."""
    raw = str(mc_version or "").strip()
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", raw)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def get_shifter_support(mc_version: str, loader: str) -> dict[str, Any]:
    """Evaluate whether AstrenShifter Wave 1 supports (mc_version, loader)."""
    ldr = str(loader or "vanilla").strip().lower()
    ver = str(mc_version or "").strip()
    vt = parse_mc_version_tuple(ver)

    if ldr == "vanilla" or not ldr:
        return {
            "supported": False,
            "wave": "wave1",
            "loader": "vanilla",
            "mc_version": ver,
            "reason": "vanilla_requires_loader",
            "message": "AstrenShifter requires Fabric, NeoForge, or Forge.",
        }

    if vt is None:
        return {
            "supported": False,
            "wave": "unknown",
            "loader": ldr,
            "mc_version": ver,
            "reason": "unknown_version",
            "message": f"Unrecognized Minecraft version: {ver}",
        }

    in_supported_range = (vt[0] == 1 and vt[1] >= 20) or vt[0] >= 26
    if not in_supported_range:
        return {
            "supported": False,
            "wave": "unsupported",
            "loader": ldr,
            "mc_version": ver,
            "reason": "unsupported_version",
            "message": f"AstrenShifter supports Minecraft 1.20+ only (got {ver}).",
        }

    if ldr not in _WAVE1_LOADERS:
        return {
            "supported": False,
            "wave": "wave1",
            "loader": ldr,
            "mc_version": ver,
            "reason": "unsupported_loader",
            "message": f"Loader '{ldr}' is not supported by AstrenShifter Wave 1.",
        }

    if ldr == "forge" and vt >= (1, 21, 0):
        return {
            "supported": False,
            "wave": "wave1",
            "loader": ldr,
            "mc_version": ver,
            "reason": "use_neoforge_or_fabric",
            "message": f"Use NeoForge or Fabric for AstrenShifter on Minecraft {ver}.",
        }
    if ldr == "neoforge" and vt < (1, 20, 4):
        return {
            "supported": False,
            "wave": "wave1",
            "loader": ldr,
            "mc_version": ver,
            "reason": "use_forge_or_fabric",
            "message": f"Use Forge or Fabric for AstrenShifter on Minecraft {ver}.",
        }

    return {
        "supported": True,
        "wave": "wave1",
        "loader": ldr,
        "mc_version": ver,
        "reason": "ready",
        "message": f"AstrenShifter v{SHIFTER_VERSION} ready for {ldr.title()} {ver}.",
    }


def _default_settings_for_module(mod_spec: dict[str, Any]) -> dict[str, Any]:
    return {s["key"]: s["default"] for s in mod_spec.get("settings", [])}


def default_shifter_config() -> dict[str, Any]:
    """Return a clean Carbon Studio schema v2 configuration dictionary."""
    modules: dict[str, dict[str, Any]] = {}
    for m in SHIFTER_MODULES:
        modules[m["id"]] = {
            "enabled": bool(m["default_enabled"]),
            "x": float(m["x"]),
            "y": float(m["y"]),
            "anchor": str(m["anchor"]),
            "scale": 1.0,
            "show_background": True,
            "settings": _default_settings_for_module(m),
        }
    return {
        "schema_version": SHIFTER_SCHEMA_VERSION,
        "enabled": True,
        "menu_key": "RSHIFT",
        "zoom_key": "C",
        "active_profile": "pvp",
        "accent_color": "#C8F560",
        "bg_opacity": 0.86,
        "show_border": True,
        "snap_grid": True,
        "grid_size": 4,
        "hide_in_f3": True,
        "zoom_fov": 24.0,
        "modules": modules,
    }


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        f = float(val)
        if f != f:  # NaN
            return default
        return max(lo, min(hi, round(f, 4)))
    except (TypeError, ValueError):
        return default


def normalize_shifter_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Sanitize and fill defaults for any partial or external astren-shifter.json."""
    base = default_shifter_config()
    if not isinstance(raw, dict):
        return base

    base["enabled"] = bool(raw.get("enabled", base["enabled"]))
    menu_key = str(raw.get("menu_key") or base["menu_key"]).strip().upper()[:24]
    base["menu_key"] = menu_key or "RSHIFT"
    zoom_key = str(raw.get("zoom_key") or base["zoom_key"]).strip().upper()[:24]
    base["zoom_key"] = zoom_key or "C"

    profile = str(raw.get("active_profile") or base["active_profile"]).strip().lower()
    base["active_profile"] = profile if profile in SHIFTER_PRESETS or profile == "custom" else "custom"

    accent = str(raw.get("accent_color") or base["accent_color"]).strip().upper()
    base["accent_color"] = accent if _HEX_RE.match(accent) else "#C8F560"

    base["bg_opacity"] = _clamp_float(raw.get("bg_opacity"), 0.15, 1.0, base["bg_opacity"])
    base["show_border"] = bool(raw.get("show_border", base["show_border"]))
    base["snap_grid"] = bool(raw.get("snap_grid", base["snap_grid"]))
    try:
        base["grid_size"] = max(1, min(32, int(raw.get("grid_size", base["grid_size"]))))
    except (TypeError, ValueError):
        base["grid_size"] = 4
    base["hide_in_f3"] = bool(raw.get("hide_in_f3", base["hide_in_f3"]))
    base["zoom_fov"] = _clamp_float(raw.get("zoom_fov"), 10.0, 60.0, base["zoom_fov"])

    raw_mods = raw.get("modules")
    if isinstance(raw_mods, dict):
        for mid, defaults in base["modules"].items():
            entry = raw_mods.get(mid)
            if not isinstance(entry, dict):
                continue
            defaults["enabled"] = bool(entry.get("enabled", defaults["enabled"]))
            defaults["x"] = _clamp_float(entry.get("x"), 0.0, 1.0, defaults["x"])
            defaults["y"] = _clamp_float(entry.get("y"), 0.0, 1.0, defaults["y"])
            anchor = str(entry.get("anchor") or defaults["anchor"]).strip().lower()
            defaults["anchor"] = anchor if anchor in _VALID_ANCHORS else defaults["anchor"]
            defaults["scale"] = _clamp_float(entry.get("scale"), 0.5, 2.5, defaults["scale"])
            defaults["show_background"] = bool(entry.get("show_background", defaults["show_background"]))

            raw_settings = entry.get("settings")
            spec = SHIFTER_MODULE_MAP[mid]
            if isinstance(raw_settings, dict):
                for s in spec.get("settings", []):
                    k = s["key"]
                    if k not in raw_settings:
                        continue
                    v = raw_settings[k]
                    if s["kind"] == "toggle":
                        defaults["settings"][k] = bool(v)
                    elif s["kind"] == "slider":
                        defaults["settings"][k] = _clamp_float(v, float(s["min"]), float(s["max"]), float(s["default"]))
                    elif s["kind"] == "choice":
                        choices = s.get("choices", [])
                        sv = str(v).strip()
                        matched = next((c for c in choices if c.lower() == sv.lower()), None)
                        if matched is not None:
                            defaults["settings"][k] = matched

    return base


def config_path_for_game_dir(game_dir: Path) -> Path:
    return Path(game_dir) / "config" / SHIFTER_CONFIG_FILENAME


def load_shifter_config(game_dir: Path) -> dict[str, Any]:
    path = config_path_for_game_dir(game_dir)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict):
                return normalize_shifter_config(data)
        except (OSError, ValueError):
            pass
    return default_shifter_config()


def save_shifter_config(game_dir: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Atomically write normalized astren-shifter.json inside game_dir/config/."""
    normalized = normalize_shifter_config(data)
    path = config_path_for_game_dir(game_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="astren-shifter-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(normalized, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return normalized


def apply_shifter_preset(game_dir: Path, preset_name: str) -> dict[str, Any]:
    """Apply a built-in profile preset (pvp, bedwars, crystal, fps, survival, minimal) while keeping HUD positions."""
    key = str(preset_name or "").strip().lower()
    if key not in SHIFTER_PRESETS:
        raise ValueError(f"Unknown AstrenShifter preset: {preset_name}")
    cfg = load_shifter_config(game_dir)
    active_set = set(SHIFTER_PRESETS[key])
    cfg["active_profile"] = key
    for mid, mstate in cfg["modules"].items():
        mstate["enabled"] = mid in active_set
    return save_shifter_config(game_dir, cfg)


def reset_shifter_layout(game_dir: Path) -> dict[str, Any]:
    """Reset all HUD widget coordinates, anchors, backgrounds, and scales to Carbon Studio defaults."""
    cfg = load_shifter_config(game_dir)
    for m in SHIFTER_MODULES:
        mid = m["id"]
        if mid in cfg["modules"]:
            cfg["modules"][mid]["x"] = float(m["x"])
            cfg["modules"][mid]["y"] = float(m["y"])
            cfg["modules"][mid]["anchor"] = str(m["anchor"])
            cfg["modules"][mid]["scale"] = 1.0
            cfg["modules"][mid]["show_background"] = True
    return save_shifter_config(game_dir, cfg)


def export_shifter_profile(game_dir: Path) -> str:
    """Export current AstrenShifter profile as a clean, shareable JSON string."""
    cfg = load_shifter_config(game_dir)
    return json.dumps(cfg, indent=2)


def import_shifter_profile(game_dir: Path, json_text: str) -> dict[str, Any]:
    """Validate, sanitize, and save an imported AstrenShifter JSON profile."""
    raw = json.loads(str(json_text or ""))
    if not isinstance(raw, dict):
        raise ValueError("Imported profile must be a JSON object.")
    return save_shifter_config(game_dir, raw)


def get_shifter_catalog() -> dict[str, Any]:
    """Return full module metadata, typed settings schema, 6 presets, swatches, and Wave 1 matrix."""
    return {
        "version": SHIFTER_VERSION,
        "schema_version": SHIFTER_SCHEMA_VERSION,
        "modules": [dict(m) for m in SHIFTER_MODULES],
        "presets": {k: list(v) for k, v in SHIFTER_PRESETS.items()},
        "swatches": list(CARBON_ACCENT_SWATCHES),
        "wave1_loaders": ["fabric", "neoforge", "forge"],
        "wave1_range": "1.20.1–26.4",
    }


def _default_jar_search_dirs() -> list[Path]:
    root = Path(__file__).resolve().parent.parent
    return [
        root / "launcher" / "assets" / "shifter",
        root / "astren-shifter" / "build" / "libs",
    ]


def resolve_shifter_jar(
    mc_version: str,
    loader: str,
    search_dirs: list[Path] | None = None,
) -> Path | None:
    """Locate a compiled AstrenShifter JAR matching (mc_version, loader) if available."""
    ver = str(mc_version or "").strip().lower()
    ldr = str(loader or "").strip().lower()
    if not ver or not ldr or ldr == "vanilla":
        return None

    dirs = search_dirs if search_dirs is not None else _default_jar_search_dirs()
    candidates: list[Path] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for jar in sorted(d.glob(f"{SHIFTER_JAR_PREFIX}*.jar")):
            name = jar.name.lower()
            if "-sources" in name or "-dev" in name:
                continue
            candidates.append(jar)

    for jar in candidates:
        name = jar.name.lower()
        if ver in name and ldr in name:
            return jar

    vt = parse_mc_version_tuple(ver)
    if vt is not None:
        minor_tag = f"{vt[0]}.{vt[1]}"
        for jar in candidates:
            name = jar.name.lower()
            if minor_tag in name and ldr in name:
                return jar

    return None


def _remove_existing_shifter_jars(mods_dir: Path) -> list[str]:
    """Remove only astren-shifter-*.jar files from mods_dir; never touch user mods."""
    removed: list[str] = []
    if not mods_dir.is_dir():
        return removed
    for jar in list(mods_dir.glob(f"{SHIFTER_JAR_PREFIX}*.jar")):
        try:
            jar.unlink()
            removed.append(jar.name)
        except OSError:
            pass
    return removed



def _app_bundle_root() -> Path:
    """Return PyInstaller _MEIPASS root when frozen (AppImage/EXE/DMG), or repo root in dev mode."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def _find_javac_for_build(java_path: str | Path | None = None, minecraft_dir: Path | None = None) -> str | None:
    """Locate javac next to the active Java runtime, inside AstrenClient runtimes, or on PATH."""
    javac_name = "javac.exe" if os.name == "nt" else "javac"
    if java_path:
        jp = Path(java_path)
        sibling = jp.parent / javac_name
        if sibling.is_file():
            return str(sibling)

    search_roots: list[Path] = []
    if minecraft_dir:
        mc_p = Path(minecraft_dir)
        search_roots.extend([mc_p / "runtime", mc_p.parent / "java", mc_p.parent])
    if os.name == "nt":
        for env_k in ("JAVA_HOME", "JDK_HOME"):
            v = os.environ.get(env_k)
            if v:
                search_roots.append(Path(v))
        for env_k in ("ProgramFiles", "ProgramFiles(x86)"):
            v = os.environ.get(env_k)
            if v:
                pf = Path(v)
                for vendor in (
                    "Eclipse Adoptium",
                    "Java",
                    "Microsoft",
                    "Zulu",
                    "Amazon Corretto",
                    "BellSoft",
                    "Semeru",
                    "OpenJDK",
                ):
                    search_roots.append(pf / vendor)
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            search_roots.append(Path(local_app) / "Programs" / "Eclipse Adoptium")
        search_roots.extend([Path.home() / ".jdks", Path.home() / "scoop" / "apps"])
    elif sys.platform == "darwin":
        search_roots.append(Path("/Library/Java/JavaVirtualMachines"))
    else:
        search_roots.append(Path("/usr/lib/jvm"))

    for root in search_roots:
        if not root.is_dir():
            continue
        try:
            found = sorted(root.rglob(f"bin/{javac_name}"), reverse=True)
            if found:
                return str(found[0])
        except OSError:
            continue

    return shutil.which("javac")


def _source_fingerprint(source_files: list[Path], resources_dir: Path) -> str:
    h = hashlib.sha256()
    h.update(SHIFTER_VERSION.encode("utf-8"))
    for sf in sorted(source_files):
        h.update(sf.name.encode("utf-8"))
        h.update(sf.read_bytes())
    if resources_dir.is_dir():
        for rf in sorted(resources_dir.rglob("*")):
            if rf.is_file():
                h.update(rf.relative_to(resources_dir).as_posix().encode("utf-8"))
                h.update(rf.read_bytes())
    return h.hexdigest()[:16]


def auto_build_shifter_jar(
    mc_version: str,
    loader: str,
    game_dir: Path,
    minecraft_dir: Path | None,
    java_path: str | Path | None = None,
    cache_dir: Path | None = None,
    log_cb: Any = None,
) -> Path | None:
    """
    Automatically compile & cache AstrenShifter JAR on-demand from bundled sources
    inside the AppImage / EXE / DMG (~1.5s first launch, <1ms cached thereafter).
    Zero external downloads, zero terminal commands for the user.
    """
    ldr = str(loader or "").strip().lower()
    if ldr not in {"fabric", "quilt"} or not minecraft_dir:
        return None
    mc_root = Path(minecraft_dir)
    vjar = mc_root / "versions" / mc_version / f"{mc_version}.jar"
    if not vjar.is_file():
        return None

    bundle_root = _app_bundle_root()
    core_dir = bundle_root / "astren-shifter/core/src/main/java"
    res_dir = bundle_root / "astren-shifter/src/main/resources"
    vt = parse_mc_version_tuple(mc_version)
    is_nextgen = vt is not None and vt[0] >= 26
    adapter_dir = bundle_root / (
        "astren-shifter/src/main/java" if is_nextgen else "astren-shifter/versions/1.20-1.21/src/main/java"
    )
    if not core_dir.is_dir() or not adapter_dir.is_dir() or not res_dir.is_dir():
        return None

    sources = [p for p in core_dir.rglob("*.java")]
    sources.extend(
        p for p in adapter_dir.rglob("*.java")
        if p.name not in {"NeoForgeEntrypoint.java", "ForgeEntrypoint.java"}
    )
    if not sources:
        return None

    target_cache = Path(cache_dir) if cache_dir else (mc_root.parent / "shifter_cache")
    target_cache.mkdir(parents=True, exist_ok=True)
    out_jar = target_cache / f"{SHIFTER_JAR_PREFIX}{SHIFTER_VERSION}+{mc_version}-fabric.jar"
    sig_file = target_cache / f"{out_jar.name}.sha256"
    fingerprint = _source_fingerprint(sources, res_dir)

    if out_jar.is_file() and sig_file.is_file():
        try:
            if sig_file.read_text(encoding="utf-8").strip() == fingerprint:
                return out_jar
        except OSError:
            pass

    javac = _find_javac_for_build(java_path=java_path, minecraft_dir=mc_root)
    if not javac:
        if callable(log_cb):
            log_cb("AstrenShifter auto-build skipped: JDK javac not found in runtime.", "warn")
        return None

    mods_dir = Path(game_dir) / "mods"
    fapi_jars = sorted(mods_dir.glob("fabric-api*.jar")) if mods_dir.is_dir() else []
    if not fapi_jars:
        # Also scan sibling instances for a version-matching fabric-api jar first
        inst_root = mc_root.parent / "instances"
        if inst_root.is_dir():
            all_sibling = sorted(inst_root.glob("*/mods/fabric-api*.jar"))
            minor_tag = f"{vt[0]}.{vt[1]}" if vt is not None else ""
            exact = [j for j in all_sibling if mc_version in j.name]
            minor = [j for j in all_sibling if minor_tag and minor_tag in j.name]
            fapi_jars = exact or minor or all_sibling
    if not fapi_jars:
        if callable(log_cb):
            log_cb("AstrenShifter auto-build waiting for Fabric API in instance mods/.", "warn")
        return None

    if callable(log_cb):
        log_cb(f"Building AstrenShifter v{SHIFTER_VERSION} for MC {mc_version} (first-time local cache)...", "info")

    try:
        with tempfile.TemporaryDirectory(prefix="astren_shifter_build_") as tmp:
            tmp_p = Path(tmp)
            cp_dir = tmp_p / "cp"
            cls_dir = tmp_p / "classes"
            cp_dir.mkdir()
            cls_dir.mkdir()

            jars = [str(vjar)]
            libs_dir = mc_root / "libraries"
            if libs_dir.is_dir():
                jars.extend(str(p) for p in libs_dir.rglob("*.jar"))

            fapi = fapi_jars[0]
            jars.append(str(fapi))
            with zipfile.ZipFile(fapi) as zf:
                for name in zf.namelist():
                    if name.startswith("META-INF/jars/") and name.endswith(".jar"):
                        target = cp_dir / Path(name).name
                        target.write_bytes(zf.read(name))
                        jars.append(str(target))

            cp_str = os.pathsep.join(jars)
            if os.name == "nt" or len(cp_str) > 8192:
                # Windows CreateProcess has a 32,767-char command-line limit (WinError 206).
                # Use a javac @argfile with POSIX-normalized quoted paths so backslashes
                # are never treated as escape sequences by javac's argfile parser.
                def _q(val: str) -> str:
                    return '"' + val.replace("\\", "/").replace('"', '\\"') + '"'

                argfile = tmp_p / "javac_args.txt"
                arg_lines = [
                    "-encoding",
                    "UTF-8",
                    "-cp",
                    _q(cp_str),
                    "-d",
                    _q(str(cls_dir)),
                    *(_q(str(s)) for s in sources),
                ]
                argfile.write_text("\n".join(arg_lines) + "\n", encoding="utf-8")
                cmd = [javac, f"@{argfile}"]
            else:
                cmd = [
                    javac,
                    "-encoding", "UTF-8",
                    "-cp", os.pathsep.join(jars),
                    "-d", str(cls_dir),
                    *(str(s) for s in sources),
                ]
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW") else 0
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, creationflags=creationflags)
            if res.returncode != 0:
                if callable(log_cb):
                    err_line = [ln for ln in (res.stderr or res.stdout or "").strip().splitlines() if ln.strip()][:12]
                    log_cb(f"AstrenShifter auto-build failed for MC {mc_version}: {' | '.join(err_line)}", "warn")
                return None

            # Unique temp name + guaranteed cleanup: a failed/partial zip must never
            # be left behind in the cache dir, and two concurrent launches must never
            # write the same temp file (os.replace stays the atomic publish step).
            fd, tmp_name = tempfile.mkstemp(prefix=f".{out_jar.name}.", suffix=".tmp", dir=target_cache)
            os.close(fd)
            tmp_jar = Path(tmp_name)
            try:
                with zipfile.ZipFile(tmp_jar, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                    for cls in cls_dir.rglob("*.class"):
                        zout.write(cls, cls.relative_to(cls_dir).as_posix())
                    for rfile in res_dir.rglob("*"):
                        if not rfile.is_file():
                            continue
                        rel = rfile.relative_to(res_dir).as_posix()
                        if rel in ("fabric.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml"):
                            zout.writestr(rel, rfile.read_text(encoding="utf-8").replace("${version}", SHIFTER_VERSION))
                        else:
                            zout.write(rfile, rel)
                os.replace(tmp_jar, out_jar)
            finally:
                # No-op after a successful os.replace (the file has been moved).
                try:
                    tmp_jar.unlink(missing_ok=True)
                except OSError:
                    pass
            sig_file.write_text(fingerprint, encoding="utf-8")
            if callable(log_cb):
                log_cb(f"AstrenShifter built & cached cleanly: {out_jar.name}", "info")
            return out_jar
    except Exception as exc:
        if callable(log_cb):
            log_cb(f"AstrenShifter auto-build error: {exc}", "warn")
        return None



def _heal_stale_shifter_keybinds(game_dir: Path, mc_version: str) -> None:
    """Remove broken/unbound key_key.astren_shifter.* entries (all versions + MC 26.3+ SDL3)."""
    opts = game_dir / "options.txt"
    if not opts.is_file():
        return
    try:
        lines = opts.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return
    vt = parse_mc_version_tuple(mc_version)
    if vt is not None and vt >= (26, 3, 0):
        stale_tokens = ("key.keyboard.unknown", "scancode.344", "scancode.342", ".344", ".342")
    else:
        stale_tokens = ("key.keyboard.unknown",)
    kept = []
    changed = False
    for ln in lines:
        if ln.startswith("key_key.astren_shifter.") and any(tok in ln for tok in stale_tokens):
            changed = True
            continue
        kept.append(ln)
    if changed:
        try:
            opts.write_text("\n".join(kept) + "\n", encoding="utf-8")
        except OSError:
            pass

def sync_shifter_for_launch(
    game_dir: Path,
    mc_version: str,
    loader: str,
    enabled_override: bool | None = None,
    jar_search_dirs: list[Path] | None = None,
    minecraft_dir: Path | None = None,
    java_path: str | Path | None = None,
    cache_dir: Path | None = None,
    log_cb: Any = None,
) -> dict[str, Any]:
    """Prepare AstrenShifter config & mod JAR for a Minecraft launch."""
    game_path = Path(game_dir)
    mods_dir = game_path / "mods"
    support = get_shifter_support(mc_version, loader)
    cfg = load_shifter_config(game_path)
    is_enabled = bool(cfg["enabled"]) if enabled_override is None else bool(enabled_override)

    if not is_enabled:
        removed = _remove_existing_shifter_jars(mods_dir)
        return {
            "active": False,
            "enabled": False,
            "supported": support["supported"],
            "reason": "disabled_by_user",
            "removed_jars": removed,
            "jar_path": None,
            "config_path": str(config_path_for_game_dir(game_path)),
        }

    if not support["supported"]:
        removed = _remove_existing_shifter_jars(mods_dir)
        return {
            "active": False,
            "enabled": True,
            "supported": False,
            "reason": support["reason"],
            "message": support["message"],
            "removed_jars": removed,
            "jar_path": None,
            "config_path": str(config_path_for_game_dir(game_path)),
        }

    cfg_path = config_path_for_game_dir(game_path)
    if not cfg_path.is_file():
        save_shifter_config(game_path, cfg)
    _heal_stale_shifter_keybinds(game_path, mc_version)

    effective_dirs = list(jar_search_dirs) if jar_search_dirs is not None else None
    src_jar = resolve_shifter_jar(mc_version, loader, search_dirs=effective_dirs)
    if src_jar is None and minecraft_dir is not None:
        src_jar = auto_build_shifter_jar(
            mc_version=mc_version,
            loader=loader,
            game_dir=game_path,
            minecraft_dir=minecraft_dir,
            java_path=java_path,
            cache_dir=cache_dir,
            log_cb=log_cb,
        )
    if src_jar is None:
        ldr_lower = str(loader or "").strip().lower()
        jar_name = f"{SHIFTER_JAR_PREFIX}{SHIFTER_VERSION}+{mc_version}-{ldr_lower}.jar"
        if ldr_lower in {"forge", "neoforge"}:
            diag = (
                f"AstrenShifter auto-build only supports Fabric/Quilt. "
                f"Place a prebuilt {jar_name} in mods/ or switch to Fabric for automatic Shift GUI activation."
            )
        elif not _find_javac_for_build(java_path=java_path, minecraft_dir=minecraft_dir):
            diag = (
                f"JDK compiler (javac) not found — install a JDK (not JRE only) "
                f"or place {jar_name} in mods/ to activate Shift GUI."
            )
        else:
            diag = (
                f"Config synced; add matching Fabric API to mods/ or place {jar_name} to activate Shift GUI in-game."
            )
        return {
            "active": False,
            "enabled": True,
            "supported": True,
            "reason": "jar_not_bundled",
            "message": diag,
            "removed_jars": [],
            "jar_path": None,
            "config_path": str(cfg_path),
        }

    mods_dir.mkdir(parents=True, exist_ok=True)
    target_jar = mods_dir / src_jar.name
    removed: list[str] = []
    for existing in list(mods_dir.glob(f"{SHIFTER_JAR_PREFIX}*.jar")):
        if existing.name != src_jar.name:
            try:
                existing.unlink()
                removed.append(existing.name)
            except OSError:
                pass

    needs_copy = (
        not target_jar.is_file()
        or target_jar.stat().st_size != src_jar.stat().st_size
    )
    if needs_copy:
        shutil.copy2(src_jar, target_jar)

    return {
        "active": True,
        "enabled": True,
        "supported": True,
        "reason": "installed",
        "message": f"AstrenShifter {src_jar.name} synced for {loader} {mc_version}.",
        "removed_jars": removed,
        "jar_path": str(target_jar),
        "config_path": str(cfg_path),
    }
