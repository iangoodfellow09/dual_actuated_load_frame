#!/usr/bin/env bash
set -euo pipefail
loadframe_install_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$loadframe_install_root/scripts/install_linux.py" "$@"
