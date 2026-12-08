#!/usr/bin/env bash
set -euo pipefail
exp="$(cd "$(dirname "$0")/.." && pwd)"
repo="$(cd "$exp/../.." && pwd)"
export TMPDIR="$exp/tmp"
cxx=(g++ -O3 -march=native -std=c++17 -fopenmp -rdynamic
     -I"$repo" -I"$repo/benches" -I"$repo/faiss" -I"$repo/build/_deps/json-src/single_include")
libs=("$repo/entry_method_exploration/20261120_span4_production_default_v1/release/libACSG.a"
      "$repo/build/MRNN_Descent/libmrnndescent.a" "$repo/build/faiss/faiss/libfaiss.a"
      -lopenblas -lz -ldl -lcrypto)
for binary in "$@"; do
    "${cxx[@]}" -MD -MF "$exp/bin/$binary.d" "$exp/src/$binary.cpp" "${libs[@]}" -o "$exp/bin/$binary.partial"
    mv "$exp/bin/$binary.partial" "$exp/bin/$binary"
done
