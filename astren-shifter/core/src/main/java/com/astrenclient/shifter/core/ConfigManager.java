package com.astrenclient.shifter.core;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Dependency-free, atomic JSON persistence for config/astren-shifter.json.
 * Serializes & loads top-level Carbon Studio config, all 45 modules, HUD coordinates,
 * and typed per-module settings atomically.
 */
public final class ConfigManager {
    private static final Pattern STR_FIELD = Pattern.compile("\"([a-zA-Z0-9_]+)\"\\s*:\\s*\"([^\"]*)\"");
    private static final Pattern NUM_FIELD = Pattern.compile("\"([a-zA-Z0-9_]+)\"\\s*:\\s*(-?\\d+(?:\\.\\d+)?)");
    private static final Pattern BOOL_FIELD = Pattern.compile("\"([a-zA-Z0-9_]+)\"\\s*:\\s*(true|false)");

    private final Path configPath;

    public ConfigManager(Path configPath) {
        this.configPath = configPath;
    }

    public Path path() {
        return configPath;
    }

    public ShifterConfig load() {
        ShifterConfig cfg = new ShifterConfig();
        if (!Files.isRegularFile(configPath)) {
            return cfg;
        }
        try {
            String raw = Files.readString(configPath, StandardCharsets.UTF_8);
            parseTopLevel(raw, cfg);
            parseModules(raw, cfg.registry);
        } catch (IOException ignored) {}
        return cfg;
    }

    public void save(ShifterConfig cfg) throws IOException {
        Path parent = configPath.toAbsolutePath().getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        String json = serialize(cfg);
        Path tmp = Files.createTempFile(parent, "astren-shifter-", ".tmp");
        try {
            Files.writeString(tmp, json, StandardCharsets.UTF_8);
            try {
                Files.move(tmp, configPath, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, configPath, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }

    public static String serialize(ShifterConfig cfg) {
        StringBuilder sb = new StringBuilder(8192);
        sb.append("{\n");
        sb.append("  \"schema_version\": ").append(cfg.schemaVersion).append(",\n");
        sb.append("  \"enabled\": ").append(cfg.enabled).append(",\n");
        sb.append("  \"menu_key\": \"").append(escape(cfg.menuKey)).append("\",\n");
        sb.append("  \"zoom_key\": \"").append(escape(cfg.zoomKey)).append("\",\n");
        sb.append("  \"active_profile\": \"").append(escape(cfg.activeProfile)).append("\",\n");
        sb.append("  \"accent_color\": \"").append(escape(cfg.accentHex)).append("\",\n");
        sb.append(String.format(Locale.ROOT, "  \"bg_opacity\": %.2f,\n", cfg.bgOpacity));
        sb.append("  \"show_border\": ").append(cfg.showBorder).append(",\n");
        sb.append("  \"snap_grid\": ").append(cfg.snapGrid).append(",\n");
        sb.append("  \"grid_size\": ").append(cfg.gridSize).append(",\n");
        sb.append("  \"hide_in_f3\": ").append(cfg.hideInF3).append(",\n");
        sb.append(String.format(Locale.ROOT, "  \"zoom_fov\": %.1f,\n", cfg.zoomFov));
        sb.append("  \"modules\": {\n");
        int idx = 0;
        int total = cfg.registry.all().size();
        for (ShifterModule m : cfg.registry.all()) {
            idx++;
            sb.append("    \"").append(escape(m.id)).append("\": {");
            sb.append("\"enabled\": ").append(m.enabled).append(", ");
            sb.append(String.format(Locale.ROOT, "\"x\": %.4f, \"y\": %.4f, ", m.x, m.y));
            sb.append("\"anchor\": \"").append(escape(m.anchor.id())).append("\", ");
            sb.append(String.format(Locale.ROOT, "\"scale\": %.2f, ", HudLayoutEngine.clampScale(m.scale)));
            sb.append("\"show_background\": ").append(m.showBackground);
            if (!m.settings().isEmpty()) {
                sb.append(", \"settings\": {");
                int sIdx = 0;
                int sTotal = m.settings().size();
                for (ModuleSetting s : m.settings()) {
                    sIdx++;
                    sb.append("\"").append(escape(s.key)).append("\": ");
                    switch (s.kind) {
                        case TOGGLE -> sb.append(s.asBool());
                        case SLIDER -> sb.append(String.format(Locale.ROOT, "%.3f", s.asDouble()));
                        case CHOICE, KEYBIND -> sb.append("\"").append(escape(s.asString())).append("\"");
                    }
                    if (sIdx < sTotal) sb.append(", ");
                }
                sb.append("}");
            }
            sb.append("}");
            if (idx < total) sb.append(",");
            sb.append("\n");
        }
        sb.append("  }\n");
        sb.append("}\n");
        return sb.toString();
    }

    private static void parseTopLevel(String raw, ShifterConfig cfg) {
        int modIdx = raw.indexOf("\"modules\"");
        String header = modIdx > 0 ? raw.substring(0, modIdx) : raw;

        Matcher ms = STR_FIELD.matcher(header);
        while (ms.find()) {
            switch (ms.group(1)) {
                case "menu_key" -> cfg.menuKey = ms.group(2);
                case "zoom_key" -> cfg.zoomKey = ms.group(2);
                case "active_profile" -> cfg.activeProfile = ms.group(2);
                case "accent_color" -> cfg.accentHex = ms.group(2);
            }
        }
        Matcher mb = BOOL_FIELD.matcher(header);
        while (mb.find()) {
            boolean val = Boolean.parseBoolean(mb.group(2));
            switch (mb.group(1)) {
                case "enabled" -> cfg.enabled = val;
                case "show_border" -> cfg.showBorder = val;
                case "snap_grid" -> cfg.snapGrid = val;
                case "hide_in_f3" -> cfg.hideInF3 = val;
            }
        }
        Matcher mn = NUM_FIELD.matcher(header);
        while (mn.find()) {
            double val = Double.parseDouble(mn.group(2));
            switch (mn.group(1)) {
                case "bg_opacity" -> cfg.bgOpacity = (float) Math.max(0.15, Math.min(1.0, val));
                case "grid_size" -> cfg.gridSize = Math.max(1, Math.min(32, (int) Math.round(val)));
                case "zoom_fov" -> cfg.zoomFov = (float) Math.max(10.0, Math.min(60.0, val));
            }
        }
    }

    private static String extractBracedBlock(String text, int openBraceIdx) {
        int depth = 0;
        boolean inString = false;
        boolean escaped = false;
        for (int i = openBraceIdx; i < text.length(); i++) {
            char c = text.charAt(i);
            if (inString) {
                if (escaped) {
                    escaped = false;
                } else if (c == '\\') {
                    escaped = true;
                } else if (c == '"') {
                    inString = false;
                }
                continue;
            }
            if (c == '"') {
                inString = true;
            } else if (c == '{') {
                depth++;
            } else if (c == '}') {
                depth--;
                if (depth == 0) return text.substring(openBraceIdx + 1, i);
            }
        }
        return "";
    }

    private static void parseModules(String raw, ModuleRegistry registry) {
        int modIdx = raw.indexOf("\"modules\"");
        if (modIdx < 0) return;
        String body = raw.substring(modIdx);
        for (ShifterModule m : registry.all()) {
            String keyToken = "\"" + m.id + "\"";
            int keyPos = body.indexOf(keyToken);
            if (keyPos < 0) continue;
            int bracePos = body.indexOf('{', keyPos + keyToken.length());
            if (bracePos < 0) continue;
            String block = extractBracedBlock(body, bracePos);
            int settingsPos = block.indexOf("\"settings\"");
            String mainPart = settingsPos >= 0 ? block.substring(0, settingsPos) : block;

            Matcher mb = BOOL_FIELD.matcher(mainPart);
            while (mb.find()) {
                boolean val = Boolean.parseBoolean(mb.group(2));
                if ("enabled".equals(mb.group(1))) m.enabled = val;
                else if ("show_background".equals(mb.group(1))) m.showBackground = val;
            }
            Matcher mn = NUM_FIELD.matcher(mainPart);
            while (mn.find()) {
                double val = Double.parseDouble(mn.group(2));
                switch (mn.group(1)) {
                    case "x" -> m.x = Math.max(0.0, Math.min(1.0, val));
                    case "y" -> m.y = Math.max(0.0, Math.min(1.0, val));
                    case "scale" -> m.scale = HudLayoutEngine.clampScale((float) val);
                }
            }
            Matcher ms = STR_FIELD.matcher(mainPart);
            while (ms.find()) {
                if ("anchor".equals(ms.group(1))) m.anchor = HudAnchor.fromId(ms.group(2));
            }

            if (settingsPos >= 0) {
                int sBrace = block.indexOf('{', settingsPos);
                if (sBrace >= 0) {
                    String sBlock = extractBracedBlock(block, sBrace);
                    Matcher sb = BOOL_FIELD.matcher(sBlock);
                    while (sb.find()) {
                        ModuleSetting s = m.setting(sb.group(1));
                        if (s != null) s.setBool(Boolean.parseBoolean(sb.group(2)));
                    }
                    Matcher sn = NUM_FIELD.matcher(sBlock);
                    while (sn.find()) {
                        ModuleSetting s = m.setting(sn.group(1));
                        if (s != null) s.setDouble(Double.parseDouble(sn.group(2)));
                    }
                    Matcher ss = STR_FIELD.matcher(sBlock);
                    while (ss.find()) {
                        ModuleSetting s = m.setting(ss.group(1));
                        if (s != null) s.setString(ss.group(2));
                    }
                }
            }
        }
    }

    private static String escape(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t");
    }
}
