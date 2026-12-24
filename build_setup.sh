#!/usr/bin/env bash
# ==============================================================================
# Astren Client v1.0 — System Installer Builder (Linux AppImage + Windows Setup EXE)
# Uses the same setup/compile/test pipeline as build.sh, then packages:
#   - dist/AstrenClient-Installer-<arch>.AppImage (installs Astren Client to system)
#   - dist/AstrenClient-Setup-1.0.0.exe      (NSIS Windows Setup Installer)
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

SKIP_SYSDEPS=0
SKIP_TESTS=0
BUILD_APPIMAGE=1
BUILD_EXE=1
CLEAN_BUILD=0

for arg in "$@"; do
  case "$arg" in
    --skip-sysdeps)  SKIP_SYSDEPS=1 ;;
    --skip-tests)    SKIP_TESTS=1 ;;
    --appimage-only) BUILD_EXE=0 ;;
    --exe-only)      BUILD_APPIMAGE=0 ;;
    --clean)         CLEAN_BUILD=1 ;;
    -h|--help)
      echo "Usage: bash build_setup.sh [--skip-sysdeps] [--skip-tests] [--appimage-only] [--exe-only] [--clean]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg"
      exit 1
      ;;
  esac
done

log()  { echo -e "\n\033[1;35m[Astren Setup Build]\033[0m $*"; }
warn() { echo -e "\033[1;33m[Astren Warn]\033[0m $*"; }
ok()   { echo -e "\033[1;32m[Astren OK]\033[0m $*"; }

# Ensure NSIS (makensis + Windows stubs) is available when building Windows Setup EXE
NEED_NSIS=0
if [ "$BUILD_EXE" -eq 1 ]; then
  if ! command -v makensis >/dev/null 2>&1; then
    NEED_NSIS=1
  elif [ -d /usr/share/nsis ] && [ ! -f /usr/share/nsis/Stubs/zlib-x86-unicode ] && [ ! -f /usr/share/nsis/Stubs/lzma-x86-unicode ]; then
    NEED_NSIS=1
  fi
fi

if [ "$SKIP_SYSDEPS" -eq 0 ] && [ "$NEED_NSIS" -eq 1 ]; then
  SUDO=""
  if [ "${EUID:-$(id -u)}" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  fi
  if command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y mingw32-nsis || $SUDO dnf install -y nsis || true
  elif command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get update -y && $SUDO apt-get install -y nsis || true
  elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -Sy --noconfirm --needed nsis || true
  elif command -v zypper >/dev/null 2>&1; then
    $SUDO zypper --non-interactive install nsis || true
  fi
fi

# 1. Run base setup, Rust/Cargo compile, tests, and core AppImage/EXE build via build.sh
BASE_FLAGS=()
[ "$SKIP_SYSDEPS" -eq 1 ] && BASE_FLAGS+=("--skip-sysdeps")
[ "$SKIP_TESTS" -eq 1 ] && BASE_FLAGS+=("--skip-tests")
[ "$BUILD_APPIMAGE" -eq 0 ] && BASE_FLAGS+=("--exe-only")
[ "$BUILD_EXE" -eq 0 ] && BASE_FLAGS+=("--appimage-only")
[ "$CLEAN_BUILD" -eq 1 ] && BASE_FLAGS+=("--clean")

log "Running core build pipeline (build.sh ${BASE_FLAGS[*]:-})..."
bash "$ROOT_DIR/build.sh" "${BASE_FLAGS[@]}"

# ------------------------------------------------------------------------------
# 2. Build Portable Linux Installer AppImage
# ------------------------------------------------------------------------------
if [ "$BUILD_APPIMAGE" -eq 1 ]; then
  ARCH="$(uname -m)"
  if [ "$ARCH" = "x86_64" ]; then
    APPIMAGETOOL_ARCH="x86_64"
  elif [ "$ARCH" = "aarch64" ] || [ "$ARCH" = "arm64" ]; then
    APPIMAGETOOL_ARCH="aarch64"
  else
    APPIMAGETOOL_ARCH="$ARCH"
  fi

  CORE_APPIMAGE="dist/AstrenClient-${APPIMAGETOOL_ARCH}.AppImage"
  if [ ! -f "$CORE_APPIMAGE" ]; then
    echo "Error: Core AppImage not found at $CORE_APPIMAGE"
    exit 1
  fi

  log "Assembling Linux Installer AppImage..."
  INST_DIR="build/AstrenClientInstaller.AppDir"
  rm -rf "$INST_DIR"
  mkdir -p "$INST_DIR/usr/share/astren-client" \
           "$INST_DIR/usr/share/icons/hicolor/256x256/apps" \
           "$INST_DIR/usr/share/applications"

  cp -f "$CORE_APPIMAGE" "$INST_DIR/usr/share/astren-client/AstrenClient.AppImage"
  chmod +x "$INST_DIR/usr/share/astren-client/AstrenClient.AppImage"
  cp -f ui/icons/astren-256.png "$INST_DIR/astren-client.png"
  cp -f ui/icons/astren-256.png "$INST_DIR/usr/share/icons/hicolor/256x256/apps/astren-client.png"

  cat > "$INST_DIR/astren-client-installer.desktop" << 'DESKTOP_EOF'
[Desktop Entry]
Name=Install Astren Client
Comment=Install Astren Client v1.0 onto your Linux desktop
Exec=astren-client-installer
Icon=astren-client
Type=Application
Categories=Utility;Game;
Terminal=true
DESKTOP_EOF
  cp -f "$INST_DIR/astren-client-installer.desktop" "$INST_DIR/usr/share/applications/astren-client-installer.desktop"

  cat > "$INST_DIR/AppRun" << 'APPRUN_EOF'
#!/usr/bin/env bash
set -euo pipefail
HERE="$(dirname "$(readlink -f "${0}")")"
PAYLOAD="$HERE/usr/share/astren-client/AstrenClient.AppImage"
ICON_SRC="$HERE/astren-client.png"

INSTALL_BASE="${XDG_DATA_HOME:-$HOME/.local/share}/AstrenClient"
INSTALLED_APP="$INSTALL_BASE/AstrenClient.AppImage"
BIN_LINK="$HOME/.local/bin/astren-client"
ICON_DST="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps/astren-client.png"
DESKTOP_DST="${XDG_DATA_HOME:-$HOME/.local/share}/applications/astren-client.desktop"

if [ "${1:-}" = "--uninstall" ]; then
  rm -f "$INSTALLED_APP" "$BIN_LINK" "$ICON_DST" "$DESKTOP_DST"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$(dirname "$DESKTOP_DST")" >/dev/null 2>&1 || true
  echo "Astren Client uninstalled from user system."
  exit 0
fi

mkdir -p "$INSTALL_BASE" "$HOME/.local/bin" "$(dirname "$ICON_DST")" "$(dirname "$DESKTOP_DST")"
cp -f "$PAYLOAD" "$INSTALLED_APP"
chmod +x "$INSTALLED_APP"
ln -sf "$INSTALLED_APP" "$BIN_LINK"
cp -f "$ICON_SRC" "$ICON_DST"

cat > "$DESKTOP_DST" << DESKTOP
[Desktop Entry]
Name=Astren Client
Comment=Astren Client v1.0 Minecraft Launcher
Exec="$INSTALLED_APP" %U
Icon=astren-client
Terminal=false
Type=Application
Categories=Game;
StartupWMClass=AstrenClient
DESKTOP

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$(dirname "$DESKTOP_DST")" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" >/dev/null 2>&1 || true

MSG="Astren Client v1.0 has been installed to:\n$INSTALLED_APP\n\nAdded to your Application Menu and $BIN_LINK"
if command -v zenity >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  if zenity --question --title="Astren Client Installer" --text="$MSG\n\nLaunch Astren Client now?" --width=420 2>/dev/null; then
    nohup "$INSTALLED_APP" >/dev/null 2>&1 &
  fi
elif command -v kdialog >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  if kdialog --yesno "$MSG\n\nLaunch Astren Client now?" --title "Astren Client Installer" 2>/dev/null; then
    nohup "$INSTALLED_APP" >/dev/null 2>&1 &
  fi
else
  echo -e "$MSG"
fi
APPRUN_EOF
  chmod +x "$INST_DIR/AppRun"

  CACHED_APPIMAGETOOL="${XDG_CACHE_HOME:-$HOME/.cache}/astren-client/tools/appimagetool-${APPIMAGETOOL_ARCH}.AppImage"
  APPIMAGETOOL_BIN="$(command -v appimagetool || true)"
  if [ -z "$APPIMAGETOOL_BIN" ] && [ -x "$HOME/.local/bin/appimagetool" ]; then
    APPIMAGETOOL_BIN="$HOME/.local/bin/appimagetool"
  elif [ -z "$APPIMAGETOOL_BIN" ] && [ -x "$CACHED_APPIMAGETOOL" ]; then
    APPIMAGETOOL_BIN="$CACHED_APPIMAGETOOL"
  elif [ -z "$APPIMAGETOOL_BIN" ]; then
    APPIMAGETOOL_BIN="build/appimagetool-${APPIMAGETOOL_ARCH}.AppImage"
  fi

  OUT_INSTALLER_APPIMAGE="dist/AstrenClient-Installer-${APPIMAGETOOL_ARCH}.AppImage"
  if ! ARCH="${APPIMAGETOOL_ARCH}" APPIMAGE_EXTRACT_AND_RUN=1 \
    "$APPIMAGETOOL_BIN" --comp zstd "$INST_DIR" "$OUT_INSTALLER_APPIMAGE" 2>/dev/null; then
    ARCH="${APPIMAGETOOL_ARCH}" APPIMAGE_EXTRACT_AND_RUN=1 \
      "$APPIMAGETOOL_BIN" "$INST_DIR" "$OUT_INSTALLER_APPIMAGE"
  fi
  chmod +x "$OUT_INSTALLER_APPIMAGE"
  ok "Built Linux System Installer AppImage: $OUT_INSTALLER_APPIMAGE"
fi

# ------------------------------------------------------------------------------
# 3. Build Windows Setup EXE Installer (NSIS)
# ------------------------------------------------------------------------------
if [ "$BUILD_EXE" -eq 1 ]; then
  if [ -f "dist/AstrenClient.exe" ] && command -v makensis >/dev/null 2>&1; then
    if [ -d /usr/share/nsis ] && [ ! -f /usr/share/nsis/Stubs/zlib-x86-unicode ] && [ ! -f /usr/share/nsis/Stubs/lzma-x86-unicode ]; then
      warn "NSIS stubs missing in /usr/share/nsis/Stubs (install 'mingw32-nsis' on Fedora, not just mingw-nsis-base)."
    else
      log "Compiling Windows Setup EXE via NSIS (makensis)..."
      makensis -V2 "installer/AstrenClientSetup.nsi"
      ok "Built Windows Setup EXE: dist/AstrenClient-Setup-1.0.0.exe"
    fi
  elif [ ! -f "dist/AstrenClient.exe" ]; then
    warn "dist/AstrenClient.exe not present yet (requires Wine + Windows Python or Windows)."
    warn "Once dist/AstrenClient.exe is built, run: makensis installer/AstrenClientSetup.nsi"
  else
    warn "makensis (NSIS) not installed; cannot compile dist/AstrenClient-Setup-1.0.0.exe on this host."
  fi
fi

log "Setup installer build complete! Artifacts in: $ROOT_DIR/dist/"
ls -lh "$ROOT_DIR/dist" 2>/dev/null || true
