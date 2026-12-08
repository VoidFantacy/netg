"""Freeze inputs, fit HNSW omissions, then time all four arms serially."""

import fcntl
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
E255 = X / "20261207_e255_paper_main_baselines_v1"
E257 = X / "20261208_e257_core_ablations_v1"
E213 = X / "20261121_span4_gt10_b32_nsg_gate_v1"
REPO = X.parent
spec = importlib.util.spec_from_file_location("e257_run", E257 / "scripts/run.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
read, freeze, identity, verify = prior.read, prior.freeze, prior.identity, prior.verify
DATASETS = prior.DATASETS
LEVELS = prior.LEVELS
METHODS = ("HNSW", "HNSW+GT10", "HNSW+GT10+Greedy32", "HNSW+GT10+Greedy64")
GRIDS = {
    "coco": {
        "1": [16, 24, 32, 48, 64, 80, 100, 112, 128, 144, 160, 192, 200, 224, 256, 320],
        "100": [100, 104, 112, 120, 128, 144, 160, 176, 192, 200, 208, 224, 256, 288, 320,
                384, 448, 512, 640],
    },
    "webvid2_5m_light_v1": {
        "1": [32, 48, 64, 80, 100, 128, 160, 192, 200, 224, 256, 320, 400, 512, 640, 800,
              1024, 1280],
        "100": [100, 112, 128, 144, 160, 176, 192, 200, 208, 224, 256, 288, 320, 384, 448, 512,
                640, 768, 896, 1024, 1280],
    },
}
THREAD_ENV = {
    f"{key}_NUM_THREADS": "1" for key in ("OMP", "OPENBLAS", "BLAS", "MKL", "NUMEXPR")
} | {"OMP_DYNAMIC": "FALSE", "OPENBLAS_DEFAULT_NUM_THREADS": "1"}
ENV = os.environ | THREAD_ENV | {
    "PYTHONDONTWRITEBYTECODE": "1",
    "TMPDIR": str(ROOT/"tmp"),
    "XDG_CACHE_HOME": str(ROOT/"tmp"),
    "MPLCONFIGDIR": str(ROOT/"tmp"/"matplotlib"),
}


def stage(ds, mode, config, binary=ROOT/"bin/benchmark"):
    logfile = ROOT/"logs"/f"{ds}.{mode}.{time.time_ns()}.log"
    command = ["taskset", "-c", "15", str(binary), mode, str(config)]
    print(f"{ds} {mode} started", flush=True)
    started = time.monotonic()
    with logfile.open("x") as stream:
        subprocess.run(command, check=True, cwd=ROOT, env=ENV, stdout=stream, stderr=subprocess.STDOUT)
    wall = time.monotonic()-started
    freeze(logfile.with_suffix(".json"), dict(command=command, process_seconds=wall, env=THREAD_ENV))
    print(f"{ds} {mode} finished in {wall:.2f}s", flush=True)


def prepare():
    import csv

    ex255 = read(prior.historical(E255, "execution_freeze.json"))
    ex257 = read(prior.historical(E257, "execution_freeze.json"))
    lock255 = read(E255/"inputs.json")
    lock257 = read(prior.historical(E257, "inputs.json"))
    locked = {}

    def record(path, expected=None):
        path = Path(path)
        if str(path) in locked:
            if expected is not None:
                assert locked[str(path)]["sha256"] == expected["sha256"], path
            return
        if expected is not None:
            verify(path, expected)
        locked[str(path)] = identity(path)

    record(E255/"inputs.json", ex255[str(E255/"inputs.json")])
    for folder in (E255, E257):
        record(folder/"seal.json")
        record(prior.historical(folder, "execution_freeze.json"))
    for name, expected in ex255.items():
        if name.endswith((".a", "/src/e254_frozen.inc")):
            record(name, expected)
    record(E257/"bin/benchmark", ex257["bin/benchmark"])
    target_file = prior.historical(E255, "analysis/unified_targets.csv")
    record(target_file)
    record(prior.historical(E255, "analysis/index_overhead.csv"))
    with target_file.open(newline="") as stream:
        targets = [row for row in csv.DictReader(stream) if row["method"] == "HNSW"]
    for ds, (label, origin_name, train_n) in DATASETS.items():
        c_path = E255/"configs"/f"{ds}.json"
        record(c_path, ex255[str(c_path)])
        old = read(c_path)
        prior_formal = f"configs/{ds}.formal.json"
        prior_teacher = f"configs/{ds}.teacher.json"
        for name in (prior_formal, prior_teacher, f"configs/{ds}.roles.json"):
            record(E257/name, ex257[name])
        for key in ("base", "rows", "queries", "router", "eval_n"):
            assert old[key] == read(E257/prior_formal)[key], (ds, key)
        assert old["threads"] == 1 and old["cpu"] == 15 and old["metric_id"] == 0
        for p in (old["rows"], old["queries"]["path"], *(
                old["router"][key] for key in ("ids", "W", "graph"))):
            record(p, lock255[p])
            assert locked[p]["sha256"] == lock257[p]["sha256"], p
        idx = Path(old["hnsw"])
        build = prior.historical(E255, f"indices/{ds}.faiss.json")
        record(build)
        receipt = read(build)
        assert (receipt["N"], receipt["d"], receipt["metric_id"], receipt["M"],
                receipt["efConstruction"], receipt["index_bytes"]) == (
            old["base"]["n"], old["base"]["d"], 0, 32, 200, idx.stat().st_size)
        record(idx)

        origin = X/origin_name
        train = read(E257/prior_teacher)["queries"]
        assert train == {"path": str(origin/"models/train/queries.f32"),
                         "format": "raw_f32", "n": train_n, "d": old["base"]["d"]}
        for name in ("queries.f32", "gt.i32", "added_source_rows.i32", "roles.json"):
            p = origin/"models/train"/name
            record(p, lock257[str(p)])
        if ds == "coco":
            for name in ("source_group_ids.i64", "test.source_rows.i64", "residual.source_rows.i64"):
                p = Path(old["queries"]["path"]).parent/name
                record(p, lock257[str(p)])
        roles = prior.read_roles(ds, old, origin, train_n)
        assert roles == read(E257/f"configs/{ds}.roles.json")
        freeze(ROOT/"configs"/f"{ds}.roles.json", roles)
        labels = E257/"models"/ds/"gt10_hubs.i32"
        record(labels, ex257[str(labels.relative_to(E257))])
        historic_routes = origin/"data/teacher"/"K100_L176"/"raw"
        for field in ("entry_ids.i32", "profile_distances.f32"):
            p = historic_routes/field
            record(p, lock257[str(p)])

        grids = GRIDS[ds]
        assert all(int(row["param_L_or_ef"]) in grids[row["K"]] for row in targets
                   if row["dataset"] == label and row["status"] == "reached")
        assert all(200 in grid and grid == sorted(set(grid)) and min(grid) >= int(k)
                   for k, grid in grids.items())
        common = {key: old[key] for key in ("cpu", "threads", "hnsw", "router")}
        common.update(d=old["base"]["d"], base_n=old["base"]["n"])
        tables = [str(ROOT/"models"/ds/f"Greedy{cap}") for cap in (32, 64)]
        freeze(ROOT/"configs"/f"{ds}.formal.json", common | {
            "queries": old["queries"], "rows": old["rows"], "eval_n": old["eval_n"],
            "ef_grids": grids, "banks": tables, "hubs": str(labels),
            "output_dir": str(ROOT/"data"/ds),
        })
        freeze(ROOT/"configs"/f"{ds}.teacher.json", common | {
            "queries": train, "output_dir": str(ROOT/"data"/f"{ds}.teacher"),
        })
        for cap, table in zip((32, 64), tables):
            freeze(ROOT/"configs"/f"{ds}.Greedy{cap}.compile.json", {
                "method": f"Greedy{cap}", "objective": "greedy", "capacity": cap,
                "base_n": common["base_n"], "events": str(ROOT/"models"/ds/"events"),
                "hubs": str(labels), "output_dir": table,
            })
        print(f"{ds} frozen input and query roles verified", flush=True)
    freeze(ROOT/"inputs.json", locked)


def fit(ds):
    _, origin_name, n = DATASETS[ds]
    origin = X/origin_name
    config = ROOT/"configs"/f"{ds}.teacher.json"
    teacher = Path(read(config)["output_dir"])
    if not (teacher/"complete.json").exists():
        stage(ds, "teacher", config)
    cert = read(teacher/"complete.json")
    assert not cert["public_GT_read"] and [r["efSearch"] for r in cert["results"]] == list(LEVELS)
    for result in cert["results"]:
        assert (result["K"], result["n"], result["cpu"], result["threads"]) == (100, n, 15, 1)
        raw = teacher/f"K100_L{result['efSearch']}"/"raw"
        historical = origin/"data/teacher"/"K100_L176"/"raw"
        for field in ("entry_ids.i32", "profile_distances.f32"):
            assert (raw/field).read_bytes() == (historical/field).read_bytes(), (ds, field)
    task = ROOT/"models"/ds
    if not (task/"event_generation.json").exists():
        started = time.monotonic()
        nbase = read(config)["base_n"]
        gt = np.fromfile(origin/"models/train/gt.i32", "<i4").reshape(n, 100)
        assert gt.min() >= 0 and gt.max() < nbase and (np.diff(np.sort(gt, axis=1), axis=1)>0).all()
        events = prior.event_arrays(gt, teacher, LEVELS, nbase)
        prior.save_events(task/"events", events)
        freeze(task/"event_generation.json", dict(seconds=time.monotonic()-started,
               train_rows=n, teacher_ef=list(LEVELS), miss_events=len(events["query"])))
    for cap in (32, 64):
        name = f"Greedy{cap}"
        target = ROOT/"configs"/f"{ds}.{name}.compile.json"
        if not (task/name/"complete.json").exists():
            stage(ds, "compile", target, binary=E257/"bin/benchmark")
        compiled = read(task/name/"complete.json")
        generated = read(task/"event_generation.json")
        assert compiled["capacity"] == cap and compiled["prefix_covered"] == 0
        assert compiled["fit_events"] == generated["miss_events"]


def run():
    prepare()
    for ds in DATASETS:
        fit(ds)
    payload = [ROOT/"bin/benchmark", ROOT/"src/benchmark.cpp", ROOT/"protocol.md",
               ROOT/"scripts/build.sh", Path(__file__), ROOT/"inputs.json",
               *ROOT.glob("configs/*.json"), *ROOT.glob("models/**/*"), *ROOT.glob("data/*.teacher/**/*")]
    freeze(ROOT/"execution_freeze.json", {str(p.relative_to(ROOT)): identity(p)
                                          for p in sorted(payload) if p.is_file()})
    counts = {}
    for ds in DATASETS:
        config = ROOT/"configs"/f"{ds}.formal.json"
        folder = Path(read(config)["output_dir"])
        if not (folder/"complete.json").exists():
            stage(ds, "formal", config)
        cert = read(folder/"complete.json")
        points = len(METHODS)*sum(map(len, GRIDS[ds].values()))
        assert (cert["status"], cert["points"], cert["batches"], cert["public_GT_read"]) == (
            "PASS_E259_FORMAL", points, 2*points, False)
        counts[ds] = points
    freeze(ROOT/"timing_complete.json", dict(status="PASS_E259_TIMING", dataset_points=counts,
           points=sum(counts.values()), batches=2*sum(counts.values()), public_GT_read=False))
    for ds in DATASETS:
        config = ROOT/"configs"/f"{ds}.formal.json"
        folder = Path(read(config)["output_dir"])
        if not (folder/"scalar_merge.json").exists():
            stage(ds, "audit", config)
    for path, record in read(ROOT/"inputs.json").items():
        verify(path, record)
    freeze(ROOT/"inputs_verified_after.json", {"status":"PASS_E259_INPUTS", "files":len(read(ROOT/"inputs.json")),
           "index_whole_file_sha256_before_after_equal":True})
    subprocess.run([sys.executable, str(ROOT/"scripts/analyze.py")], check=True, cwd=ROOT, env=ENV)


if __name__ == "__main__":
    with (ROOT/"run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run()
