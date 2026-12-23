#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HOME/.cargo/bin:$PATH"

OUT_BIN="$ROOT_DIR/bin/astren-core"
STAMP_FILE="$ROOT_DIR/bin/.rust_build_stamp"
HASH_CMD="sha256sum"; command -v sha256sum >/dev/null 2>&1 || HASH_CMD="shasum -a 256"
SRC_HASH="$($HASH_CMD "$ROOT_DIR/rust_core/Cargo.toml" "$ROOT_DIR"/rust_core/src/*.rs 2>/dev/null | $HASH_CMD | awk '{print $1}')"

if [ -x "$OUT_BIN" ] && [ -f "$STAMP_FILE" ] && [ "$(cat "$STAMP_FILE" 2>/dev/null || true)" = "$SRC_HASH" ] && [ "${ASTREN_CLEAN_BUILD:-0}" -ne 1 ]; then
  echo "[Astren Rust] Native astren-core is up-to-date (cached)."
  exit 0
fi

if ! command -v cargo >/dev/null 2>&1; then
  echo "[Astren Rust] Cargo not found — auto-installing minimal Rust toolchain via rustup..."
  curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable --no-modify-path
  export PATH="$HOME/.cargo/bin:$PATH"
fi

if ! command -v cargo >/dev/null 2>&1; then
  echo "[Astren Rust] Warning: Cargo still unavailable; falling back to Python Turbo Engine."
  exit 0
fi

JOBS="$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)"
export CARGO_INCREMENTAL=1
if command -v sccache >/dev/null 2>&1; then
  export RUSTC_WRAPPER=sccache
fi

echo "[Astren Rust] Building native 41-command modular Rust core (astren-core, -j ${JOBS})..."
(cd "$ROOT_DIR/rust_core" && LOCK_FLAG=()
[ -f "Cargo.lock" ] && LOCK_FLAG=("--locked")
echo "ℹ️ Toolchain: $(rustc --version 2>/dev/null || echo unknown)"
cargo build --release "${LOCK_FLAG[@]}" -j "$JOBS")
mkdir -p "$ROOT_DIR/bin"
cp "$ROOT_DIR/rust_core/target/release/astren-core" "$OUT_BIN"
chmod +x "$OUT_BIN"
command -v strip >/dev/null 2>&1 && strip --strip-all "$OUT_BIN" 2>/dev/null || true
printf '%s' "$SRC_HASH" > "$STAMP_FILE"
echo "[Astren Rust] Native Rust core ready: $OUT_BIN"
