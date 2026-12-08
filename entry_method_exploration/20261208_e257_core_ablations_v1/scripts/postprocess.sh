#!/usr/bin/env bash
set -eu
e="$(cd "$(dirname "$0")/.." && pwd)"
cd "$e/../.."
export TMPDIR="$e/tmp" XDG_CACHE_HOME="$e/tmp" MPLCONFIGDIR="$e/tmp/matplotlib"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 BLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
while [[ ! -f "$e/timing_complete.json" ]]; do
    if [[ $# -eq 1 ]] && ! kill -0 "$1" 2>/dev/null; then
        echo "Formal runner exited without a timing receipt" >&2
        exit 1
    fi
    sleep 10
done
.venv_cpu/bin/python -B -u "$e/scripts/analyze.py"
.venv_cpu/bin/python -B -u "$e/scripts/deliver.py"
