#!/usr/bin/env bash
# ==============================================================================
# Astren Client v1.0 — All-in-One Fast Setup, Compile, Test & Package Script
# 1. Installs system dependencies (Fedora/Debian/Ubuntu/Arch/openSUSE)
# 2. Installs & configures Rust + Cargo (+ Windows GNU target)
# 3. Sets up cached Python .venv + requirements + PyInstaller
# 4. Runs Rust tests & compiles native Rust core (astren-core & .exe)
# 5. Runs dev.py doctor & all unit/JS/CSS/shell tests
# 6. Builds smaller portable Linux AppImage & Windows EXE (native/WSL/Wine)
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
      echo "Usage: bash build.sh [--skip-sysdeps] [--skip-tests] [--appimage-only] [--exe-only] [--clean]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg"
      exit 1
      ;;
  esac
done

export ASTREN_CLEAN_BUILD="$CLEAN_BUILD"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-$(nproc 2>/dev/null || echo 4)}"

log()  { echo -e "\n\033[1;35m[Astren Build]\033[0m $*"; }
warn() { echo -e "\033[1;33m[Astren Warn]\033[0m $*"; }
ok()   { echo -e "\033[1;32m[Astren OK]\033[0m $*"; }

# ------------------------------------------------------------------------------
# 1. Install System Dependencies
# ------------------------------------------------------------------------------
install_system_deps() {
  if [ "$SKIP_SYSDEPS" -eq 1 ]; then
    warn "Skipping system package installation (--skip-sysdeps)."
    return 0
  fi

  local SUDO=""
  if [ "${EUID:-$(id -u)}" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  fi

  if command -v dnf >/dev/null 2>&1; then
    local DNF_PKGS=(
      curl gcc gcc-c++ make pkg-config python3 python3-pip python3-devel
      python3-gobject python3-pillow libjpeg-turbo-devel zlib-devel gtk3 webkit2gtk4.1 nodejs file fuse fuse-libs
    )
    if [ "$BUILD_EXE" -eq 1 ]; then
      DNF_PKGS+=(mingw64-gcc mingw32-nsis wine rust-std-static-x86_64-pc-windows-gnu)
    fi
    if rpm -q "${DNF_PKGS[@]}" >/dev/null 2>&1; then
      ok "System dependencies already installed (skipping dnf)."
    else
      log "Installing system dependencies via dnf (Fedora/RHEL)..."
      $SUDO dnf install -y "${DNF_PKGS[@]}" || true
    fi
  elif command -v apt-get >/dev/null 2>&1; then
    log "Installing system dependencies via apt-get (Debian/Ubuntu)..."
    local EXTRA_PKGS=()
    if [ "$BUILD_EXE" -eq 1 ]; then
      EXTRA_PKGS+=(mingw-w64 nsis wine wine64)
    fi
    $SUDO apt-get update -y
    $SUDO apt-get install -y \
      curl build-essential pkg-config python3 python3-venv python3-pip python3-dev \
      python3-gi python3-pil libjpeg-dev zlib1g-dev gir1.2-gtk-3.0 gir1.2-webkit2-4.1 nodejs file libfuse2 \
      "${EXTRA_PKGS[@]}" || true
  elif command -v pacman >/dev/null 2>&1; then
    log "Installing system dependencies via pacman (Arch)..."
    local EXTRA_PKGS=()
    if [ "$BUILD_EXE" -eq 1 ]; then
      EXTRA_PKGS+=(mingw-w64-gcc nsis wine)
    fi
    $SUDO pacman -Sy --noconfirm --needed \
      curl base-devel pkgconf python python-pip python-gobject python-pillow libjpeg-turbo zlib gtk3 webkit2gtk-4.1 \
      nodejs file fuse2 "${EXTRA_PKGS[@]}" || true
  elif command -v zypper >/dev/null 2>&1; then
    log "Installing system dependencies via zypper (openSUSE)..."
    local EXTRA_PKGS=()
    if [ "$BUILD_EXE" -eq 1 ]; then
      EXTRA_PKGS+=(mingw64-cross-gcc nsis wine)
    fi
    $SUDO zypper --non-interactive install \
      curl gcc gcc-c++ make pkg-config python3 python3-pip python3-gobject python3-Pillow libjpeg8-devel zlib-devel \
      gtk3 webkit2gtk3 nodejs file libfuse2 "${EXTRA_PKGS[@]}" || true
  else
    warn "No supported Linux package manager detected; assuming dependencies are installed."
  fi
}

# ------------------------------------------------------------------------------
# 2. Setup Rust & Cargo Toolchain
# ------------------------------------------------------------------------------
setup_rust() {
  export PATH="$HOME/.cargo/bin:$PATH"
  if ! command -v cargo >/dev/null 2>&1 || ! command -v rustc >/dev/null 2>&1; then
    log "Installing Rust & Cargo via rustup..."
    curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable --no-modify-path
    export PATH="$HOME/.cargo/bin:$PATH"
  fi
  ok "Rust toolchain: $(rustc --version) | $(cargo --version)"

  if [ "$BUILD_EXE" -eq 1 ] && command -v rustup >/dev/null 2>&1; then
    rustup target add x86_64-pc-windows-gnu >/dev/null 2>&1 || true
  fi
}

# ------------------------------------------------------------------------------
# 3. Setup Python Virtual Environment & Dependencies (Cached)
# ------------------------------------------------------------------------------
setup_python() {
  log "Setting up Python virtual environment (.venv)..."
  if [ ! -f ".venv/bin/activate" ]; then
    rm -rf .venv
    python3 -m venv --system-site-packages .venv
  fi
  # shellcheck disable=SC1091
  source .venv/bin/activate
  local REQ_HASH STAMP_FILE
  REQ_HASH="$(sha256sum requirements.txt | awk '{print $1}')"
  STAMP_FILE=".venv/.deps_stamp"
  if [ "$CLEAN_BUILD" -eq 1 ] || [ ! -f "$STAMP_FILE" ] || [ "$(cat "$STAMP_FILE" 2>/dev/null || true)" != "$REQ_HASH" ] || ! python -m PyInstaller --version >/dev/null 2>&1; then
    python -m pip install --disable-pip-version-check --no-warn-script-location --prefer-binary -r requirements.txt pyinstaller
    printf '%s' "$REQ_HASH" > "$STAMP_FILE"
  else
    ok "Python dependencies cached (requirements.txt unchanged)."
  fi
  ok "Python ready: $(python --version)"
}

# ------------------------------------------------------------------------------
# 4. Compile Native Rust Core (Linux + Windows EXE)
# ------------------------------------------------------------------------------
has_windows_rust_target() {
  local LIBDIR
  LIBDIR="$(rustc --print target-libdir --target x86_64-pc-windows-gnu 2>/dev/null || true)"
  [ -n "$LIBDIR" ] && compgen -G "$LIBDIR/libstd-*.rlib" >/dev/null 2>&1
}

compile_rust() {
  mkdir -p "$ROOT_DIR/bin"

  log "Compiling astren-core (release) for Linux..."
  (cd "$ROOT_DIR/rust_core" && cargo build --release)

  if [ "$SKIP_TESTS" -eq 0 ]; then
    local RUST_HASH RUST_STAMP
    RUST_HASH="$(sha256sum "$ROOT_DIR/rust_core/src/main.rs" "$ROOT_DIR/rust_core/Cargo.toml" | sha256sum | awk '{print $1}')"
    RUST_STAMP="$ROOT_DIR/rust_core/.rust_test_stamp"
    if [ "$CLEAN_BUILD" -eq 1 ] || [ ! -f "$RUST_STAMP" ] || [ "$(cat "$RUST_STAMP" 2>/dev/null || true)" != "$RUST_HASH" ]; then
      log "Running native Rust unit tests (cargo test --release)..."
      (cd "$ROOT_DIR/rust_core" && cargo test --release)
      printf '%s' "$RUST_HASH" > "$RUST_STAMP"
    else
      ok "Rust tests cached (rust_core unchanged)."
    fi
  fi
  cp -f "$ROOT_DIR/rust_core/target/release/astren-core" "$ROOT_DIR/bin/astren-core"
  chmod +x "$ROOT_DIR/bin/astren-core"
  ok "Built Linux Rust core: $ROOT_DIR/bin/astren-core"

  if [ "$BUILD_EXE" -eq 1 ] && command -v x86_64-w64-mingw32-gcc >/dev/null 2>&1; then
    if has_windows_rust_target; then
      log "Cross-compiling astren-core.exe for Windows (x86_64-pc-windows-gnu)..."
      (cd "$ROOT_DIR/rust_core" && CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc \
        cargo build --release --target x86_64-pc-windows-gnu)
      cp -f "$ROOT_DIR/rust_core/target/x86_64-pc-windows-gnu/release/astren-core.exe" "$ROOT_DIR/bin/astren-core.exe"
      ok "Built Windows Rust core: $ROOT_DIR/bin/astren-core.exe"
    else
      warn "Windows Rust stdlib (x86_64-pc-windows-gnu) not installed; skipping astren-core.exe cross-compile."
      warn "On Fedora install: sudo dnf install -y rust-std-static-x86_64-pc-windows-gnu (or use rustup)."
    fi
  fi
}

# ------------------------------------------------------------------------------
# 5. Run Full Diagnostics & Test Suite
# ------------------------------------------------------------------------------
run_tests() {
  if [ "$SKIP_TESTS" -eq 1 ]; then
    warn "Skipping test suite (--skip-tests)."
    return 0
  fi
  log "Running developer doctor & full test suite..."
  python dev.py doctor
  python dev.py test
  ok "All tests and lint checks passed!"
}

# ------------------------------------------------------------------------------
# 6. Build Linux AppImage
# ------------------------------------------------------------------------------
package_appimage() {
  if [ "$BUILD_APPIMAGE" -ne 1 ]; then
    return 0
  fi
  log "Building portable Linux AppImage..."
  ASTREN_SKIP_RUST_BUILD=1 bash "$ROOT_DIR/build_appimage.sh"
}

# ------------------------------------------------------------------------------
# 7. Build Windows EXE (Native Windows / WSL / Linux Wine Auto-Bootstrap)
# ------------------------------------------------------------------------------
package_exe() {
  if [ "$BUILD_EXE" -ne 1 ]; then
    return 0
  fi

  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
      log "Building Windows executable via build_exe.ps1..."
      powershell.exe -ExecutionPolicy Bypass -File "$ROOT_DIR/build_exe.ps1"
      return 0
      ;;
  esac

  if grep -qi microsoft /proc/version 2>/dev/null && command -v powershell.exe >/dev/null 2>&1; then
    log "WSL detected — invoking Windows PowerShell to build AstrenClient.exe..."
    local WIN_ROOT
    WIN_ROOT="$(wslpath -w "$ROOT_DIR")"
    powershell.exe -ExecutionPolicy Bypass -Command "Set-Location '$WIN_ROOT'; & '.\build_exe.ps1'"
    return 0
  fi

  if command -v wine >/dev/null 2>&1; then
    export WINEPREFIX="$ROOT_DIR/.wine-win64"
    export WINEDEBUG="-all"
    export WINEDLLOVERRIDES="mscoree,mshtml="

    if ! wine python --version >/dev/null 2>&1; then
      local WIN_PY_VER="3.12.8"
      local WIN_PY_EXE="$ROOT_DIR/build/python-${WIN_PY_VER}-amd64.exe"
      mkdir -p "$ROOT_DIR/build"
      if [ ! -f "$WIN_PY_EXE" ]; then
        log "Downloading Windows Python ${WIN_PY_VER} (x64) for Wine..."
        curl -fL "https://www.python.org/ftp/python/${WIN_PY_VER}/python-${WIN_PY_VER}-amd64.exe" -o "$WIN_PY_EXE"
      fi
      log "Bootstrapping isolated Wine prefix (.wine-win64) & installing Windows Python ${WIN_PY_VER}..."
      wineboot --init >/dev/null 2>&1 || true
      wine "$WIN_PY_EXE" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0
      command -v wineserver >/dev/null 2>&1 && wineserver -w || true
    fi

    if wine python --version >/dev/null 2>&1; then
      local REQ_HASH WIN_STAMP PYI_FLAGS
      REQ_HASH="$(sha256sum requirements.txt | awk '{print $1}')"
      WIN_STAMP="$WINEPREFIX/.deps_stamp"
      if [ "$CLEAN_BUILD" -eq 1 ] || [ ! -f "$WIN_STAMP" ] || [ "$(cat "$WIN_STAMP" 2>/dev/null || true)" != "$REQ_HASH" ]; then
        wine python -m pip install --disable-pip-version-check --no-warn-script-location --prefer-binary -r requirements.txt pyinstaller
        printf '%s' "$REQ_HASH" > "$WIN_STAMP"
      fi
      PYI_FLAGS=("--noconfirm" "--workpath" "build/pyi_win")
      [ "$CLEAN_BUILD" -eq 1 ] && PYI_FLAGS+=("--clean")
      log "Building Windows executable via Wine + PyInstaller ($(wine python --version | tr -d '\r'))..."
      wine python -m PyInstaller "${PYI_FLAGS[@]}" AstrenClient.spec
      if [ -f "$ROOT_DIR/dist/AstrenClient.exe" ]; then
        ok "Built Windows executable: $ROOT_DIR/dist/AstrenClient.exe"
        return 0
      fi
    fi
  fi

  warn "Wine is not installed or Windows Python setup failed; cannot build dist/AstrenClient.exe on Linux."
  warn "Install Wine (e.g. 'sudo dnf install -y wine') and re-run without --skip-sysdeps."
}

# ------------------------------------------------------------------------------
# Main Pipeline
# ------------------------------------------------------------------------------
install_system_deps
setup_rust
setup_python
compile_rust
run_tests
package_appimage
package_exe

log "Build pipeline finished! Artifacts in: $ROOT_DIR/dist/"
ls -lh "$ROOT_DIR/dist" 2>/dev/null || true
