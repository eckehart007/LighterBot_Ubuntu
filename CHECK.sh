#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sha256sum --quiet -c SHA256SUMS
echo 'SHA256SUMS PASS (Ubuntu package)'
py="${PYTHON:-/opt/LighterBot_Ubuntu/.venv/bin/python}"
if [[ ! -x "$py" ]];then py="$(command -v python3)";fi
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NUMBA_DISABLE_JIT=1 "$py" check335.py
