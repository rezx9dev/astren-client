#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "[Astren macOS Build] ERROR: This script must be run on macOS (MacBook / Mac)." >&2
  exit 1
fi

ARCH="$(uname -m)"
UNIVERSAL=0
if [[ "${1:-}" == "--universal" ]]; then
  UNIVERSAL=1
  ARCH="universal2"
fi
VERSION="1.0.0"
APP_NAME="AstrenClient.app"
DMG_NAME="AstrenClient-${VERSION}-macOS-${ARCH}.dmg"

echo "[Astren macOS Build] Building Astren Client v${VERSION} for macOS (${ARCH})..."

# 1. Verify Xcode CLI tools, Python 3, and Rust
if ! xcode-select -p >/dev/null 2>&1; then
  echo "[Astren macOS Build] Xcode Command Line Tools missing. Installing..."
  xcode-select --install || true
  echo "[Astren macOS Build] Re-run ./build_macos.sh after Xcode CLI Tools finish installing."
  exit 1
fi

PYTHON_BIN="$(command -v python3 || true)"
if [[ -z "$PYTHON_BIN" ]]; then
  echo "[Astren macOS Build] ERROR: python3 not found. Install via Homebrew: brew install python" >&2
  exit 1
fi

if ! command -v cargo >/dev/null 2>&1; then
  if [[ -f "$HOME/.cargo/env" ]]; then
    # shellcheck disable=SC1091
    source "$HOME/.cargo/env"
  fi
fi
if ! command -v cargo >/dev/null 2>&1; then
  echo "[Astren macOS Build] Installing Rust toolchain via rustup..."
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
  # shellcheck disable=SC1091
  source "$HOME/.cargo/env"
fi

# 2. Python virtual environment + dependencies (including macOS WKWebView PyObjC)
echo "[Astren macOS Build] Setting up Python virtual environment (.venv)..."
if [[ ! -d ".venv" ]]; then
  "$PYTHON_BIN" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
if [[ ! -f ".venv/.deps_stamp" || "requirements.txt" -nt ".venv/.deps_stamp" || "${ASTREN_CLEAN_BUILD:-0}" == "1" ]]; then
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt "pyinstaller>=6.11,<7.0"
  touch .venv/.deps_stamp
else
  echo "[Astren macOS Build] Python dependencies up-to-date (cached)."
fi

# 3. Generate macOS .icns icon from PNG if missing (strict Apple .iconset filenames)
SRC_ICON="assets/astren/astren-512.png"
if [[ ! -f "$SRC_ICON" ]]; then
  SRC_ICON="ui/icons/astren-256.png"
fi
if [[ ! -f "ui/icons/astren.icns" && -f "$SRC_ICON" ]] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  echo "[Astren macOS Build] Generating ui/icons/astren.icns..."
  ICONSET_DIR="build/astren.iconset"
  rm -rf "$ICONSET_DIR"
  mkdir -p "$ICONSET_DIR"
  for sz in 16 32 128 256 512; do
    sips -z "$sz" "$sz" "$SRC_ICON" --out "${ICONSET_DIR}/icon_${sz}x${sz}.png" >/dev/null
    sz2=$((sz * 2))
    sips -z "$sz2" "$sz2" "$SRC_ICON" --out "${ICONSET_DIR}/icon_${sz}x${sz}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET_DIR" -o ui/icons/astren.icns
  rm -rf "$ICONSET_DIR"
fi

# 4. Build native Rust core (bin/astren-core)
echo "[Astren macOS Build] Compiling astren-core (release) for macOS (${ARCH})..."
mkdir -p bin
if [[ "$UNIVERSAL" -eq 1 ]] && command -v lipo >/dev/null 2>&1; then
  rustup target add aarch64-apple-darwin x86_64-apple-darwin >/dev/null 2>&1 || true
  (cd rust_core && cargo build --release --target aarch64-apple-darwin && cargo build --release --target x86_64-apple-darwin && cargo test --quiet)
  lipo -create rust_core/target/aarch64-apple-darwin/release/astren-core rust_core/target/x86_64-apple-darwin/release/astren-core -output bin/astren-core
else
  (cd rust_core && cargo build --release && cargo test --quiet)
  cp -f rust_core/target/release/astren-core bin/astren-core
fi
chmod +x bin/astren-core

# 5. Run developer doctor & full test suite
echo "[Astren macOS Build] Running developer doctor & test suite..."
python dev.py doctor
python dev.py test

# 6. Build AstrenClient.app via PyInstaller
echo "[Astren macOS Build] Packaging ${APP_NAME}..."
rm -rf "dist/${APP_NAME}" "dist/AstrenClient"
if [[ "$UNIVERSAL" -eq 1 ]]; then
  export ASTREN_TARGET_ARCH="universal2"
else
  unset ASTREN_TARGET_ARCH || true
fi
PYTHONOPTIMIZE=2 python -m PyInstaller --noconfirm --workpath build/pyi_macos AstrenClient.spec

if [[ ! -d "dist/${APP_NAME}" ]]; then
  echo "[Astren macOS Build] ERROR: dist/${APP_NAME} was not created." >&2
  exit 1
fi

# 7. Ad-hoc sign .app bundle inside-out (required on Apple Silicon macOS for --strict)
echo "[Astren macOS Build] Ad-hoc signing ${APP_NAME}..."
xattr -cr "dist/${APP_NAME}" 2>/dev/null || true
find "dist/${APP_NAME}" -name "astren-core" -type f -exec chmod +x {} + 2>/dev/null || true
find "dist/${APP_NAME}" -type f \( -name "*.so" -o -name "*.dylib" -o -name "astren-core" \) -print0 | while IFS= read -r -d '' bin; do
  codesign --force --sign - "$bin" 2>/dev/null || true
done
find "dist/${APP_NAME}/Contents/Frameworks" -maxdepth 2 -type d -name "*.framework" -print0 2>/dev/null | while IFS= read -r -d '' fw; do
  codesign --force --sign - "$fw" 2>/dev/null || true
done
codesign --force --sign - "dist/${APP_NAME}/Contents/MacOS/AstrenClient"
codesign --force --sign - "dist/${APP_NAME}"
codesign --verify --deep --strict "dist/${APP_NAME}" 

# 8. Build drag-to-Applications DMG
echo "[Astren macOS Build] Creating ${DMG_NAME}..."
DMG_STAGE="build/dmg_stage"
rm -rf "$DMG_STAGE" "dist/${DMG_NAME}"
mkdir -p "$DMG_STAGE"
cp -R "dist/${APP_NAME}" "$DMG_STAGE/"
ln -s /Applications "$DMG_STAGE/Applications"
hdiutil create -volname "Astren Client" -srcfolder "$DMG_STAGE" -ov -format UDZO -imagekey zlib-level=9 "dist/${DMG_NAME}"
rm -rf "$DMG_STAGE"

shasum -a 256 "dist/${DMG_NAME}" > "dist/${DMG_NAME}.sha256"

echo ""
echo "[Astren macOS Build] SUCCESS!"
echo "  App Bundle : dist/${APP_NAME}"
echo "  Installer  : dist/${DMG_NAME}"
echo "  SHA-256    : $(cat "dist/${DMG_NAME}.sha256")"
echo "  Note       : If macOS Gatekeeper warns on first open, run: xattr -cr /Applications/AstrenClient.app"
