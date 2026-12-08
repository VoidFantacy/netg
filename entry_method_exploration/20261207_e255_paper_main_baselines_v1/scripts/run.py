"""Run E255 offline builds and CPU15 formal timing in sequence."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

from setup import DATASETS, E97, ROOT, config, digest, read, verify, write

ENV = os.environ | {f"{key}_NUM_THREADS": "1" for key in ("OMP", "OPENBLAS", "BLAS", "MKL", "NUMEXPR")}
ENV.update(OMP_DYNAMIC="FALSE", PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(ROOT / "tmp"))

def stage(ds, name, argv, env):
    suffix = time.time_ns()
    log = ROOT / "logs" / f"{ds}.{name}.{suffix}.log"
    print(f"{ds} {name} started", flush=True)
    start = time.monotonic()
    with log.open("x") as stream:
        subprocess.run(argv, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, check=True)
    elapsed = time.monotonic() - start
    write(log.with_suffix(".json"), dict(argv=list(map(str, argv)), elapsed_seconds=elapsed,
                                         threads={k: v for k, v in env.items() if k.endswith("_NUM_THREADS")}))
    print(f"{ds} {name} completed in {elapsed:.2f}s", flush=True)

def freeze():
    e97_lock = read(E97 / "reviews/frozen_models.json")["protected"]
    for ds in DATASETS:
        c = read(config(ds))
        if c["metric_id"] == 1:
            for key in ("W", "ids"):
                path = c["gate_router"][key]
                verify(path, e97_lock[path])
    files = [*ROOT.glob("configs/*.json"), *ROOT.glob("src/*"),
             ROOT / "scripts/run.py", ROOT / "scripts/setup.py", ROOT / "protocol.md",
             ROOT / "inputs.json", ROOT / "bin/benchmark", ROOT / "bin/hnsw_build",
             ROOT.parent / "20261120_span4_production_default_v1/release/libACSG.a",
             ROOT.parent.parent / "build/faiss/faiss/libfaiss.a",
             ROOT.parent.parent / "build/MRNN_Descent/libmrnndescent.a"]
    lock = ROOT / "execution_freeze.json"
    if not lock.exists():
        write(lock, {str(f): dict(bytes=f.stat().st_size, sha256=digest(f)) for f in sorted(files)})
    for f, expected in read(lock).items():
        verify(f, expected)

def suite():
    freeze()
    for ds in DATASETS:
        c = read(config(ds))
        index = Path(c["hnsw"])
        build = Path(str(index) + ".json")
        if not build.exists():
            stage(ds, "build", [ROOT / "bin/hnsw_build", ROOT / "configs" / f"{ds}.build.json"],
                  ENV | {"OMP_NUM_THREADS": "16"})
        receipt = read(build)
        assert (receipt["M"], receipt["efConstruction"], receipt["N"], receipt["d"],
                receipt["metric_id"], receipt["index_bytes"]) == (
                    32, 200, c["base"]["n"], c["base"]["d"], c["metric_id"], index.stat().st_size)
        final = Path(c["output_dir"]) / "complete.json"
        if not final.exists():
            stage(ds, "formal", ["taskset", "-c", "15", ROOT / "bin/benchmark", config(ds)], ENV)
        result = read(final)
        num = (5 if c["metric_id"] == 0 else 2)*sum(map(len, c["grids"].values()))
        num += sum(map(len, c["ef_grids"].values()))
        assert (result["status"], result["points"], result["batches"], result["public_GT_read"]) == (
            "PASS_E255_FORMAL", num, num*2, False)
        print(f"{ds} verified {num} points / {num*2} batches", flush=True)
        if ds == "yandex_t2i_official10M_ip_v1":
            write(ROOT / "priority_timing_complete.json", dict(
                datasets=list(DATASETS)[:5], finished_unix=time.time()))
    for path, expected in read(ROOT / "inputs.json").items():
        stat = Path(path).stat()
        assert (stat.st_size, stat.st_mtime_ns, str(Path(path).resolve())) == (
            expected["bytes"], expected["mtime_ns"], expected["resolved"]), path
    points = sum(read(Path(read(config(ds))["output_dir"]) / "complete.json")["points"] for ds in DATASETS)
    write(ROOT / "timing_complete.json", dict(status="PASS_E255_TIMING", datasets=list(DATASETS),
                                               points=points, batches=2*points))

if __name__ == "__main__":
    with (ROOT / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # The first five offline builds may already have been started in a separate process.
        if len(sys.argv) == 2:
            pid = int(sys.argv[1])
            while Path(f"/proc/{pid}/stat").is_file():
                try:
                    if Path(f"/proc/{pid}/stat").read_text().split(") ")[-1].startswith("Z "):
                        break
                except FileNotFoundError:
                    break
                time.sleep(5)
        suite()
