#!/usr/bin/env bash
# ==============================================================================
# Astren Client v1.0 — Portable Linux AppImage Builder (x86_64 & aarch64)
# Produces: dist/AstrenClient-<arch>.AppImage
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

ARCH="$(uname -m)"
if [ "$ARCH" = "x86_64" ]; then
  APPIMAGETOOL_ARCH="x86_64"
elif [ "$ARCH" = "aarch64" ] || [ "$ARCH" = "arm64" ]; then
  APPIMAGETOOL_ARCH="aarch64"
else
  APPIMAGETOOL_ARCH="$ARCH"
fi

echo "🔨 Building Astren Client v1.0 Linux AppImage for ${APPIMAGETOOL_ARCH}..."

# 1. Ensure venv + PyInstaller using a Python that has PyGObject (`gi`) installed
PYTHON_BIN="python3"
if ! "$PYTHON_BIN" -c "import gi" >/dev/null 2>&1 && [ -x /usr/bin/python3 ] && /usr/bin/python3 -c "import gi" >/dev/null 2>&1; then
  PYTHON_BIN="/usr/bin/python3"
  echo "🐍 Switching to system Python ($PYTHON_BIN) so PyGObject (gi/GTK3/WebKit2) is bundled."
fi
if [ -f ".venv/bin/python" ] && ! .venv/bin/python -c "import gi" >/dev/null 2>&1 && "$PYTHON_BIN" -c "import gi" >/dev/null 2>&1; then
  rm -rf .venv
fi
if [ ! -f ".venv/bin/activate" ]; then
  rm -rf .venv
  "$PYTHON_BIN" -m venv --system-site-packages .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

REQ_HASH="$(sha256sum requirements.txt | awk '{print $1}')"
STAMP_FILE=".venv/.deps_stamp"
if [ ! -f "$STAMP_FILE" ] || [ "$(cat "$STAMP_FILE" 2>/dev/null || true)" != "$REQ_HASH" ] || ! python -m PyInstaller --version >/dev/null 2>&1; then
  pip install --prefer-binary "pyinstaller>=6.11,<7.0"
  pip install --prefer-binary --no-compile -r requirements.txt
  printf '%s' "$REQ_HASH" > "$STAMP_FILE"
fi

# 1.5 Build native Rust core unless already built by build.sh
if [ "${ASTREN_SKIP_RUST_BUILD:-0}" -ne 1 ]; then
  bash ./build_rust_core.sh || true
fi

# 2. Build standalone Linux binary via PyInstaller (incremental cache by default; pass --clean to wipe)
PYI_FLAGS=("--noconfirm" "--workpath" "build/pyi_linux")
if [ "${ASTREN_CLEAN_BUILD:-0}" -eq 1 ]; then
  PYI_FLAGS+=("--clean")
fi
PYTHONOPTIMIZE=2 pyinstaller "${PYI_FLAGS[@]}" AstrenClient.spec

# 3. Assemble AppDir
APPDIR="build/AstrenClient.AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$APPDIR/usr/share/applications"

cp -f dist/AstrenClient "$APPDIR/usr/bin/AstrenClient"
chmod +x "$APPDIR/usr/bin/AstrenClient"
command -v strip >/dev/null 2>&1 && strip --strip-unneeded "$APPDIR/usr/bin/AstrenClient" 2>/dev/null || true

cp -f ui/icons/astren-256.png "$APPDIR/astren-client.png"
cp -f ui/icons/astren-256.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/astren-client.png"
cp -f assets/astren-client.desktop "$APPDIR/astren-client.desktop"
cp -f assets/astren-client.desktop "$APPDIR/usr/share/applications/astren-client.desktop"

cat > "$APPDIR/AppRun" << 'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
# Safe WebKitGTK rendering on old Intel HD, AMD, and NVIDIA Linux systems
export WEBKIT_DISABLE_DMABUF_RENDERER="${WEBKIT_DISABLE_DMABUF_RENDERER:-1}"
export GDK_BACKEND="${GDK_BACKEND:-x11,wayland}"
exec "$HERE/usr/bin/AstrenClient" "$@"
EOF
chmod +x "$APPDIR/AppRun"

# 4. Obtain appimagetool once into a persistent cache path and reuse across all builds
TOOLS_CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/astren-client/tools"
CACHED_APPIMAGETOOL="${TOOLS_CACHE_DIR}/appimagetool-${APPIMAGETOOL_ARCH}.AppImage"
APPIMAGETOOL_BIN="$(command -v appimagetool || true)"
if [ -z "$APPIMAGETOOL_BIN" ] && [ -x "$HOME/.local/bin/appimagetool" ]; then
  APPIMAGETOOL_BIN="$HOME/.local/bin/appimagetool"
elif [ -z "$APPIMAGETOOL_BIN" ] && [ -x "$CACHED_APPIMAGETOOL" ]; then
  APPIMAGETOOL_BIN="$CACHED_APPIMAGETOOL"
  echo "♻️ Using cached appimagetool: ${APPIMAGETOOL_BIN}"
elif [ -z "$APPIMAGETOOL_BIN" ] && [ -x "build/appimagetool-${APPIMAGETOOL_ARCH}.AppImage" ]; then
  APPIMAGETOOL_BIN="build/appimagetool-${APPIMAGETOOL_ARCH}.AppImage"
fi
if [ -z "$APPIMAGETOOL_BIN" ]; then
  mkdir -p "$TOOLS_CACHE_DIR"
  APPIMAGETOOL_BIN="$CACHED_APPIMAGETOOL"
  echo "⬇️ Downloading appimagetool once to persistent cache: ${APPIMAGETOOL_BIN}..."
  curl -fSL \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${APPIMAGETOOL_ARCH}.AppImage" \
    -o "${APPIMAGETOOL_BIN}.tmp"
  if [ -n "${APPIMAGETOOL_SHA256:-}" ]; then
    echo "${APPIMAGETOOL_SHA256}  ${APPIMAGETOOL_BIN}.tmp" | sha256sum -c -
  fi
  if [ "$(head -c 4 "${APPIMAGETOOL_BIN}.tmp" | od -An -tx1 | tr -d ' \n')" != "7f454c46" ]; then
    rm -f "${APPIMAGETOOL_BIN}.tmp"
    echo "❌ Downloaded appimagetool is not a valid ELF binary." >&2
    exit 1
  fi
  mv -f "${APPIMAGETOOL_BIN}.tmp" "$APPIMAGETOOL_BIN"
  chmod +x "$APPIMAGETOOL_BIN"
  echo "✅ Cached appimagetool permanently at: ${APPIMAGETOOL_BIN}"
fi

# 5. Package AppImage with fast zstd compression (fallback to default if unsupported)
OUTPUT_APPIMAGE="dist/AstrenClient-${APPIMAGETOOL_ARCH}.AppImage"
if ! ARCH="${APPIMAGETOOL_ARCH}" APPIMAGE_EXTRACT_AND_RUN=1 \
  "$APPIMAGETOOL_BIN" --comp zstd "$APPDIR" "$OUTPUT_APPIMAGE" 2>/dev/null; then
  ARCH="${APPIMAGETOOL_ARCH}" APPIMAGE_EXTRACT_AND_RUN=1 \
    "$APPIMAGETOOL_BIN" "$APPDIR" "$OUTPUT_APPIMAGE"
fi

chmod +x "$OUTPUT_APPIMAGE"
echo "✅ Built portable Linux AppImage: ${OUTPUT_APPIMAGE}"
