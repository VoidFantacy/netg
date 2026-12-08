#!/usr/bin/env bash
set -euo pipefail
exp="$(cd "$(dirname "$0")/.." && pwd)"
repo="$(cd "$exp/../.." && pwd)"
export TMPDIR="$exp/tmp" XDG_CACHE_HOME="$exp/tmp" MPLCONFIGDIR="$exp/tmp/matplotlib"
export PYTHONDONTWRITEBYTECODE=1 OMP_DYNAMIC=FALSE OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 BLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
cd "$exp"
flock "$exp/run.lock" true
for artifact in data/gt_manifest.json indices/acosp_nsg.json.info indices/hnsw.faiss.json indices/roar.index; do
    if [[ ! -s "$artifact" ]]; then
        printf 'Primary stage pending or failed, missing %s\n' "$artifact" >&2
        exit 1
    fi
done
"$repo/.venv_cpu/bin/python" -B src/run.py
"$repo/.venv_cpu/bin/python" -B src/analyze.py
"$repo/.venv_cpu/bin/python" -B src/sync_docs.py
