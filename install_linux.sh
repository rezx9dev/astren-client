#!/usr/bin/env bash
# ==============================================================================
# Astren Client v2 — One-Command Linux Installer (Ubuntu/Debian/Fedora/Arch)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "🐧 Installing Astren Client dependencies for Linux..."

if command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y python3 python3-venv python3-pip python3-gi python3-gi-cairo \
    gir1.2-gtk-3.0 gir1.2-webkit2-4.1 || \
  sudo apt-get install -y python3 python3-venv python3-pip python3-gi python3-gi-cairo \
    gir1.2-gtk-3.0 gir1.2-webkit2-4.0
  sudo apt-get install -y gamemode || true
elif command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y python3 python3-pip python3-gobject gtk3 webkit2gtk4.1 gamemode || \
  sudo dnf install -y python3 python3-pip python3-gobject gtk3 webkit2gtk4.0
elif command -v pacman >/dev/null 2>&1; then
  sudo pacman -Sy --needed --noconfirm python python-pip python-gobject gtk3 webkit2gtk-4.1 gamemode || \
  sudo pacman -Sy --needed --noconfirm python python-pip python-gobject gtk3 webkit2gtk
elif command -v zypper >/dev/null 2>&1; then
  sudo zypper install -y python3 python3-pip python3-gobject typelib-1_0-WebKit2-4_1 gamemode || true
fi

# Create virtualenv inheriting system GI/GTK bindings for lightweight native WebKitGTK
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Register desktop menu shortcut
mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp -f ui/icons/astren-256.png "$HOME/.local/share/icons/hicolor/256x256/apps/astren-client.png"
python3 - "$SCRIPT_DIR" << 'PYEOF'
import sys
from pathlib import Path
script_dir = sys.argv[1]
tpl = Path("assets/astren-client.desktop").read_text(encoding="utf-8")
out = tpl.replace("Exec=AstrenClient", f'Exec="{script_dir}/run_linux.sh"')
Path.home().joinpath(".local/share/applications/astren-client.desktop").write_text(out, encoding="utf-8")
PYEOF
chmod +x START-HERE.sh run_linux.sh build_appimage.sh

echo "✅ Astren Client is ready! Launch anytime with: ./run_linux.sh"
echo "📦 To build a portable .AppImage: ./build_appimage.sh"

# Optional native Rust accelerator build when cargo is installed
if command -v cargo >/dev/null 2>&1 && [ -f "./build_rust_core.sh" ]; then
  bash ./build_rust_core.sh || true
fi
