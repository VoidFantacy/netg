"""Bind the E255 runner to the read-only historical experiment assets."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
REPO = X.parent
E253 = X / "20261123_gt10_b32_mixed64_classical_v1"
E254 = X / "20261124_gt10_b32_mixed64_multimodal_v1"
E213 = X / "20261121_span4_gt10_b32_nsg_gate_v1"
E252 = X / "20261123_b64_classical_retest_v1"
E251 = X / "20261123_b64_four_dataset_retest_v1"
E97 = X / "20260915_gate_l2_r1_r100_v1"
DATASETS = {
    "coco": ("COCO", E254),
    "flickr30k": ("Flickr30k", E254),
    "gist1m_l2_v1": ("GIST1M", E253),
    "webvid2_5m_light_v1": ("WebVid 2.5M", E254),
    "yandex_t2i_official10M_ip_v1": ("Yandex first10M", E254),
    "deep10m_l2_v1": ("Deep10M", E253),
    "sift10m_bigann_l2_v1": ("BIGANN-SIFT10M", E253),
}
# Predeclared efSearch grid. Public labels are used only by post-timing scoring.
EF = {
    "1": [4, 8, 12, 16, 24, 32, 48, 64, 80, 100, 128, 160, 200, 256, 320, 400, 512, 640, 800, 1024, 1280, 1600, 2048],
    "100": [100, 104, 112, 120, 128, 144, 160, 176, 192, 208, 224, 256, 288, 320, 384, 448, 512, 640, 768, 896, 1024, 1280, 1600, 2048],
}

def read(path):
    return json.loads(Path(path).read_text())

def write(path, obj):
    path = Path(path)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(obj, indent=2) + "\n")
    temp.replace(path)

def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(2**22), b""):
            h.update(chunk)
    return h.hexdigest()

def verify(path, expected):
    path = Path(path)
    assert path.stat().st_size == expected.get("size", expected.get("bytes")), path
    if "resolved" in expected:
        assert str(path.resolve()) == expected["resolved"], path
    if "mtime_ns" in expected:
        assert path.stat().st_mtime_ns == expected["mtime_ns"], path
    if "sha256" in expected:
        assert digest(path) == expected["sha256"], path

def config(ds):
    return ROOT / "configs" / f"{ds}.json"

def setup():
    ancestors = {E253: E252, E254: E251}
    locks = {}
    for root, ancestor in ancestors.items():
        seal = read(root / "seal.json")["files"]
        verify(root / "inputs.json", seal["inputs.json"])
        locks[root] = read(ancestor / "inputs.json") | read(root / "inputs.json")
    gate_lock = read(E213 / "input_freeze.json")["files"]
    frozen = {}
    for ds, (_, root) in DATASETS.items():
        seal = read(root / "seal.json")["files"]
        source = root / "configs" / f"{ds}.json"
        verify(source, seal[str(source.relative_to(root))])
        verify(root / "analysis/targets.csv", seal["analysis/targets.csv"])
        c = read(source)
        if root == E254:
            g = E213 / "configs" / f"{ds}.json"
            verify(g, read(E213 / "seal.json")["experiment_files"][str(g.relative_to(E213))])
            gc = read(g)
            assert gc["index"] == c["index"] and gc["base"] == c["base"], ds
            gate = gc["gate_router"]
        else:
            gate = dict(name="gate", gate=True, route_order="heap_pop", allow_build=False,
                        ids=str(E97 / "inputs" / ds / "gate.ids.i32"),
                        W=str(E97 / "models" / ds / "gate_disjoint_labels_v1/W.f32"),
                        graph=str(E97 / "results" / ds / "k100/GATE.hnsw"))
        assets = [c["base"]["path"], c["index"], c["queries"]["path"], c["rows"], c["table"]]
        assets += [c["router"][k] for k in ("ids", "W", "graph")]
        assets += [str(Path(c["mixed_pool"]) / n) for n in ("B64.ids.i32", "B64.counts.i8")]
        for path in assets:
            verify(path, locks[root][path])
        for key in ("ids", "W", "graph"):
            path = gate[key]
            if root == E254:
                verify(path, gate_lock[path])
            assets.append(path)
        for path in assets:
            p = Path(path)
            frozen[path] = dict(bytes=p.stat().st_size, resolved=str(p.resolve()),
                                mtime_ns=p.stat().st_mtime_ns, sha256=digest(p))
        hnsw = ROOT / "indices" / f"{ds}.faiss"
        c.update(gate_router=gate, hnsw=str(hnsw), ef_grids=EF,
                 output_dir=str(ROOT / "data" / ds))
        write(config(ds), c)
        write(ROOT / "configs" / f"{ds}.build.json",
              dict(base=c["base"], metric_id=c["metric_id"], output=str(hnsw), threads=16))
        print(f"verified {ds}", flush=True)
    write(ROOT / "inputs.json", frozen)

if __name__ == "__main__":
    setup()
