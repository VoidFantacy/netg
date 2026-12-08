#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/../../.."
e="$PWD/entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1"
export TMPDIR="$e/tmp"
g++ -O3 -march=native -std=c++17 -fopenmp -rdynamic \
    -I"$PWD" -I"$PWD/benches" -I"$PWD/faiss" -I"$PWD/build/_deps/json-src/single_include" \
    -MD -MF "$e/bin/benchmark.d" "$e/src/benchmark.cpp" \
    "$PWD/entry_method_exploration/20261120_span4_production_default_v1/release/libACSG.a" \
    "$PWD/build/MRNN_Descent/libmrnndescent.a" "$PWD/build/faiss/faiss/libfaiss.a" \
    -lopenblas -lz -ldl -lcrypto -o "$e/bin/benchmark.new"
mv "$e/bin/benchmark.new" "$e/bin/benchmark"
