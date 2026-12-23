"""Skin Studio for Astren Client: pixel-art Addons, starter skins, Mojang upload/capes, and Cracked packs/mods."""

from __future__ import annotations

import base64
import io
import json
import re
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from .apis import HTTP_SESSION, MODRINTH_API_URL
from .auth import AuthManager
from .config import SKINS_DIR, ConfigStore
from .validators import validate_english_name, validate_english_username

MOJANG_PROFILE_LOOKUP_URL = "https://api.mojang.com/users/profiles/minecraft/{username}"
MOJANG_SESSION_PROFILE_URL = "https://sessionserver.mojang.com/session/minecraft/profile/{uuid}"
MC_SERVICES_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"
MC_SERVICES_SKINS_URL = "https://api.minecraftservices.com/minecraft/profile/skins"
MC_SERVICES_SKIN_ACTIVE_URL = "https://api.minecraftservices.com/minecraft/profile/skins/active"
MC_SERVICES_CAPE_ACTIVE_URL = "https://api.minecraftservices.com/minecraft/profile/capes/active"
CUSTOM_SKIN_LOADER_PROJECT_ID = "idMHQ4n2"

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

SKIN_ADDONS: dict[str, dict[str, str]] = {
    "crown": {"name_en": "Royal Crown", "name_ar": "تاج ملكي"},
    "sunglasses": {"name_en": "Dark Shades", "name_ar": "نظارة شمسية"},
    "headset": {"name_en": "Gamer Headset", "name_ar": "سماعة قيمنق"},
    "visor": {"name_en": "Cyber Visor", "name_ar": "قناع نيون"},
    "scarf": {"name_en": "Crimson Scarf", "name_ar": "وشاح قرمزي"},
    "horns": {"name_en": "Shadow Horns", "name_ar": "قرون الظل"},
}

STARTER_PALETTES: list[tuple[str, str, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = [
    ("AstrenHero", "classic", (139, 92, 246), (24, 24, 32), (240, 198, 166)),
    ("ArcticPenguin", "slim", (6, 182, 212), (15, 23, 42), (242, 206, 178)),
    ("RoyalKnight", "classic", (139, 92, 246), (39, 39, 48), (224, 178, 146)),
    ("CrimsonAce", "classic", (239, 68, 68), (28, 25, 23), (245, 206, 178)),
]


def _validate_png_bytes(data: bytes) -> None:
    if not data.startswith(PNG_MAGIC) or len(data) < 24:
        raise ValueError("Invalid skin file: must be a valid PNG image.")


def _read_skin_data_uri(path: Path) -> str:
    if not path.exists():
        return ""
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _build_starter_skin_png(
    primary: tuple[int, int, int],
    secondary: tuple[int, int, int],
    skin_tone: tuple[int, int, int],
) -> bytes:
    """Generate a crisp 64x64 Minecraft player skin PNG."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    hair = (max(0, secondary[0] - 8), max(0, secondary[1] - 8), max(0, secondary[2] - 8), 255)
    face = (*skin_tone, 255)
    draw.rectangle((0, 0, 31, 15), fill=hair)
    draw.rectangle((8, 8, 15, 15), fill=face)
    draw.rectangle((8, 8, 15, 9), fill=hair)
    draw.point((9, 11), fill=(255, 255, 255, 255))
    draw.point((10, 11), fill=(*primary, 255))
    draw.point((13, 11), fill=(*primary, 255))
    draw.point((14, 11), fill=(255, 255, 255, 255))
    draw.rectangle((11, 13, 12, 13), fill=(180, 110, 95, 255))

    draw.rectangle((16, 16, 39, 31), fill=(*secondary, 255))
    draw.rectangle((20, 20, 27, 29), fill=(*secondary, 255))
    draw.rectangle((22, 22, 25, 25), fill=(*primary, 255))
    draw.rectangle((20, 30, 27, 31), fill=(*primary, 255))

    draw.rectangle((40, 16, 55, 31), fill=(*secondary, 255))
    draw.rectangle((44, 28, 47, 31), fill=face)
    draw.rectangle((32, 48, 47, 63), fill=(*secondary, 255))
    draw.rectangle((36, 60, 39, 63), fill=face)

    dark_pants = (max(0, secondary[0] - 12), max(0, secondary[1] - 12), max(0, secondary[2] - 12), 255)
    draw.rectangle((0, 16, 15, 31), fill=dark_pants)
    draw.rectangle((4, 29, 7, 31), fill=(*primary, 255))
    draw.rectangle((16, 48, 31, 63), fill=dark_pants)
    draw.rectangle((20, 61, 23, 63), fill=(*primary, 255))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _draw_addon_overlay(addon_id: str) -> Any:
    """Create a 64x64 transparent overlay PNG targeting Minecraft's 2nd skin layer."""
    from PIL import Image, ImageDraw

    ov = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    if addon_id == "crown":
        gold = (250, 204, 21, 255)
        trim = (217, 119, 6, 255)
        gem = (239, 68, 68, 255)
        for x0 in (32, 40, 48, 56):
            d.rectangle((x0, 8, x0 + 7, 9), fill=gold)
            d.point((x0 + 1, 7), fill=gold)
            d.point((x0 + 4, 7), fill=gold)
            d.point((x0 + 6, 7), fill=gold)
            d.line((x0, 9, x0 + 7, 9), fill=trim)
        d.point((43, 8), fill=gem)
        d.point((44, 8), fill=gem)
    elif addon_id == "sunglasses":
        frame = (15, 15, 20, 255)
        lens = (30, 41, 59, 240)
        glint = (56, 189, 248, 255)
        d.rectangle((40, 11, 47, 11), fill=frame)
        d.rectangle((41, 11, 42, 12), fill=lens)
        d.rectangle((45, 11, 46, 12), fill=lens)
        d.point((41, 11), fill=glint)
        d.point((45, 11), fill=glint)
        d.line((32, 11, 39, 11), fill=frame)
        d.line((48, 11, 55, 11), fill=frame)
    elif addon_id == "headset":
        band = (39, 39, 42, 255)
        glow = (139, 92, 246, 255)
        d.line((35, 8, 35, 13), fill=band)
        d.line((51, 8, 51, 13), fill=band)
        d.rectangle((34, 10, 37, 13), fill=band)
        d.rectangle((35, 11, 36, 12), fill=glow)
        d.rectangle((50, 10, 53, 13), fill=band)
        d.rectangle((51, 11, 52, 12), fill=glow)
        d.line((40, 0, 47, 0), fill=band)
    elif addon_id == "visor":
        neon = (6, 182, 212, 235)
        edge = (14, 116, 144, 255)
        d.rectangle((40, 10, 47, 12), fill=neon)
        d.line((40, 10, 47, 10), fill=edge)
        d.line((32, 11, 39, 11), fill=edge)
        d.line((48, 11, 55, 11), fill=edge)
    elif addon_id == "scarf":
        red = (220, 38, 38, 255)
        dark_red = (153, 27, 27, 255)
        d.rectangle((20, 36, 27, 38), fill=red)
        d.rectangle((23, 38, 25, 43), fill=red)
        d.line((20, 38, 27, 38), fill=dark_red)
        d.rectangle((32, 36, 39, 38), fill=red)
    elif addon_id == "horns":
        horn = (185, 28, 28, 255)
        tip = (248, 113, 113, 255)
        d.rectangle((40, 8, 41, 10), fill=horn)
        d.point((40, 8), fill=tip)
        d.rectangle((46, 8, 47, 10), fill=horn)
        d.point((47, 8), fill=tip)
    else:
        raise ValueError(f"Unknown skin addon: {addon_id}")
    return ov


def _ensure_64x64(img: Any) -> Any:
    from PIL import Image

    rgba = img.convert("RGBA")
    if rgba.size == (64, 64):
        return rgba
    if rgba.size == (64, 32):
        canvas = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        canvas.paste(rgba, (0, 0))
        return canvas
    return rgba.resize((64, 64), Image.Resampling.NEAREST)


class SkinManager:
    """Manages local skin library, starter skins, Skin Addons, Mojang uploads/capes, and Cracked packs/mods."""

    def __init__(self, config: ConfigStore, auth: AuthManager, skins_dir: Path = SKINS_DIR) -> None:
        self._config = config
        self._auth = auth
        self._skins_dir = skins_dir
        self._uri_cache: dict[str, tuple[int, str]] = {}
        self._skins_dir.mkdir(parents=True, exist_ok=True)
        self._seed_starter_skins_if_empty()

    def _get_cached_data_uri(self, path: Path) -> str:
        key = str(path)
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            self._uri_cache.pop(key, None)
            return ""
        cached = self._uri_cache.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
        uri = _read_skin_data_uri(path)
        self._uri_cache[key] = (mtime, uri)
        return uri

    def _seed_starter_skins_if_empty(self) -> None:
        items = self._config.get("skins.items", [])
        if items:
            return
        for name, model, pri, sec, tone in STARTER_PALETTES:
            raw = _build_starter_skin_png(pri, sec, tone)
            self._save_skin_bytes(raw, name, model=model, source="starter")

    def list_skins(self) -> list[dict[str, Any]]:
        items = self._config.get("skins.items", [])
        valid: list[dict[str, Any]] = []
        dirty = False
        for item in items:
            p = Path(item.get("path", ""))
            if not p.exists() and p.name:
                relocated = self._skins_dir / p.name
                if relocated.exists():
                    item["path"] = str(relocated)
                    p = relocated
                    dirty = True
            uri = self._get_cached_data_uri(p)
            if uri:
                enriched = dict(item)
                enriched["data_uri"] = uri
                valid.append(enriched)
            else:
                dirty = True

        if not valid:
            self._config.set("skins.items", [])
            self._config.set("skins.selected_skin_id", None)
            self._seed_starter_skins_if_empty()
            items = self._config.get("skins.items", [])
            for item in items:
                p = Path(item.get("path", ""))
                uri = self._get_cached_data_uri(p)
                if uri:
                    enriched = dict(item)
                    enriched["data_uri"] = uri
                    valid.append(enriched)
            return valid

        if dirty:
            cleaned = [{k: v for k, v in s.items() if k != "data_uri"} for s in valid]
            self._config.set("skins.items", cleaned)
            sel = self._config.get("skins.selected_skin_id")
            if not any(s.get("id") == sel for s in valid):
                self._config.set("skins.selected_skin_id", valid[0]["id"])
        return valid

    def get_state(self) -> dict[str, Any]:
        return {
            "items": self.list_skins(),
            "selected_skin_id": self._config.get("skins.selected_skin_id"),
            "apply_offline_pack": bool(self._config.get("skins.apply_offline_pack", True)),
            "skins_dir": str(self._skins_dir),
            "addons": SKIN_ADDONS,
        }

    def select_skin(self, skin_id: str) -> dict[str, Any]:
        items = self._config.get("skins.items", [])
        target = next((s for s in items if s.get("id") == skin_id), None)
        if not target:
            raise ValueError("Skin not found.")
        self._config.set("skins.selected_skin_id", skin_id)

        acc = self._auth.get_active_account()
        if acc:
            accounts = self._config.get("accounts", [])
            for a in accounts:
                if a.get("id") == acc.get("id"):
                    a["skin_id"] = skin_id
            self._config.set("accounts", accounts)
        return self.get_state()

    def set_skin_model(self, skin_id: str, model: str) -> dict[str, Any]:
        variant = "slim" if model == "slim" else "classic"
        items = self._config.get("skins.items", [])
        for item in items:
            if item.get("id") == skin_id:
                item["model"] = variant
        self._config.set("skins.items", items)
        return self.get_state()

    def delete_skin(self, skin_id: str) -> dict[str, Any]:
        items = self._config.get("skins.items", [])
        target = next((s for s in items if s.get("id") == skin_id), None)
        remaining = [s for s in items if s.get("id") != skin_id]
        self._config.set("skins.items", remaining)
        if self._config.get("skins.selected_skin_id") == skin_id:
            self._config.set("skins.selected_skin_id", remaining[0]["id"] if remaining else None)
        if target and target.get("path"):
            try:
                Path(target["path"]).unlink(missing_ok=True)
            except OSError:
                pass
        return self.get_state()

    def _save_skin_bytes(
        self,
        data: bytes,
        name: str,
        model: str = "classic",
        source: str = "local",
    ) -> dict[str, Any]:
        _validate_png_bytes(data)
        skin_id = uuid.uuid4().hex[:12]
        raw_name = (name or "").strip()
        try:
            clean_name = validate_english_name(raw_name, label="Skin name")
        except ValueError:
            clean_name = f"Skin_{skin_id[:6]}"

        dest = self._skins_dir / f"{skin_id}.png"
        dest.write_bytes(data)

        entry = {
            "id": skin_id,
            "name": clean_name,
            "model": "slim" if model == "slim" else "classic",
            "source": source,
            "path": str(dest),
            "created_at": int(time.time()),
        }
        items = self._config.get("skins.items", [])
        items.insert(0, entry)
        self._config.set("skins.items", items)
        self._config.set("skins.selected_skin_id", skin_id)
        return self.select_skin(skin_id)

    def apply_addon_to_skin(self, skin_id: str | None, addon_id: str) -> dict[str, Any]:
        """Composite a built-in Skin Addon (crown, sunglasses, headset, visor, scarf, horns) onto a skin."""
        from PIL import Image

        sid = skin_id or self._config.get("skins.selected_skin_id")
        items = self._config.get("skins.items", [])
        skin = next((s for s in items if s.get("id") == sid), None)
        if not skin or not Path(skin.get("path", "")).exists():
            raise ValueError("Select a base skin first.")

        base_img = _ensure_64x64(Image.open(skin["path"]))
        overlay = _draw_addon_overlay(addon_id)
        merged = Image.alpha_composite(base_img, overlay)

        buf = io.BytesIO()
        merged.save(buf, format="PNG")
        base_label = re.sub(r"[^A-Za-z0-9_-]", "", skin["name"])[:18] or "Skin"
        new_name = f"{base_label}_{addon_id}"[:30]
        return self._save_skin_bytes(buf.getvalue(), new_name, model=skin.get("model", "classic"), source="addon")

    def import_from_file(self, file_path: str, model: str = "classic") -> dict[str, Any]:
        src = Path(file_path)
        if not src.exists():
            raise ValueError("Selected PNG file does not exist.")
        return self._save_skin_bytes(src.read_bytes(), src.stem, model=model, source="file")

    def import_from_base64(self, name: str, b64_data: str, model: str = "classic") -> dict[str, Any]:
        payload = b64_data.split(",", 1)[1] if "," in b64_data else b64_data
        raw = base64.b64decode(payload)
        clean_name = Path(name).stem if name else "ImportedSkin"
        return self._save_skin_bytes(raw, clean_name, model=model, source="upload")

    def import_from_url(self, url: str, name: str = "", model: str = "classic") -> dict[str, Any]:
        clean_url = url.strip()
        if not clean_url.startswith(("http://", "https://")):
            raise ValueError("Skin URL must start with http:// or https://")
        resp = HTTP_SESSION.get(clean_url, timeout=20)
        resp.raise_for_status()
        inferred_name = name.strip() or Path(clean_url.split("?")[0]).stem or "UrlSkin"
        return self._save_skin_bytes(resp.content, inferred_name, model=model, source="url")

    def import_from_username(self, username: str) -> dict[str, Any]:
        """Fetch an official Minecraft player's skin via Mojang API."""
        clean = validate_english_username(username)

        r1 = HTTP_SESSION.get(MOJANG_PROFILE_LOOKUP_URL.format(username=clean), timeout=15)
        if r1.status_code in (404, 204):
            raise ValueError(f"Player '{clean}' not found on Mojang.")
        r1.raise_for_status()
        prof = r1.json()
        player_uuid = prof["id"]
        canonical_name = prof.get("name", clean)

        r2 = HTTP_SESSION.get(MOJANG_SESSION_PROFILE_URL.format(uuid=player_uuid), timeout=15)
        r2.raise_for_status()
        props = r2.json().get("properties", [])
        tex_prop = next((p for p in props if p.get("name") == "textures"), None)
        if not tex_prop:
            raise ValueError("No skin texture found on this Mojang profile.")

        tex_json = json.loads(base64.b64decode(tex_prop["value"]).decode("utf-8"))
        skin_info = tex_json.get("textures", {}).get("SKIN", {})
        skin_url = skin_info.get("url")
        if not skin_url:
            raise ValueError("This player is using a default skin.")
        model = skin_info.get("metadata", {}).get("model", "classic")

        img_resp = HTTP_SESSION.get(skin_url, timeout=20)
        img_resp.raise_for_status()
        return self._save_skin_bytes(img_resp.content, canonical_name, model=model, source="mojang")

    def sync_active_official_skin(self) -> dict[str, Any]:
        """Import the active Official Microsoft account's live Mojang skin into the library."""
        acc = self._auth.get_active_account()
        if not acc or acc.get("type") != "official":
            raise ValueError("Switch to an Official Microsoft account first.")
        return self.import_from_username(acc["username"])

    def apply_skin_to_active_account(self, skin_id: str | None = None) -> dict[str, Any]:
        """Upload skin to Microsoft/Mojang if Official, or bind + prepare resource pack if Cracked."""
        sid = skin_id or self._config.get("skins.selected_skin_id")
        items = self._config.get("skins.items", [])
        skin = next((s for s in items if s.get("id") == sid), None)
        if not skin:
            raise ValueError("Select a skin first.")

        self.select_skin(skin["id"])
        acc = self._auth.get_active_account()
        if not acc:
            return {"mode": "library", "message": "Skin selected in library."}

        if acc.get("type") == "official":
            creds = self._auth.get_launch_credentials()
            skin_path = Path(skin["path"])
            with open(skin_path, "rb") as fh:
                resp = HTTP_SESSION.post(
                    MC_SERVICES_SKINS_URL,
                    headers={"Authorization": f"Bearer {creds['token']}"},
                    files={"file": ("skin.png", fh, "image/png")},
                    data={"variant": skin.get("model", "classic")},
                    timeout=25,
                )
            if not resp.ok:
                raise RuntimeError(f"Mojang Skin Upload failed ({resp.status_code}): {resp.text}")
            return {"mode": "official", "message": f"Uploaded '{skin['name']}' to Official account {creds['username']} ✓"}

        return {
            "mode": "cracked",
            "message": f"Bound '{skin['name']}' to Cracked account '{acc['username']}' (auto-enabled in-game) ✓",
        }

    def reset_official_skin(self) -> dict[str, Any]:
        acc = self._auth.get_active_account()
        if not acc or acc.get("type") != "official":
            raise ValueError("Resetting Mojang skin requires an active Official Microsoft account.")
        creds = self._auth.get_launch_credentials()
        resp = HTTP_SESSION.delete(
            MC_SERVICES_SKIN_ACTIVE_URL,
            headers={"Authorization": f"Bearer {creds['token']}"},
            timeout=20,
        )
        if not resp.ok:
            raise RuntimeError(f"Failed to reset skin ({resp.status_code}): {resp.text}")
        return {"ok": True, "message": "Official skin reset to default."}

    def get_official_capes(self) -> list[dict[str, Any]]:
        acc = self._auth.get_active_account()
        if not acc or acc.get("type") != "official":
            return []
        creds = self._auth.get_launch_credentials()
        resp = HTTP_SESSION.get(
            MC_SERVICES_PROFILE_URL,
            headers={"Authorization": f"Bearer {creds['token']}"},
            timeout=15,
        )
        if not resp.ok:
            return []
        return resp.json().get("capes", [])

    def set_official_cape(self, cape_id: str = "") -> dict[str, Any]:
        acc = self._auth.get_active_account()
        if not acc or acc.get("type") != "official":
            raise ValueError("Cape selection requires an Official Microsoft account.")
        creds = self._auth.get_launch_credentials()
        headers = {"Authorization": f"Bearer {creds['token']}"}
        if cape_id:
            resp = HTTP_SESSION.put(MC_SERVICES_CAPE_ACTIVE_URL, headers=headers, json={"capeId": cape_id}, timeout=15)
        else:
            resp = HTTP_SESSION.delete(MC_SERVICES_CAPE_ACTIVE_URL, headers=headers, timeout=15)
        if not resp.ok:
            raise RuntimeError(f"Cape update failed ({resp.status_code}): {resp.text}")
        return {"ok": True}

    def _activate_pack_in_options(self, game_dir: Path, pack_entry: str = "file/ObsidianOfflineSkin.zip") -> None:
        options_path = game_dir / "options.txt"
        lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines() if options_path.exists() else []
        found = False
        new_lines = []
        for line in lines:
            if line.startswith("resourcePacks:"):
                found = True
                raw_val = line.split(":", 1)[1].strip()
                try:
                    packs = json.loads(raw_val)
                    if not isinstance(packs, list):
                        packs = ["vanilla"]
                except Exception:
                    packs = ["vanilla"]
                if "vanilla" not in packs:
                    packs.insert(0, "vanilla")
                if pack_entry not in packs:
                    packs.append(pack_entry)
                new_lines.append(f"resourcePacks:{json.dumps(packs)}")
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f'resourcePacks:{json.dumps(["vanilla", pack_entry])}')
        options_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    def sync_offline_resource_pack(self, game_dir: Path) -> None:
        """Create & auto-enable ObsidianOfflineSkin.zip + CustomSkinLoader local skin for Cracked accounts."""
        if not self._config.get("skins.apply_offline_pack", True):
            return
        acc = self._auth.get_active_account()
        if not acc or acc.get("type") != "cracked":
            return

        skin_id = acc.get("skin_id") or self._config.get("skins.selected_skin_id")
        if not skin_id:
            return
        items = self._config.get("skins.items", [])
        skin = next((s for s in items if s.get("id") == skin_id), None)
        if not skin or not Path(skin.get("path", "")).exists():
            return

        raw_bytes = Path(skin["path"]).read_bytes()
        try:
            from PIL import Image

            with Image.open(io.BytesIO(raw_bytes)) as im:
                if im.size != (64, 64):
                    fixed = _ensure_64x64(im)
                    buf = io.BytesIO()
                    fixed.save(buf, format="PNG")
                    skin_bytes = buf.getvalue()
                else:
                    skin_bytes = raw_bytes
        except Exception:
            skin_bytes = raw_bytes

        rp_dir = game_dir / "resourcepacks"
        rp_dir.mkdir(parents=True, exist_ok=True)
        pack_zip = rp_dir / "ObsidianOfflineSkin.zip"

        mcmeta = {
            "pack": {
                "pack_format": 46,
                "supported_formats": [1, 999],
                "min_format": 1,
                "max_format": 999,
                "description": f"Astren Client Skin ({skin['name']})",
            }
        }
        default_names = ("steve", "alex", "ari", "efe", "kai", "makena", "noor", "sunny", "zuri")
        tex_paths = [
            f"assets/minecraft/textures/entity/player/{arm}/{name}.png"
            for arm in ("wide", "slim")
            for name in default_names
        ]
        tex_paths.extend(
            (
                "assets/minecraft/textures/entity/steve.png",
                "assets/minecraft/textures/entity/alex.png",
            )
        )
        with zipfile.ZipFile(pack_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("pack.mcmeta", json.dumps(mcmeta, indent=2))
            for tex_name in tex_paths:
                zf.writestr(tex_name, skin_bytes)

        self._activate_pack_in_options(game_dir)

        csl_dir = game_dir / "CustomSkinLoader"
        local_skins = csl_dir / "LocalSkin" / "skins"
        local_skins.mkdir(parents=True, exist_ok=True)
        (local_skins / f"{acc['username']}.png").write_bytes(skin_bytes)
        if acc.get("uuid"):
            (local_skins / f"{acc['uuid']}.png").write_bytes(skin_bytes)
            (local_skins / f"{acc['uuid'].replace('-', '')}.png").write_bytes(skin_bytes)
        csl_cfg = csl_dir / "CustomSkinLoader.json"
        if not csl_cfg.exists():
            csl_cfg.write_text(
                json.dumps(
                    {
                        "enable": True,
                        "loadlist": [
                            {"name": "LocalSkin", "type": "LocalSkin", "root": "LocalSkin/"},
                            {"name": "Mojang", "type": "MojangAPI"},
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

    def install_customskinloader_addon(self, game_dir: Path, mc_version: str, loader: str) -> dict[str, Any]:
        """Download CustomSkinLoader mod from Modrinth into the active instance mods/ folder."""
        loader_clean = (loader or "fabric").lower()
        if loader_clean == "vanilla":
            raise ValueError("CustomSkinLoader mod addon requires a mod loader (Fabric, Forge, NeoForge, or Quilt).")

        params = {
            "loaders": json.dumps([loader_clean]),
            "game_versions": json.dumps([mc_version]),
        }
        resp = HTTP_SESSION.get(
            f"{MODRINTH_API_URL}/project/{CUSTOM_SKIN_LOADER_PROJECT_ID}/version",
            params=params,
            timeout=20,
        )
        resp.raise_for_status()
        versions = resp.json()
        if not versions:
            raise ValueError(f"No CustomSkinLoader build found for MC {mc_version} ({loader_clean}).")

        files = versions[0].get("files", [])
        primary = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not primary or not primary.get("url"):
            raise RuntimeError("CustomSkinLoader download file missing.")

        mods_dir = game_dir / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        dest = mods_dir / primary.get("filename", "CustomSkinLoader.jar")
        with HTTP_SESSION.get(primary["url"], stream=True, timeout=45) as dl:
            dl.raise_for_status()
            with open(dest, "wb") as fh:
                for chunk in dl.iter_content(chunk_size=1024 * 64):
                    if chunk:
                        fh.write(chunk)

        self.sync_offline_resource_pack(game_dir)
        return {"filename": dest.name, "path": str(dest), "mc_version": mc_version, "loader": loader_clean}
