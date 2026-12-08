"""Fit E261's two GT10 families and the E255-compatible GATE router."""
import importlib.util
import sys
import subprocess
import os
import time

import numpy as np

from data import RUN, ROOT, DATA, N, D, FIT, TRAIN, fbin, sha, write_json

E97 = ROOT / "entry_method_exploration/20260915_gate_l2_r1_r100_v1"
MODELS = RUN / "models"
INPUTS = RUN / "inputs/laion2m"
GT10 = MODELS / "gt10"
GATE = MODELS / "laion2m/gate_disjoint_labels_v1"


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def gt10():
    import faiss

    faiss.omp_set_num_threads(16)
    GT10.mkdir(parents=True, exist_ok=True)
    ready = GT10 / "complete.json"
    if ready.exists():
        return
    start = time.monotonic()
    ref = module("qgt_reference", E97 / "sources/fast_builder.py")
    norm = ref.normalize
    base = fbin(DATA / "base.fbin")
    q = np.asarray(fbin(DATA / "train.fbin")[:FIT])
    gt = fbin(DATA / "train.gt.bin", "<i4")[:FIT]
    t = time.monotonic()
    ids, details = ref.choose_unique_gt_hubs(q, gt, 815, 20260828, 25)
    assert len(ids) == 815 and np.all(np.diff(ids) > 0)
    ids.tofile(GT10 / "ids.i32")
    qgt_s = time.monotonic() - t
    x = norm(np.asarray(base[ids]))
    q = norm(q)
    temperature_scores = norm(np.asarray(base[gt[:, 0]])) @ x.T
    top = np.partition(temperature_scores, -2, axis=1)[:, -2:]
    temperature = max(float(np.median(top.max(axis=1)-top.min(axis=1))), 1e-4)
    del temperature_scores
    a_hard = np.zeros((len(q), len(ids)), dtype="float64")
    a_soft = np.zeros_like(a_hard)
    for rank in range(10):
        for lo in range(0, len(q), 4096):
            hi = min(lo + 4096, len(q))
            s = norm(np.asarray(base[gt[lo:hi, rank]])) @ x.T
            a_hard[np.arange(lo, hi), np.argmax(s, axis=1)] += .1
            z = s.astype("float64")
            z -= z.max(axis=1, keepdims=True)
            z /= temperature
            np.exp(z, out=z)
            z /= z.sum(axis=1, keepdims=True)
            a_soft[lo:hi] += z / 10
    for name, a in (("hard", a_hard), ("soft", a_soft)):
        assert np.max(np.abs(a.sum(axis=1) - 1)) < 1e-12
        sums = x.astype("float64") + a.T @ q.astype("float64")
        w = (sums / np.maximum(np.linalg.norm(sums, axis=1, keepdims=True), 1e-12)).astype("<f4")
        assert np.isfinite(w).all()
        w.tofile(GT10 / f"{name}.W.f32")
    write_json(ready, {"fit_train_rows": [0, FIT], "profile_GT_depth": 10, "QGT": details,
                       "QGT_seconds": qgt_s, "profile_seconds": time.monotonic() - start - qgt_s,
                       "total_seconds": time.monotonic() - start, "soft_temperature": temperature,
                       "sha256": {p.name: sha(p) for p in GT10.glob("*.f32")} |
                                 {"ids.i32": sha(GT10/"ids.i32")}})


def gate_features():
    sys.path.insert(0, str(E97 / "src"))
    import common

    common.RUN = RUN
    # Preserve the E97 numerical builder, using this run's own directory.
    INPUTS.mkdir(parents=True, exist_ok=True)
    manifest = INPUTS / "manifest.json"
    if not manifest.exists():
        q = fbin(DATA / "train.fbin")
        gt = fbin(DATA / "train.gt.bin", "<i4")
        roles = {"gate_train": (0, 10_000), "gate_monitor": (10_000, 11_024)}
        for name, (lo, hi) in roles.items():
            np.asarray(q[lo:hi]).tofile(INPUTS / f"{name}.f32")
            np.asarray(gt[lo:hi]).tofile(INPUTS / f"{name}.gt.i32")
        write_json(manifest, {"shape": [N, D], "metric_id": 0, "roles": roles,
                             "paths": {"index": str(RUN/"indices/acosp_nsg.json")},
                             "training_source": str(DATA/"train.fbin")})
    ready = INPUTS / common.GATE_FEATURE_READY
    if ready.exists():
        return
    base = fbin(DATA / "base.fbin")
    graph, stored, meta = common.nsg_map(RUN / "indices/acosp_nsg.json")
    assert base.shape == stored.shape == (N, D)
    for lo in range(0, N, 8192):
        assert np.array_equal(base[lo:lo+8192].view("<u4"), stored[lo:lo+8192].view("<u4"))
    t = time.monotonic()
    ids_file = INPUTS / "gate.ids.i32"
    if not ids_file.exists():
        km = module("gate_hbkm", E97 / "sources/kmeans.py")
        from resume_hbkm import hbkm
        clusters = hbkm(km, base, INPUTS / "hbkm_checkpoints")
        hubs, ids = km.extract_hub_nodes(base, clusters)
        np.asarray(hubs, dtype="<f4").tofile(INPUTS / "gate.hubs.f32")
        np.asarray(ids, dtype="<i4").tofile(ids_file)
        write_json(INPUTS/"hbkm.json", {"seconds": time.monotonic()-t, "seed": 42, "k1": 32, "k2": 16,
                                       "max_iters": 20, "source": str(E97/"sources/kmeans.py")})
    ids = np.fromfile(ids_file, "<i4")
    hubs = np.fromfile(INPUTS / "gate.hubs.f32", "<f4").reshape(512, D)
    assert len(np.unique(ids)) == 512 and np.array_equal(base[ids], hubs)

    class Graph:
        def __len__(self):
            return len(graph)

        def __getitem__(self, row):
            ids = graph[row]
            return ids[(ids >= 0) & (ids < len(graph))]

    sg = module("gate_subgraph", E97 / "sources/subgraph2json.py")
    sg.compute_dynamic_sample_size = lambda *args: 10
    sub = INPUTS / "subgraphs_release10_v2"
    sub.mkdir(exist_ok=True)
    wrapped_graph = Graph()
    for h, node in enumerate(ids):
        dest = sub / f"{h}.json"
        if not dest.exists():
            write_json(dest, sg.sample_graph(int(node), wrapped_graph, base, 0, 0, False))
        if h % 64 == 0:
            print("GATE_SUBGRAPH", h, flush=True)
    target = INPUTS / "graph2vec_release10_v2"
    if not (target / "manifest.json").exists():
        subprocess.run([sys.executable, str(E97 / "sources/graph2vec_embed.py"), str(sub), str(target),
                        "--dimensions", str(D)], cwd=RUN, env=os.environ | {"PYTHONHASHSEED": "0"}, check=True)
    features = np.load(target / "graph2vec_embedding.npy", allow_pickle=False)
    assert features.shape == hubs.shape and np.isfinite(features).all()
    features.astype("<f4").tofile(INPUTS / common.GATE_GRAPH_FILE)
    write_json(ready, {"seconds": time.monotonic()-t, "sampling": "fixed10, five near and five far",
                       "graph": meta, "features_sha256": sha(INPUTS / common.GATE_GRAPH_FILE)})


def gate_train():
    sys.path.insert(0, str(E97 / "src"))
    import common
    common.RUN = RUN
    import train_gate
    train_gate.train("laion2m")


if __name__ == "__main__":
    {"gt10": gt10, "gate_features": gate_features, "gate_train": gate_train}[sys.argv[1]]()
