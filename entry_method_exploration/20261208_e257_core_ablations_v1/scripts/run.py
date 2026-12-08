"""Bind read-only inputs and run the complete E257 experiment in sequence."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
E255 = X / "20261207_e255_paper_main_baselines_v1"
E254 = X / "20261124_gt10_b32_mixed64_multimodal_v1"
E251 = X / "20261123_b64_four_dataset_retest_v1"
E213 = X / "20261121_span4_gt10_b32_nsg_gate_v1"
E256 = X / "20261207_e256_roargraph_baseline_v1"
DATASETS = {"coco": ("COCO", "20261123_coco_b64_multibudget_training_v1", 20096),
            "webvid2_5m_light_v1": ("WebVid 2.5M", "20261123_b64_multibudget_training_v1", 24192)}
METHODS = ("NSG", "GATE", "GATE+Greedy32", "GATE+Greedy64", "GT10",
           "Freq64", "Greedy64", "SingleL176-64", "Mixed64")
A = METHODS[4:]
B = (*METHODS[:5], "Greedy64", "Mixed64")
LEVELS = (176, 192, 208)
PACKET_FIELDS = ("ids.i32", "distances.f32", "entry_ids.i32", "profile_distances.f32")
THREAD_KEYS = ("OMP", "OPENBLAS", "BLAS", "MKL", "NUMEXPR")
ENV = os.environ | {f"{key}_NUM_THREADS": "1" for key in THREAD_KEYS}
ENV.update(OMP_DYNAMIC="FALSE", OPENBLAS_DEFAULT_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1",
           TMPDIR=str(ROOT/"tmp"), XDG_CACHE_HOME=str(ROOT/"tmp"),
           MPLCONFIGDIR=str(ROOT/"tmp/matplotlib"))

def read(path):
    return json.loads(Path(path).read_text())

def write(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True)+"\n")
    temp.replace(path)

def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(2**22), b""):
            h.update(chunk)
    return h.hexdigest()

def identity(path):
    path = Path(path)
    info = path.stat()
    return dict(bytes=info.st_size, mtime_ns=info.st_mtime_ns, resolved=str(path.resolve()),
                sha256=digest(path))

def verify(path, expected, check_hash=True):
    path = Path(path)
    assert path.stat().st_size == expected.get("size", expected.get("bytes")), path
    if "mtime_ns" in expected:
        assert path.stat().st_mtime_ns == expected["mtime_ns"], path
    if "resolved" in expected:
        assert str(path.resolve()) == expected["resolved"], path
    if check_hash:
        assert digest(path) == expected["sha256"], path

def historical(root, name):
    expected = read(root/"seal.json")["files"][name]
    verify(root/name, expected)
    return root/name

def freeze(path, obj):
    if path.exists():
        assert read(path) == json.loads(json.dumps(obj)), path
    else:
        write(path, obj)

def run_stage(ds, stage, mode, config):
    log = ROOT/"logs"/f"{ds}.{stage}.{time.time_ns()}.log"
    argv = ["taskset", "-c", "15", str(ROOT/"bin/benchmark"), mode, str(config)]
    print(f"{ds} {stage} started", flush=True)
    started = time.monotonic()
    with log.open("x") as stream:
        subprocess.run(argv, check=True, cwd=ROOT, env=ENV, stdout=stream, stderr=subprocess.STDOUT)
    wall = time.monotonic()-started
    write(log.with_suffix(".json"), dict(command=argv, process_seconds=wall,
          log=str(log), env={k: ENV[k] for k in ENV if k.endswith("_NUM_THREADS")}))
    print(f"{ds} {stage} done in {wall:.2f}s", flush=True)
    return wall

def public_queries(c):
    q = c["queries"]
    if q["format"] == "fvecs":
        raw = np.memmap(q["path"], "<i4", "r").reshape(q["n"], q["d"]+1)
        assert (raw[:, 0] == q["d"]).all()
        return raw[:, 1:].view("<f4")
    assert q["format"] == "raw_f32"
    return np.memmap(q["path"], "<f4", "r").reshape(q["n"], q["d"])

def read_roles(ds, c, origin, n):
    train = np.memmap(origin/"models/train/queries.f32", "<f4", "r").reshape(n,c["queries"]["d"])
    source_rows = np.fromfile(origin/"models/train/added_source_rows.i32", "<i4")
    physical = np.fromfile(c["rows"], "<i4")
    public = public_queries(c)
    assert len(physical) == len(np.unique(physical)) == 3072
    test_bytes = {q.tobytes() for q in public[physical]}
    train_bytes = {q.tobytes() for q in train}
    assert not train_bytes & test_bytes
    stats = dict(train_rows=n, test_rows=len(physical), exact_vector_overlap=0,
                 added_rows=len(source_rows), inherited_roles=read(origin/"models/train/roles.json"))
    if ds == "coco":
        folder = Path(c["queries"]["path"]).parent
        group_ids = np.fromfile(folder/"source_group_ids.i64", "<i8")
        public_source = np.fromfile(folder/"test.source_rows.i64", "<i8")
        residual = np.fromfile(folder/"residual.source_rows.i64", "<i8")[:16000]
        test_groups = group_ids[public_source[physical]]
        train_groups = group_ids[np.concatenate((residual, public_source[source_rows]))]
        assert len(source_rows) == 4096 and np.array_equal(train[16000:], public[source_rows])
        assert not np.intersect1d(test_groups, train_groups).size
        stats.update(source_group_overlap=0, added_public_pool_rows=4096)
    return stats

def setup():
    execution = read(historical(E255, "execution_freeze.json"))
    assets = read(E255/"inputs.json")
    verify(E255/"inputs.json", execution[str(E255/"inputs.json")])
    resolved = {}
    def record(path, expected=None):
        path = Path(path)
        expected = expected if expected is not None else identity(path)
        assert str(path) not in resolved or expected["sha256"] == resolved[str(path)]["sha256"], path
        if str(path) not in resolved:
            verify(path, expected)
            resolved[str(path)] = dict(bytes=path.stat().st_size, mtime_ns=path.stat().st_mtime_ns,
                                       resolved=str(path.resolve()), sha256=expected["sha256"])
    for root in (E251, E254, E255, E256):
        record(root/"seal.json")
    record(historical(E254, "analysis/targets.csv"))
    record(E213/"gt_eval.json")
    for path, expected in execution.items():
        if Path(path).suffix == ".a" or path.endswith("/src/e254_frozen.inc"):
            record(path, expected)

    total = 0
    for ds, (_, previous_name, n) in DATASETS.items():
        p = E255/"configs"/f"{ds}.json"
        record(p, execution[str(p)])
        c = read(p)
        c254 = read(historical(E254, f"configs/{ds}.json"))
        prior = X/previous_name
        p_prior = historical(prior, "configs/teacher.json")
        t = read(p_prior)
        c251 = read(historical(E251, f"configs/{ds}.json"))
        for key in ("base", "index", "router", "table", "queries"):
            assert c[key] == c254[key] == c251[key] == t[key], (ds,key)
        for key in ("rows", "grids", "mixed_pool"):
            assert c[key] == c254[key] == c251[key], (ds,key)
        assert c["metric_id"] == 0 and n == t["train_n"]
        paths = [c["base"]["path"], c["index"], c["queries"]["path"], c["rows"], c["table"]]
        for router in ("router","gate_router"):
            paths.extend(c[router][key] for key in ("ids","W","graph"))
        paths.extend(str(Path(c["mixed_pool"])/name) for name in ("B64.ids.i32","B64.counts.i8"))
        for path in paths:
            record(path, assets[path])
        lock = read(historical(prior, "teacher_inputs.json"))
        for name in ("models/train/queries.f32", "models/train/gt.i32", "models/train/roles.json",
                     "models/train/added_source_rows.i32", "models/mixed/complete.json",
                     "models/mixed_tokens/token_queries.i32", "models/mixed_tokens/token_targets.i32",
                     "models/mixed_tokens/raw/entry_ids.i32"):
            record(historical(prior, name))
        if ds == "coco":
            folder = Path(c["queries"]["path"]).parent
            for name in ("source_group_ids.i64", "test.source_rows.i64", "residual.source_rows.i64"):
                path = str(folder/name)
                record(path, lock[path])
        old_teacher = read(historical(prior, "teacher_outputs.json"))
        for l in LEVELS:
            for field in PACKET_FIELDS:
                f = prior/"data/teacher"/f"K100_L{l}"/"raw"/field
                record(f, old_teacher[str(f)])
        roles = read_roles(ds, c, prior, n)
        freeze(ROOT/"configs"/f"{ds}.roles.json", roles)

        c.pop("hnsw")
        c.pop("ef_grids")
        root = ROOT/"models"/ds
        methods = ("Freq64", "Greedy64", "SingleL176-64", "GATE+Greedy32", "GATE+Greedy64")
        banks = {m: str(root/m) for m in methods} | {"Mixed64": c["mixed_pool"]}
        c.update(banks=banks, output_dir=str(ROOT/"data"/ds))
        freeze(ROOT/"configs"/f"{ds}.formal.json", c)
        teacher = dict(base=c["base"], index=c["index"], metric_id=0, threads=1, cpu=15,
                       gate_router=c["gate_router"], output_dir=str(ROOT/"data"/f"{ds}.gate_teacher"),
                       queries=dict(path=t["train_queries"], format="raw_f32", n=n, d=c["queries"]["d"]))
        freeze(ROOT/"configs"/f"{ds}.teacher.json", teacher)
        total += len(METHODS)*sum(map(len,c["grids"].values()))
        print(f"{ds} sealed inputs and disjoint holdout verified", flush=True)
    freeze(ROOT/"inputs.json", resolved)
    return total

def native_b32_labels(path):
    data = Path(path).read_bytes()
    assert data[:8] == b"M5POST1\0"
    version, hubs, b = np.frombuffer(data, "<u4", count=3, offset=8)
    assert version == 1 and b == 32
    return np.frombuffer(data, "<i4", count=hubs, offset=40)

def event_arrays(gt, teacher, levels, nbase):
    n = len(gt)
    offsets = np.arange(n,dtype=np.int64)[:,None]*nbase
    route, query, target = [], [], []
    by_l = {}
    for i, l in enumerate(levels):
        raw = teacher/f"K100_L{l}"/"raw"
        main = np.fromfile(raw/"ids.i32", "<i4").reshape(n,100)
        ids = np.fromfile(raw/"entry_ids.i32", "<i4").reshape(n,3)
        ordered = np.sort(main,axis=1)
        assert ordered.min() >= 0 and ordered.max() < nbase and (np.diff(ordered,axis=1)>0).all()
        all_keys = (ordered+offsets).ravel()
        truth_keys = gt+offsets
        pos = np.minimum(np.searchsorted(all_keys,truth_keys),all_keys.size-1)
        miss = all_keys[pos] != truth_keys
        q, rank = np.nonzero(miss)
        query.append((q+i*n).astype("<i4"))
        target.append(gt[q,rank])
        route.append(ids)
        by_l[l] = len(q)
    assert all(np.array_equal(route[0], v) for v in route[1:])
    return dict(query=np.concatenate(query), target=np.concatenate(target), routes=np.concatenate(route),
                depth_event_counts=by_l)

def save_events(dest, values):
    dest.mkdir(parents=True, exist_ok=True)
    for field, name in (("query","token_queries.i32"),("target","token_targets.i32"),("routes","routes.i32")):
        path = dest/name
        if path.exists():
            assert path.read_bytes() == values[field].tobytes(), path
        else:
            values[field].tofile(path)
    freeze(dest/"complete.json", dict(by_L=values["depth_event_counts"], events=len(values["query"])))

def compile_all(ds):
    _, previous, n = DATASETS[ds]
    origin = X/previous
    c = read(ROOT/"configs"/f"{ds}.formal.json")
    t = read(ROOT/"configs"/f"{ds}.teacher.json")
    root = ROOT/"models"/ds
    root.mkdir(exist_ok=True)
    teacher = Path(t["output_dir"])
    if not (teacher/"complete.json").exists():
        run_stage(ds, "gate_teacher", "teacher", ROOT/"configs"/f"{ds}.teacher.json")
    cert = read(teacher/"complete.json")
    assert not cert["public_GT_read"] and [v["L"] for v in cert["results"]] == list(LEVELS)
    assert all(v["K"]==100 and v["threads"]==1 and v["cpu"]==15 and v["n"]==n for v in cert["results"])
    start = time.monotonic()
    nbase = c["base"]["n"]
    gt = np.fromfile(origin/"models/train/gt.i32","<i4").reshape(n,100)
    assert gt.min() >= 0 and gt.max() < nbase and (np.diff(np.sort(gt,axis=1),axis=1)>0).all()
    triple = event_arrays(gt, origin/"data/teacher", LEVELS, nbase)
    historic = origin/"models/mixed_tokens"
    for field,name in (("query","token_queries.i32"),("target","token_targets.i32"),
                       ("routes","raw/entry_ids.i32")):
        assert (historic/name).read_bytes() == triple[field].tobytes(), (ds,field)
    count176 = triple["depth_event_counts"][176]
    single = dict(query=triple["query"][:count176], target=triple["target"][:count176],
                  routes=triple["routes"][:n], depth_event_counts={176: count176})
    gate = event_arrays(gt, teacher, LEVELS, nbase)
    for key, event_set in (("gt10_events",triple),("single176_events",single),("gate_events",gate)):
        save_events(root/key, event_set)
    event_receipt = root/"event_generation.json"
    if not event_receipt.exists():
        write(event_receipt,dict(seconds=time.monotonic()-start,historical_gt10_bytes_equal=True,
                                 gt10_events=len(triple["query"]),gate_events=len(gate["query"])))
    labels = root/"gt10_hubs.i32"
    frozen_labels = native_b32_labels(c["table"])
    if not labels.exists():
        frozen_labels.tofile(labels)
    assert labels.read_bytes() == frozen_labels.tobytes()
    jobs = (("Freq64","gt10_events"),("Greedy64","gt10_events"),("SingleL176-64","single176_events"),
            ("Mixed64","gt10_events"),("GATE+Greedy32","gate_events"),("GATE+Greedy64","gate_events"))
    for method, events in jobs:
        gate_method = method.startswith("GATE")
        cap = 32 if method == "GATE+Greedy32" else 64
        cfg = dict(base_n=nbase, capacity=cap, method=method, events=str(root/events),
                   hubs=c["gate_router"]["ids"] if gate_method else str(labels),
                   objective="frequency" if method == "Freq64" else "greedy",
                   output_dir=str(root/method))
        if method == "Mixed64":
            cfg["prefix"] = c["table"]
        config = ROOT/"configs"/f"{ds}.{method}.compile.json"
        freeze(config,cfg)
        out = root/method
        if not (out/"complete.json").exists():
            run_stage(ds, method, "compile", config)
        receipt = read(out/"complete.json")
        assert receipt["fit_events"] == read(root/events/"complete.json")["events"]
        if method == "Mixed64":
            for f in ("B64.ids.i32","B64.counts.i8"):
                assert (out/f).read_bytes() == (Path(c["mixed_pool"])/f).read_bytes(), (ds,f)
            old = read(origin/"models/mixed/complete.json")
            assert (old["covered_B64"],old["covered_B32"]) == (receipt["fit_covered"],receipt["prefix_covered"])

def formal():
    total = setup()
    for ds in DATASETS:
        compile_all(ds)
    lock = ROOT/"execution_freeze.json"
    sources = [*ROOT.glob("src/*"), *ROOT.glob("configs/*.json"), ROOT/"bin/benchmark",
               ROOT/"scripts/build.sh", ROOT/"scripts/run.py", ROOT/"protocol.md", ROOT/"inputs.json"]
    sources += [p for p in (ROOT/"models").rglob("*") if p.is_file()]
    sources += [p for ds in DATASETS for p in (ROOT/"data"/f"{ds}.gate_teacher").rglob("*") if p.is_file()]
    freeze(lock,{str(p.relative_to(ROOT)): identity(p) for p in sorted(sources)})
    started = time.time()
    counts = {}
    for ds in DATASETS:
        final = ROOT/"data"/ds/"complete.json"
        if not final.exists():
            run_stage(ds, "formal", "formal", ROOT/"configs"/f"{ds}.formal.json")
        result = read(final)
        config = read(ROOT/"configs"/f"{ds}.formal.json")
        count = len(METHODS)*sum(map(len,config["grids"].values()))
        assert (result["status"],result["points"],result["batches"],result["public_GT_read"]) == (
            "PASS_E257_FORMAL",count,2*count,False)
        counts[ds] = count
    assert sum(counts.values()) == total
    for path, item in read(lock).items():
        verify(ROOT/path, item)
    for path, item in read(ROOT/"inputs.json").items():
        verify(path, item, check_hash=False)
    write(ROOT/"timing_complete.json", dict(status="PASS_E257_TIMING",datasets=counts,points=total,
                                           batches=2*total,started_unix=started,finished_unix=time.time()))

if __name__ == "__main__":
    assert os.sched_getaffinity(0) == {15}
    with (ROOT/"run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        formal()
