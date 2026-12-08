#!/usr/bin/env bash
set -euo pipefail
exp="$(cd "$(dirname "$0")/.." && pwd)"
upstream="$(cd "$exp/../../third_party/RoarGraph" && pwd)"
export TMPDIR="$exp/tmp"
mkdir -p "$exp/bin"
python3 - "$upstream" "$exp" <<'PY'
from pathlib import Path
import sys

up, exp = map(Path, sys.argv[1:])
path = up/"src/index_bipartite.cpp"
source = path.read_text()
start = source.index("IndexBipartite::SearchRoarGraph(")
end = source.index("return std::make_pair(cmps, hops);", start)
old = """            _mm_prefetch((char *)(visited_array + *(cur_nbrs + j + 1)), _MM_HINT_T0);
            _mm_prefetch((char *)(data_bp_ + *(cur_nbrs + j + 1) * dimension_), _MM_HINT_T0);"""
new = """            if (j + 1 < projection_graph_[cur_id].size()) {
                const uint32_t next = cur_nbrs[j + 1];
                _mm_prefetch((char *)(visited_array + next), _MM_HINT_T0);
                _mm_prefetch((char *)(data_bp_ + next * dimension_), _MM_HINT_T0);
            }"""
segment = source[start:end]
assert segment.count(old) == 1
source = source[:start] + segment.replace(old, new) + source[end:]
# load_data already returns aligned rows. E256 dimensions are multiples of eight.
old = "    data_bp_ = data_align(base_data, base_num, base_dim);"
assert source.count(old) == 1
source = source.replace(old, "    data_bp_ = base_data;")
(exp/"src/index_bipartite_search.cpp").write_text(source)
PY
diff -u --label upstream/index_bipartite.cpp "$upstream/src/index_bipartite.cpp" \
  --label e256/index_bipartite_search.cpp "$exp/src/index_bipartite_search.cpp" > "$exp/src/search_compat.patch" || test "$?" -eq 1
g++ -std=c++17 -Ofast -DNDEBUG -march=native -mtune=native -ftree-vectorize -DINFO -fopenmp \
  -fno-builtin-malloc -fno-builtin-calloc -fno-builtin-realloc -fno-builtin-free \
  -I"$upstream/include" -I"$upstream/thirdparty/robin-map/include" \
  "$exp/src/benchmark.cpp" "$exp/src/index_bipartite_search.cpp" "$upstream/src/index.cpp" \
  -o "$exp/bin/benchmark"
