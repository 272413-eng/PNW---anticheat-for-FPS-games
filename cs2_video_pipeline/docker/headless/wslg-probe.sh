#!/usr/bin/env bash
set -euo pipefail
# Docker Desktop must resolve WSLg mounts through the distro's mount service.
# Bare Linux /mnt/wslg binds resolve in the daemon's distro and can fail.
project_root="$(cd "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
exec "$project_root/.venv/Scripts/python.exe" \
  "$(wslpath -w "$project_root/scripts/test_wslg.py")" probe
