#!/usr/bin/env bash
set -eu
e="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 BLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TMPDIR="$e/tmp" MPLCONFIGDIR="$e/cache" XDG_CACHE_HOME="$e/cache"
while [[ ! -s "$e/timing_complete.json" ]]; do
    if flock -n "$e/run.lock" true; then
        test -s "$e/timing_complete.json" || exit 2
    fi
    sleep 5
done
python -u "$e/scripts/analyze.py"
python -u "$e/scripts/deliver.py"
python -u "$e/scripts/closeout.py"
