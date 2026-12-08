"""Run a serialized suite with measured build RSS and resumable complete point receipts."""
import csv
import fcntl
import json
import math
import os
from pathlib import Path
import re
import resource
import shlex
import signal
import struct
import subprocess
import sys
import threading
import time

import numpy as np

from inputs import DATASETS, E213, E255, ROOT, config, digest, from_seal, main as prepare, read, verify, write

GRIDS = {
    1: (1, 4, 8, 12, 16, 24, 32, 40, 48, 56, 64, 80, 100, 112, 128, 144, 160, 176,
        192, 224, 256, 288, 320, 384, 448, 512, 640, 800, 1024),
    100: (100, 104, 112, 120, 128, 136, 144, 152, 160, 176, 192, 208, 224, 256, 288,
          320, 352, 384, 448, 512, 576, 640, 800, 960, 1200),
}
EXTRA = (1280, 1600, 2048, 2560, 3200, 4096)
BUILD = ROOT/"upstream_build/tests/test_build_roargraph"
SEARCH = ROOT/"bin/benchmark"
Y = "yandex_t2i_official10M_ip_v1"
WEB = "webvid2_5m_light_v1"
PROGRESS = re.compile(r"([0-9.]+)% of projection graph base search completed\.")
ENHANCE_START = re.compile(r"(?:After projection, min degree of projection graph: \d+|% of projection graph base search completed\.)")
LIMIT_S = 3600
LIMIT_RSS = 95_000_000_000


def environment(threads):
    return os.environ | dict(
        TMPDIR=str(ROOT/"tmp"), OPENBLAS_NUM_THREADS="1", BLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1", OMP_NUM_THREADS=str(threads),
        OMP_DYNAMIC="FALSE", PYTHONDONTWRITEBYTECODE="1",
    )


def scope_for(dataset):
    return ROOT/"data"/dataset


def attempt_log(scope, phase):
    for i in range(1, 1000):
        path = scope/f"{phase}.{i}.log"
        if not path.exists():
            return path
    raise RuntimeError("attempt log limit")


def read_status(pid):
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    keys = ("VmHWM", "VmRSS", "Threads", "Cpus_allowed_list")
    return {key: line.split(":", 1)[1].strip() for line in status for key in keys
            if line.startswith(key+":")}


def watch(process, log, trace, dataset, start, done, receipt):
    max_progress = 0.0
    graph_tail = None
    if dataset == Y:
        web = read(scope_for(WEB)/"build.json")
        graph_tail = (web["wall_seconds"]-web["indexing_seconds"]) * 4
        graph_tail += max(0, web["connectivity_seconds"]-(web["last_base_search_s"]-web["enhancement_start_s"])) * 4
    samples = []
    with log.open() as output, trace.open("w") as traces:
        while not done.wait(0.5):
            elapsed = time.monotonic()-start
            try:
                status = read_status(process.pid)
            except FileNotFoundError:
                return
            new = output.read()
            if new:
                for m in PROGRESS.finditer(new):
                    try:
                        fraction = float(m[1])/100
                    except ValueError:
                        continue
                    if max_progress < fraction <= 1 and fraction-max_progress < 0.04:
                        max_progress = fraction
                    receipt["last_base_search_s"] = elapsed
                if "enhancement_start_s" not in receipt and ENHANCE_START.search(new):
                    receipt["enhancement_start_s"] = elapsed
            rss = int(status.get("VmHWM", "0 kB").split()[0])*1024
            receipt["max_threads"] = max(receipt["max_threads"], int(status.get("Threads", "0")))
            record = dict(elapsed_s=elapsed, progress=max_progress, peak_rss_bytes=rss, status=status)
            stop = None
            if dataset == Y:
                if not samples or elapsed-samples[-1][0] >= 10:
                    samples.append((elapsed, max_progress))
                if len(samples) >= 7 and 0.02 <= max_progress <= 0.9:
                    a, b = samples[-7], samples[-1]
                    if b[1] - a[1] >= 0.012:
                        estimate = b[0]+(1-b[1])*(b[0]-a[0])/(b[1]-a[1])+graph_tail
                        record["estimated_wall_seconds"] = estimate
                        # Require two consecutive sufficiently advanced windows above the limit.
                        last = receipt.get("estimated_wall_seconds")
                        receipt["estimated_wall_seconds"] = estimate
                        if estimate > LIMIT_S and last is not None and last > LIMIT_S:
                            stop = "estimated_build_wall_over_3600_s"
                if elapsed >= LIMIT_S:
                    stop = "observed_build_wall_reached_3600_s"
                if rss >= LIMIT_RSS - 1_000_000_000:
                    stop = "rss_guard_with_1GB_headroom_below_95GB"
            traces.write(json.dumps(record) + "\n")
            traces.flush()
            if stop:
                receipt["abort_reason"] = stop
                receipt["abort_progress"] = max_progress
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    return
                if not done.wait(5):
                    os.killpg(process.pid, signal.SIGKILL)
                return


def build(dataset, scope):
    receipt = scope/"build.json"
    if receipt.exists():
        prior = read(receipt)
        if prior["status"] == "built":
            verify(scope/"roar.index", prior["index"])
        return prior["status"]

    if not (scope/"build_inputs.json").exists():
        invoke_prepare(dataset, "build")
    for name, expected in read(scope/"build_inputs.json")["converted"].items():
        verify(scope/name, expected)

    log = attempt_log(scope, "build")
    index = scope/"roar.index"
    staged = index.with_suffix(f".{log.stem}.part")
    cmd = ["taskset", "-c", "0-15", str(BUILD), "--data_type", "float", "--dist", "ip",
           "--base_data_path", str(scope/"base.fbin"), "--sampled_query_data_path", str(scope/"train.fbin"),
           "--learn_base_nn_path", str(scope/"train.gt.bin"), "--projection_index_save_path", str(staged),
           "--M_sq", "100", "--M_pjbp", "35", "--L_pjpq", "500", "-T", "16"]
    record = dict(command=cmd, log=log.name, requested_threads=16, max_threads=0,
                  build_binary_sha256=digest(BUILD), openmp_dynamic=False)
    print(shlex.join(cmd), flush=True)
    with log.open("w") as stdout:
        start = time.monotonic()
        process = subprocess.Popen(cmd, env=environment(16), stdout=stdout, stderr=subprocess.STDOUT,
                                   cwd=scope, start_new_session=True)
        done = threading.Event()
        monitor = threading.Thread(target=watch, args=(process, log, log.with_suffix(".samples.jsonl"),
                                                        dataset, start, done, record))
        monitor.start()
        _, status, usage = os.wait4(process.pid, 0)
        elapsed = time.monotonic()-start
        process.returncode = os.waitstatus_to_exitcode(status)
        done.set()
        monitor.join()
    record.update(wall_seconds=elapsed, peak_rss_bytes=usage.ru_maxrss*1024, exit_code=process.returncode)
    if record.get("abort_reason"):
        record["status"] = "aborted"
        write(receipt, record)
        if staged.exists():
            staged.unlink()
    else:
        if process.returncode:
            write(log.with_suffix(".failure.json"), record)
            raise RuntimeError(f"{dataset} build exit {process.returncode}; {log}")
        assert record["max_threads"] == 16, record
        summary = log.read_text()
        for key, label in (("projection_seconds", "Projection time"),
                           ("connectivity_seconds", "Connectivity enhancement time"),
                           ("indexing_seconds", "indexing time"),
                           ("average_degree", "Projection degree avg"),
                           ("min_degree", "Projection degree min"),
                           ("max_degree", "Projection degree max")):
            record[key] = float(re.findall(r"^"+label+r": ([\d.e+\-]+)", summary, re.M)[-1])
        with staged.open("rb") as stream:
            ep, n = struct.unpack("<II", stream.read(8))
        assert n == read(scope/"build_inputs.json")["n"] and ep < n
        assert 8+n*4 <= staged.stat().st_size <= 8+n*(record["max_degree"]+1)*4
        record.update(status="built", entry_id=ep,
                      index=dict(bytes=staged.stat().st_size, sha256=digest(staged)))
        staged.rename(index)
        write(receipt, record)
    print(dataset, record["status"], round(elapsed, 2), record["peak_rss_bytes"], flush=True)
    return record["status"]


def invoke_prepare(dataset, stage):
    saved = sys.argv
    try:
        sys.argv = [saved[0], dataset, stage]
        prepare()
    finally:
        sys.argv = saved


def truth(dataset, c):
    spec = read(E213/"gt_eval.json")[dataset]
    path = Path(spec["path"])
    n = spec["n"]
    if spec["format"] == "ivecs":
        verify(path, dict(size=n*101*4, sha256=spec["expected_sha256"]))
        all_gt = np.memmap(path, "<i4", "r", shape=(n, 101))
        assert np.all(all_gt[:, 0] == 100)
        all_gt = all_gt[:, 1:]
    else:
        assert spec["format"] == "raw_i64"
        verify(path, dict(size=n*100*8, sha256=spec["expected_sha256"]))
        all_gt = np.memmap(path, "<i8", "r", shape=(n, 100))
    selected = all_gt[np.fromfile(c["rows"], "<i4")]
    assert selected.shape == (3072, 100) and 0 <= selected.min() <= selected.max() < c["base"]["n"]
    assert np.all(np.diff(np.sort(selected, axis=1), axis=1) > 0)
    return selected


def scan(scope, requested):
    requested = [(k,l) for k,l in requested if not (scope/"raw"/f"K{k}_L{l}"/"result.json").exists()]
    if not requested:
        return
    (scope/"raw").mkdir(exist_ok=True)
    for k,l in requested:
        partial = scope/"raw"/f"K{k}_L{l}"
        if partial.exists():
            partial.rename(partial.with_name(partial.name+"."+str(time.time_ns())+".partial"))
    log = attempt_log(scope, "search")
    cmd = ["taskset", "-c", "15", str(SEARCH), str(scope), "1", "mips", *[f"{k}:{l}" for k,l in requested]]
    write(log.with_suffix(".command.json"), dict(command=cmd, environment=
          {key: value for key, value in environment(1).items() if key.endswith("_NUM_THREADS") or key == "TMPDIR"}))
    with log.open("w") as stdout:
        exit_code = subprocess.run(cmd, env=environment(1), cwd=scope, stdout=stdout, stderr=subprocess.STDOUT).returncode
    rounds = {}
    for line in log.read_text().splitlines():
        if line.startswith("MEMORY\t"):
            before, after = map(int, line.split()[1:])
        if not line.startswith("POINT\t"):
            continue
        _, k, l, rep, wall, qps, cpu, threads, rss = line.split()
        k,l,rep,cpu,threads,rss = map(int, (k,l,rep,cpu,threads,rss))
        wall,qps = map(float, (wall,qps))
        assert cpu == 15 and threads == 1 and wall > 0 and math.isclose(qps,3072/wall,rel_tol=1e-13)
        rounds.setdefault((k,l), []).append(dict(rep=rep, wall_seconds=wall, qps=qps,
                                                  cpu=cpu, threads=threads, rss_bytes=rss))
    for (k,l), measured in rounds.items():
        if len(measured) != 2:
            continue
        point = scope/"raw"/f"K{k}_L{l}"
        assert [row["rep"] for row in measured] == [1,2]
        for filename in ("ids", "distances"):
            suffix = "u32" if filename == "ids" else "f32"
            raw = [(point/f"{filename}.r{rep}.{suffix}").read_bytes() for rep in (1,2)]
            assert len(raw[0]) == 3072*k*4 and raw[0] == raw[1], (scope, k, l, filename)
            for row in measured:
                row[filename+"_sha256"] = digest(point/f"{filename}.r{row['rep']}.{suffix}")
        write(point/"result.json", dict(K=k, param_L=l, Nq=3072, rounds=measured, log=log.name,
                                         query_rss_loaded_bytes=after, load_rss_delta_bytes=after-before))
    if exit_code or len(rounds) != len(requested) or any(len(rows) != 2 for rows in rounds.values()):
        raise RuntimeError(f"incomplete search {scope.name}: {log} exit {exit_code}")


def actual_hits(scope, gt, nbase):
    hits = {}
    for receipt in (scope/"raw").glob("K*_L*/result.json"):
        p = read(receipt)
        k,l = p["K"], p["param_L"]
        raw = receipt.parent
        ids = np.fromfile(raw/"ids.r1.u32", "<u4").reshape(3072,k)
        distances = np.fromfile(raw/"distances.r1.f32", "<f4").reshape(3072,k)
        assert ids.max() < nbase and np.isfinite(distances).all()
        assert np.all(np.diff(distances, axis=1) >= 0), (scope,k,l)
        assert np.all(np.diff(np.sort(ids, axis=1), axis=1) > 0), (scope,k,l)
        if k == 1:
            count = int(np.count_nonzero(ids == gt[:, :1]))
        else:
            # Count row-local exact member intersections using paired query/base IDs.
            offset = nbase*np.arange(3072, dtype=np.int64)[:,None]
            count = int(np.isin(ids+offset, gt+offset, assume_unique=True, kind="sort").sum())
            assert count >= sum(len(set(a) & set(b)) for a,b in zip(ids[::29],gt[::29]))
        hits[(k,l)] = count
    return hits


def lookup_targets(dataset):
    name = DATASETS[dataset][0]
    path = E255/"analysis/unified_targets.csv"
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    return {k: sorted({int(r["target_hits"]) for r in rows if r["dataset"] == name and int(r["K"]) == k})
            for k in GRIDS}


def measure(dataset, scope, c):
    if (scope/"complete.json").exists():
        return
    invoke_prepare(dataset, "search")
    scan(scope, [(k,l) for k, grid in GRIDS.items() for l in grid])
    gt = truth(dataset, c)
    targets = lookup_targets(dataset)
    hits = actual_hits(scope, gt, c["base"]["n"])
    for k in GRIDS:
        if max(h for (topk,_),h in hits.items() if topk == k) < max(targets[k]):
            for l in EXTRA:
                scan(scope, [(k,l)])
                hits = actual_hits(scope, gt, c["base"]["n"])
                if hits[k,l] >= max(targets[k]):
                    break

    extra = []
    for k in GRIDS:
        ordered = sorted((l,h) for (topk,l),h in hits.items() if topk == k)
        for target in targets[k]:
            idx = next((i for i,(_,h) in enumerate(ordered) if h >= target), None)
            if idx:
                low, high = ordered[idx-1][0], ordered[idx][0]
                extra.extend((k, low+(high-low)*fraction//4) for fraction in (1,2,3) if high-low >= 4)
    plan = scope/"refined_grid.json"
    if not plan.exists():
        write(plan, sorted(set(extra)))
    scan(scope, [tuple(p) for p in read(plan)])
    hits = actual_hits(scope, gt, c["base"]["n"])
    write(scope/"complete.json", dict(status="complete", points=len(hits), batches=2*len(hits),
          counts=[dict(K=k,L=l,hits=h) for (k,l),h in sorted(hits.items())]))
    print(dataset, len(hits), "formal points complete", flush=True)


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    from_seal(E255, [f"analysis/{name}.csv" for name in ("unified_targets", "unified_points", "index_overhead")])
    for dataset in list(DATASETS):
        c = config(dataset)
        scope = scope_for(dataset)
        scope.mkdir(parents=True, exist_ok=True)
        if build(dataset, scope) == "built":
            measure(dataset, scope, c)


if __name__ == "__main__":
    with (ROOT/"run.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
