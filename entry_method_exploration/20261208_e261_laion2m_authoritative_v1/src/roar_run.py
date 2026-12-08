"""Run the frozen E256 search harness and verify both native output files."""
from pathlib import Path
import time

import numpy as np

from data import RUN, N, TEST, sha, write_json
from run import E256, LOGS, ROAR, call


def verify_point(k, l, stdout):
    point = ROAR / "raw" / f"K{k}_L{l}"
    hashes = {}
    for key, suffix in (("ids", "u32"), ("distances", "f32")):
        first = point/f"{key}.r1.{suffix}"
        second = point/f"{key}.r2.{suffix}"
        data = first.read_bytes()
        assert data == second.read_bytes() and len(data) == TEST*k*4, (point, key)
        hashes[key] = sha(first)
    ids = np.fromfile(point/"ids.r1.u32", "<u4").reshape(TEST, k)
    assert ids.max() < N and np.all(np.diff(np.sort(ids, axis=1), axis=1) > 0)
    distances = np.fromfile(point/"distances.r1.f32", "<f4")
    assert np.isfinite(distances).all()
    assert len(stdout) == 2 and [r["rep"] for r in stdout] == [1, 2]
    write_json(point/"result.json", {"rounds": stdout, "sha256": hashes})


def consume(log, allowed):
    loaded = None
    batches = {}
    for line in log.read_text().splitlines():
        if line.startswith("MEMORY\t"):
            loaded = int(line.split()[2])
        if line.startswith("POINT\t"):
            _, k, l, rep, seconds, qps, cpu, threads, rss = line.split()
            k, l = int(k), int(l)
            assert (k,l) in allowed and int(cpu) == 15 and int(threads) == 1
            batches.setdefault((k,l), []).append({"rep": int(rep), "seconds": float(seconds),
                "qps": float(qps), "cpu": int(cpu), "threads": int(threads), "resident_bytes": int(rss)})
    for (k,l), rounds in batches.items():
        if len(rounds) == 2:
            verify_point(k, l, rounds)
    return loaded


def run_roar(grids):
    raw = ROAR/"raw"
    raw.mkdir(exist_ok=True)
    grid = [(k,l) for k in (1,100) for l in grids[str(k)]]
    log = LOGS/"formal_roar.log"
    if log.exists():
        consume(log, set(grid))
    pending = [(k,l) for k,l in grid if not (raw/f"K{k}_L{l}/result.json").exists()]
    for k,l in pending:
        point = raw/f"K{k}_L{l}"
        if point.exists():
            point.rename(point.with_name(point.name + f".partial.{time.time_ns()}"))
    if pending:
        call("formal_roar", [E256/"bin/benchmark", ROAR, "1", "mips", *[f"{k}:{l}" for k,l in pending]])
    load = consume(log, set(grid))
    assert all((raw/f"K{k}_L{l}/result.json").exists() for k,l in grid)
    assert load is not None
    write_json(ROAR/"complete.json", {"points": len(grid), "batches": 2*len(grid), "index_load_rss_bytes": load,
                                    "public_GT_read": False})
