#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

# Silence Intel Haswell Vulkan / libva iHD & hybrid_drv_video warnings
export LIBVA_MESSAGING_LEVEL="${LIBVA_MESSAGING_LEVEL:-0}"
export MESA_LOG_LEVEL="${MESA_LOG_LEVEL:-error}"
export WEBKIT_DISABLE_DMABUF_RENDERER="${WEBKIT_DISABLE_DMABUF_RENDERER:-1}"
export mesa_glthread="${mesa_glthread:-true}"
export vblank_mode="${vblank_mode:-0}"

if [ -z "${LIBVA_DRIVER_NAME:-}" ]; then
  # Only select legacy i965 VA-API driver on older Intel GPUs (not modern Intel iHD, AMD, or NVIDIA)
  has_ihd=0
  for drv in /usr/lib64/dri/iHD_drv_video.so /usr/lib/x86_64-linux-gnu/dri/iHD_drv_video.so /usr/lib/dri/iHD_drv_video.so; do
    if [ -f "$drv" ]; then has_ihd=1; break; fi
  done
  is_legacy_intel=0
  if command -v lspci >/dev/null 2>&1 && lspci 2>/dev/null | grep -qiE "Intel.*(Haswell|Broadwell|Ivy Bridge|Sandy Bridge|HD Graphics [2345][0-9]{3})"; then
    is_legacy_intel=1
  fi
  if [ "$is_legacy_intel" -eq 1 ] || [ "$has_ihd" -eq 0 ]; then
    for drv in /usr/lib64/dri/i965_drv_video.so /usr/lib/x86_64-linux-gnu/dri/i965_drv_video.so /usr/lib/dri/i965_drv_video.so; do
      if [ -f "$drv" ]; then
        export LIBVA_DRIVER_NAME="i965"
        break
      fi
    done
  fi
fi

if [ ! -d ".venv" ]; then
  echo "[Astren] Creating the Python environment..."
  python3 -m venv .venv --system-site-packages 2>/dev/null || python3 -m venv .venv
fi
if [ ! -x ".venv/bin/python" ]; then
  echo "[Astren] The .venv environment is incomplete. Rename or remove .venv, then run again." >&2
  exit 1
fi
# A previous installation may have been interrupted: check on every startup.
if ! .venv/bin/python -c 'import importlib.util,sys; sys.exit(any(importlib.util.find_spec(x) is None for x in ("requests","PIL","psutil","minecraft_launcher_lib","webview")))'; then
  echo "[Astren] Installing missing Python dependencies..."
  if ! .venv/bin/python -m pip install -r requirements.txt; then
    echo "[Astren] Dependency installation failed. Check the error above and retry this command." >&2
    exit 1
  fi
fi
exec .venv/bin/python app.py "$@"
