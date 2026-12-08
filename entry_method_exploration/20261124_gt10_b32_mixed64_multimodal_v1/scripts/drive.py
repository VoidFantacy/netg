"""Time the frozen E251 raw-IP matrix with its pure GT10 control."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
E251 = X / "20261123_b64_four_dataset_retest_v1"
E213 = X / "20261121_span4_gt10_b32_nsg_gate_v1"
sys.path.append(str(X / "20261122_b32_b64_two_tower_v1" / "scripts"))
from run import ENV, RAW, digest, lock, read, verify, write

COCO, FLICKR, WEBVID, YANDEX = DATASETS = (
    "coco", "flickr30k", "webvid2_5m_light_v1", "yandex_t2i_official10M_ip_v1"
)
NAMES = dict(zip(DATASETS, ("COCO", "Flickr30k", "WebVid 2.5M", "Yandex first10M")))
METHODS = ("GT10", "B32", "Mixed64")
POINTS, BATCHES, N = 465, 930, 3072
PRIMARY = {(COCO, 1): 99, (COCO, 100): 97, (FLICKR, 1): 99.5, (FLICKR, 100): 97.5,
           (WEBVID, 1): 84, (WEBVID, 100): 75.5, (YANDEX, 1): 92, (YANDEX, 100): 90}


def config(ds):
    return ROOT / "configs" / f"{ds}.json"


def prepare():
    seal = read(E251 / "seal.json")["files"]

    def frozen(path):
        ref = seal[str(path.relative_to(E251))]
        assert path.stat().st_size == ref["bytes"] and digest(path) == ref["sha256"], path
        return path

    verify(frozen(E251 / "inputs.json"))
    build = frozen(E251 / "bin/build.json")
    argv = [s.replace(str(E251), str(ROOT)) for s in read(build)["argv"]]
    build_path = ROOT / "bin/build.json"
    write(build_path, dict(argv=argv))
    with (ROOT / "logs/build.log").open("x") as log:
        subprocess.run(argv, env=ENV, stdout=log, stderr=subprocess.STDOUT, check=True)
    truth = E213 / "gt_eval.json"
    assert digest(truth) == read(E213 / "seal.json")["experiment_files"]["gt_eval.json"]["sha256"]
    files = [E251 / "seal.json", E251 / "inputs.json", frozen(E251 / "src/benchmark.cpp"), build,
             ROOT / "src/benchmark.cpp", ROOT / "bin/benchmark", build_path, Path(__file__).resolve(),
             ROOT / "protocol.md", truth, *[Path(s) for s in argv if s.endswith(".a")]]
    points = 0
    for ds in DATASETS:
        prev = frozen(E251 / "configs" / f"{ds}.json")
        target = frozen(E251 / "configs" / f"{ds}.targets.json")
        c = read(prev)
        assert c["metric_id"] == 0 and c["threads"] == 1 and c["cpu"] == 15 and c["mixed_pool"]
        c.pop("pool_dir")
        c.update(output_dir=str(ROOT / "data" / ds), eval_n=N)
        write(config(ds), c)
        files.extend((config(ds), prev, target, Path(c["rows"]), Path(c["table"])))
        files.extend(Path(c["mixed_pool"]) / name for name in ("B64.ids.i32", "B64.counts.i8", "complete.json"))
        points += len(METHODS) * sum(map(len, c["grids"].values()))
    assert points == POINTS
    lock(ROOT / "inputs.json", files)


def formal():
    verify(ROOT / "inputs.json")
    for ds in DATASETS:
        c = read(config(ds))
        receipt = Path(c["output_dir"]) / "complete.json"
        if not receipt.is_file():
            with (ROOT / "logs" / f"{ds}.formal.log").open("x") as log:
                subprocess.run(["taskset", "-c", "15", str(ROOT / "bin/benchmark"), str(config(ds))],
                               env=ENV, stdout=log, stderr=subprocess.STDOUT, check=True)
        result = read(receipt)
        n = 3 * sum(map(len, c["grids"].values()))
        assert (result["status"], result["points"], result["batches"], result["qualified_queries"],
                result["public_GT_read"]) == ("PASS_E254_FORMAL", n, n*2, n*256, False)
        print(ds, result["points"], "points,", result["batches"], "batches verified", flush=True)
    verify(ROOT / "inputs.json")
    verify(E251 / "inputs.json")
    write(ROOT / "timing_complete.json", dict(status="PASS_E254_TIMING", datasets=DATASETS, points=POINTS, batches=BATCHES))


if __name__ == "__main__":
    {"prepare": prepare, "formal": formal}[sys.argv[1]]()
