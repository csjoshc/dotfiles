#!/usr/bin/env bash
# Checkout-local development on Debian and other Linux hosts with uv, Node and npm.
set -euo pipefail
cd "$(dirname "$0")"
for tool in uv node npm; do
  command -v "$tool" >/dev/null || { echo "Install $tool and rerun bootstrap-dev.sh" >&2; exit 1; }
done
uv sync --frozen
python3 av/runtime.py --install
