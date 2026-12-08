#!/usr/bin/env bash
set -euo pipefail
exp="$(cd "$(dirname "$0")/.." && pwd)"
repo="$(cd "$exp/../.." && pwd)"
py="$repo/.venv_cpu/bin/python"
export TMPDIR="$exp/tmp" XDG_CACHE_HOME="$exp/tmp" MPLCONFIGDIR="$exp/tmp/matplotlib"
export PYTHONDONTWRITEBYTECODE=1 OMP_DYNAMIC=FALSE OMP_NUM_THREADS=16 OPENBLAS_NUM_THREADS=16 BLAS_NUM_THREADS=16 MKL_NUM_THREADS=16 NUMEXPR_NUM_THREADS=16
cd "$exp"
exec 9>run.lock
flock -n 9
start() {
    local stage="$1"
    shift
    local receipt="$exp/logs/$stage.time"
    local log="$exp/logs/$stage.log"
    if [[ -e "$log" ]]; then
        local suffix
        suffix="$(date +%s)"
        mv "$log" "$log.$suffix"
        [[ ! -e "$receipt" ]] || mv "$receipt" "$receipt.$suffix"
    fi
    printf '%s START %s\n' "$(date -Is)" "$stage"
    /usr/bin/time -v -o "$receipt" taskset -c 0-15 prlimit --as=39000000000:39000000000 -- "$@" > "$log" 2>&1
    printf '%s DONE %s\n' "$(date -Is)" "$stage"
}
while [[ ! -f data/data_manifest.json ]] &&
      [[ ! -f downloads/img_emb_0.npy || ! -f downloads/img_emb_1.npy || ! -f downloads/text_emb_2.npy ]] &&
      pgrep -f 'curl .*downloads/.*npy.part' >/dev/null; do
    sleep 5
done
if [[ ! -f data/data_manifest.json ]]; then
    start prepare "$py" -B src/data.py prepare
fi
if [[ ! -f data/gt_manifest.json ]]; then
    start gt "$py" -B src/data.py gt
fi
if [[ ! -f indices/acosp_nsg.json.info ]]; then
    start nsg bin/build_nsg configs/build_nsg.json
fi
if [[ ! -f indices/hnsw.faiss.json ]]; then
    start hnsw "$repo/entry_method_exploration/20261207_e255_paper_main_baselines_v1/bin/hnsw_build" configs/build_hnsw.json
fi
if [[ ! -f indices/roar.index ]]; then
    builder="$repo/entry_method_exploration/20261207_e256_roargraph_baseline_v1/upstream_build/tests/test_build_roargraph"
    start roar "$builder" --data_type float --dist ip \
        --base_data_path data/base.fbin --sampled_query_data_path data/train.fbin \
        --learn_base_nn_path data/train.gt.bin --projection_index_save_path indices/roar.partial \
        --M_sq 100 --M_pjbp 35 --L_pjpq 500 -T 16
    mv indices/roar.partial indices/roar.index
fi
