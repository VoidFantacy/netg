"""Bind the frozen training and evaluation inputs, then benchmark the three E260 arms."""

import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
E251 = X / "20261123_b64_four_dataset_retest_v1"
E254 = X / "20261124_gt10_b32_mixed64_multimodal_v1"
E255 = X / "20261207_e255_paper_main_baselines_v1"
E257 = X / "20261208_e257_core_ablations_v1"
E183 = X / "20261017_gt10_residual_comprehensive_v1"
DATASETS = {
    "flickr30k": ("Flickr30k", 20096),
    "yandex_t2i_official10M_ip_v1": ("Yandex first10M", 24192),
}
METHODS = ("GT10", "Mixed64", "Greedy64")
sys.path.insert(0, str(E257 / "scripts"))
import run as reference
sys.path.pop(0)
read, write, freeze = reference.read, reference.write, reference.freeze
digest, verify, identity, historical = (
    reference.digest, reference.verify, reference.identity, reference.historical
)
ENV = reference.ENV | {
    "TMPDIR": str(ROOT / "tmp"),
    "XDG_CACHE_HOME": str(ROOT / "tmp"),
    "MPLCONFIGDIR": str(ROOT / "tmp/matplotlib"),
}


def vectors(spec):
    full = reference.public_queries(spec if "queries" in spec else {"queries": spec})
    return full


def stage(ds, label, mode, config, binary):
    argv = ["taskset", "-c", "15", str(binary), mode, str(config)]
    log = ROOT / "logs" / f"{ds}.{label}.{time.time_ns()}.log"
    print(f"{ds}: {label} started", flush=True)
    start = time.monotonic()
    with log.open("x") as stream:
        subprocess.run(argv, cwd=ROOT, env=ENV, stdout=stream, stderr=subprocess.STDOUT, check=True)
    write(log.with_suffix(".json"), {
        "command": argv, "seconds": time.monotonic() - start,
        "thread_environment": {name: val for name, val in ENV.items() if name.endswith("_NUM_THREADS")
                               or name == "OMP_DYNAMIC"},
    })
    print(f"{ds}: {label} done", flush=True)


def audit_roles(ds, config, train, truth, extra, legacy_inputs, record):
    old_spec = read(record(E183 / "configs" / f"{ds}.teacher.json",
                           legacy_inputs[str(E183 / "configs" / f"{ds}.teacher.json")]))["queries"]
    old = vectors(dict(old_spec, n=old_spec.get("total_n", old_spec["n"])))
    start = old_spec.get("row_start", 0)
    assert old_spec["n"] == 16000 and np.array_equal(train[:16000], old[start:start + 16000])
    gt_manifest = Path(config["table"]).parent.parent / "compile_manifest.json"
    old_gt_spec = read(record(gt_manifest, legacy_inputs[str(gt_manifest)]))["train_gt"]
    old_gt_path = Path(old_gt_spec["path"])
    record(old_gt_path, legacy_inputs[str(old_gt_path)])
    old_truth = np.memmap(old_gt_path, "<i8", "r").reshape(-1, 100)
    assert np.array_equal(truth[:16000], old_truth[:16000])
    assert len(np.unique(extra)) == len(extra) == len(train) - 16000
    rows = np.fromfile(config["rows"], "<i4")
    public = vectors(config)
    keys = lambda matrix: {row.tobytes() for row in matrix}
    train_keys = keys(train)
    assert len(rows) == len(np.unique(rows)) == config["eval_n"] == 3072
    assert len(train_keys) == len(train) and not (train_keys & keys(public))
    audit = dict(train_queries=len(train), public_eval_queries=len(rows), exact_vector_overlap=0)
    if ds == "flickr30k":
        folder = Path(config["queries"]["path"]).parent
        def source(name):
            path = folder / name
            return record(path, legacy_inputs[str(path)])
        groups = np.fromfile(source("source_group_ids.i64"), "<i8")
        role_groups = {
            name: groups[np.fromfile(source(f"{name}.source_rows.i64"), "<i8")]
            for name in ("profile", "residual", "qgt", "test")
        }
        new_groups = role_groups["profile"][extra]
        assert len(set(new_groups)) == len(extra)
        assert not set(new_groups) & set(np.concatenate([role_groups[r] for r in ("residual", "qgt", "test")]))
        assert not set(role_groups["residual"][start:start + 16000]) & set(role_groups["test"])
        profile = np.memmap(source("profile.f32"), "<f4", "r").reshape(-1, config["base"]["d"])
        assert np.array_equal(train[16000:], profile[extra])
        audit.update(public_pool_queries=len(public), source_group_overlap=0)
    else:
        folder = Path(config["base"]["path"]).parent
        def source(name):
            path = folder / name
            return record(path, legacy_inputs[str(path)])
        def fvecs(name, n):
            return vectors(dict(path=source(name), format="fvecs", d=config["base"]["d"], n=n))
        router_train = fvecs("query.router_train.fvecs", 30000)
        official_test = fvecs("query.test.public100K.fvecs", 100000)
        valid = fvecs("query.validation.fvecs", 10000)
        router_truth = np.memmap(source("gt.router_train.ip.ivecs"), "<i4", "r").reshape(-1, 101)[extra]
        assert (router_truth[:, 0] == 100).all() and np.array_equal(truth[16000:], router_truth[:, 1:])
        assert np.array_equal(train[16000:], router_train[extra])
        assert not (keys(train[16000:]) & (keys(old) | keys(valid)))
        assert not (train_keys & keys(official_test))
        audit.update(public_pool_queries=len(official_test), added_validation_overlap=0,
                     added_original_fit_overlap=0)
    return audit


def prepare():
    locks = {}
    def record(path, expected):
        path = Path(path)
        if str(path) not in locks:
            verify(path, expected)
            locks[str(path)] = dict(bytes=path.stat().st_size, mtime_ns=path.stat().st_mtime_ns,
                                    resolved=str(path.resolve()), sha256=expected["sha256"])
        else:
            assert locks[str(path)]["sha256"] == expected["sha256"], path
        return path

    for source in (E251, E254, E255, E257):
        record(source / "seal.json", identity(source / "seal.json"))
    execution = read(historical(E255, "execution_freeze.json"))
    index_inputs = read(record(E255 / "inputs.json", execution[str(E255 / "inputs.json")]))
    legacy_inputs = read(historical(E251, "inputs.json"))
    for name, signature in execution.items():
        if name.endswith(".a") or name.endswith("/e254_frozen.inc"):
            record(name, signature)
    old257 = read(historical(E257, "execution_freeze.json"))
    compiler = record(E257 / "bin/benchmark", old257["bin/benchmark"])
    frozen_src = record(E257 / "src/benchmark.cpp", old257["src/benchmark.cpp"]).read_text()
    new_src = (ROOT / "src/benchmark.cpp").read_text()
    for name, end in (("void compile_table(", "void benchmark("), ("void routed(", None)):
        frozen_end = end or "void teacher_run("
        new_end = end or "void compile_table("
        assert frozen_src[frozen_src.index(name):frozen_src.index(frozen_end)] == (
            new_src[new_src.index(name):new_src.index(new_end)]
        )

    for ds, (_, n) in DATASETS.items():
        name = f"configs/{ds}.json"
        config = read(record(E255 / name, execution[str(E255 / name)]))
        other = [read(historical(d, name)) for d in (E251, E254)]
        teacher_config = read(historical(E251, f"configs/{ds}.teacher.json"))
        for key in ("base", "index", "router", "rows", "queries", "table", "grids"):
            assert all(c[key] == config[key] for c in (*other, teacher_config)), (ds, key)
        assert all(c["mixed_pool"] == config["mixed_pool"] for c in other)
        assert (config["cpu"], config["threads"], config["metric_id"], teacher_config["train_n"]) == (15, 1, 0, n)
        paths = [config["base"]["path"], config["index"], config["queries"]["path"], config["rows"], config["table"]]
        paths += [config["router"][key] for key in ("ids", "W", "graph")]
        paths += [str(Path(config["mixed_pool"]) / name) for name in ("B64.ids.i32", "B64.counts.i8")]
        for path in paths:
            record(path, index_inputs[path])
        old = f"models/{ds}"
        teacher_files = read(historical(E251, f"{old}/teacher_outputs.json"))
        for path, signature in teacher_files.items():
            record(path, signature)
        teacher = Path(teacher_config["output_dir"])
        assert read(teacher / "complete.json")["n"] == n
        train_path = historical(E251, f"{old}/train.f32")
        truth_path = historical(E251, f"{old}/train.gt.i32")
        extra_path = historical(E251, f"{old}/extra_rows.i32")
        for path in (train_path, truth_path, extra_path):
            record(path, legacy_inputs[str(path)])
        train = np.memmap(train_path, "<f4", "r").reshape(n, config["base"]["d"])
        truth = np.fromfile(truth_path, "<i4").reshape(n, 100)
        extra = np.fromfile(extra_path, "<i4")
        audit = audit_roles(ds, config, train, truth, extra, legacy_inputs, record)
        freeze(ROOT / "configs" / f"{ds}.roles.json", audit)
        assert truth.min() >= 0 and truth.max() < config["base"]["n"]
        assert (np.diff(np.sort(truth, axis=1), axis=1) > 0).all()
        events = reference.event_arrays(truth, teacher, reference.LEVELS, config["base"]["n"])
        for field, path in (("query", "token_queries.i32"), ("target", "token_targets.i32"),
                            ("routes", "raw/entry_ids.i32")):
            assert historical(E251, f"{old}/tokens/{path}").read_bytes() == events[field].tobytes()
        directory = ROOT / "models" / ds
        reference.save_events(directory / "events", events)
        labels = directory / "hubs.i32"
        reference.native_b32_labels(config["table"]).tofile(labels)
        for method, objective in (("Greedy64", "greedy"), ("Freq64", "frequency")):
            comp_cfg = ROOT / "configs" / f"{ds}.{method}.json"
            output = directory / method
            freeze(comp_cfg, dict(base_n=config["base"]["n"], capacity=64, method=method,
                                  events=str(directory / "events"), hubs=str(labels),
                                  objective=objective, output_dir=str(output)))
            if not (output / "complete.json").exists():
                stage(ds, method, "compile", comp_cfg, compiler)
        for key in ("gate_router", "hnsw", "ef_grids"):
            config.pop(key)
        config.update(output_dir=str(ROOT / "data" / ds), banks={
            "Mixed64": config["mixed_pool"], "Greedy64": str(directory / "Greedy64")
        })
        freeze(ROOT / "configs" / f"{ds}.formal.json", config)
        print(f"{ds}: train/eval roles and frozen teacher events verified", flush=True)
    return locks


def main():
    assert os.sched_getaffinity(0) == {15}
    with (ROOT / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        locks = prepare()
        freeze(ROOT / "inputs.json", locks)
        binary = ROOT / "bin/benchmark"
        files = [binary, ROOT / "protocol.md", ROOT / "inputs.json", ROOT / "src/benchmark.cpp",
                 ROOT / "scripts/run.py", ROOT / "scripts/build.sh", *ROOT.glob("configs/*.json"),
                 *[p for p in (ROOT / "models").rglob("*") if p.is_file()]]
        freeze(ROOT / "execution_freeze.json", {str(p.relative_to(ROOT)): identity(p) for p in files})
        counts = {}
        for ds in DATASETS:
            cfg = ROOT / "configs" / f"{ds}.formal.json"
            result = ROOT / "data" / ds / "complete.json"
            if not result.exists():
                stage(ds, "formal", "formal", cfg, binary)
            info = read(result)
            expected = len(METHODS) * sum(map(len, read(cfg)["grids"].values()))
            assert (info["status"], info["points"], info["batches"], info["public_GT_read"]) == (
                "PASS_E260_FORMAL", expected, 2 * expected, False
            )
            counts[ds] = expected
        for path, signature in locks.items():
            verify(path, signature, check_hash=False)
        for path, signature in read(ROOT / "execution_freeze.json").items():
            verify(ROOT / path, signature)
        write(ROOT / "timing_complete.json", dict(status="PASS_E260_TIMING", datasets=counts,
              points=sum(counts.values()), batches=2 * sum(counts.values()), public_GT_read=False))


if __name__ == "__main__":
    main()
