#!/usr/bin/env bash
# image-gen skill — dependency installer.
#
# Detects Python 3 + pip, then installs the two runtime dependencies
# (`requests`, `Pillow`) if they are not already importable. Idempotent —
# safe to re-run.
#
# Usage:
#   bash scripts/setup.sh
#   # or: python3 -m pip install -r requirements.txt  (if you prefer manual)

set -euo pipefail

need_pip_install=false

# --- Python 3 ---
if ! command -v python3 > /dev/null 2>&1; then
    echo "ERROR: python3 not found in PATH. Install Python 3.9+ first." >&2
    exit 1
fi
PYV=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "✓ python3 found: $PYV"

# --- pip ---
if ! python3 -m pip --version > /dev/null 2>&1; then
    echo "ERROR: pip not available for python3. Try: python3 -m ensurepip --upgrade" >&2
    exit 1
fi

# --- requests ---
if python3 -c 'import requests' 2>/dev/null; then
    REQV=$(python3 -c 'import requests; print(requests.__version__)')
    echo "✓ requests already installed: $REQV"
else
    echo "→ installing requests..."
    python3 -m pip install --quiet 'requests>=2.28'
    need_pip_install=true
fi

# --- Pillow ---
if python3 -c 'from PIL import Image' 2>/dev/null; then
    PILV=$(python3 -c 'from PIL import Image; print(Image.__version__)')
    echo "✓ Pillow already installed: $PILV"
else
    echo "→ installing Pillow..."
    python3 -m pip install --quiet 'Pillow>=10.0'
    need_pip_install=true
fi

# --- Playwright (used by url_screenshot.py — any-url-to-design F-002 fallback) ---
if python3 -c 'from playwright.sync_api import sync_playwright' 2>/dev/null; then
    echo "✓ playwright already installed"
else
    echo "→ installing playwright..."
    python3 -m pip install --quiet 'playwright>=1.40'
    need_pip_install=true
fi
# Chromium browser install is idempotent (skips if already present).
echo "→ ensuring chromium browser for playwright..."
python3 -m playwright install chromium >/dev/null

# --- API key reminder ---
if [ ! -f "$HOME/.cloubic_api_key" ] && [ -z "${CLOUBIC_API_KEY:-}" ]; then
    echo ""
    echo "⚠ No Cloubic API key found."
    echo "  Either:"
    echo "    export CLOUBIC_API_KEY='sk-xxxx'"
    echo "  Or:"
    echo "    echo 'sk-xxxx' > ~/.cloubic_api_key && chmod 600 ~/.cloubic_api_key"
fi

echo ""
if $need_pip_install; then
    echo "✓ Setup complete. Dependencies installed."
else
    echo "✓ Setup complete. All dependencies already present."
fi
