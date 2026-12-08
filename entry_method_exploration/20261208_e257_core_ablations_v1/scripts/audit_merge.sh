#!/usr/bin/env bash
set -eu
e="$(cd "$(dirname "$0")/.." && pwd)"
cd "$e/../.."
test -f "$e/timing_complete.json"
export TMPDIR="$e/tmp" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 BLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 OMP_DYNAMIC=FALSE
g++ -O3 -march=native -std=c++17 -fopenmp -rdynamic \
    -I"$PWD" -I"$PWD/benches" -I"$PWD/faiss" -I"$PWD/build/_deps/json-src/single_include" \
    "$e/scripts/audit_merge.cpp" \
    "$PWD/entry_method_exploration/20261120_span4_production_default_v1/release/libACSG.a" \
    "$PWD/build/MRNN_Descent/libmrnndescent.a" "$PWD/build/faiss/faiss/libfaiss.a" \
    -lopenblas -lz -ldl -lcrypto -o "$e/bin/audit_merge"
for ds in coco webvid2_5m_light_v1; do
    taskset -c 15 "$e/bin/audit_merge" "$e/configs/$ds.formal.json" > "$e/analysis/$ds.scalar_merge.json"
done
