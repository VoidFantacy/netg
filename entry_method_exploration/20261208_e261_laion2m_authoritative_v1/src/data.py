"""Prepare the unpaired raw-IP LAION-2M split and exact labels."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import time

import numpy as np

RUN = Path(__file__).resolve().parents[1]
ROOT = RUN.parents[1]
DATA = RUN / "data"
N, D, FIT, TRAIN, TEST = 2_000_000, 512, 19_353, 24_192, 3_072
SEED = 20261208
SOURCE = RUN / "downloads"
SHAPE = (1_000_448, D)
WEBVID = ROOT / "benches/datasets/WebVid2.5M_light_v1/source/webvid.query.10k.fbin"


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(value, indent=2) + "\n")
    partial.replace(path)


def fbin(path, dtype="<f4"):
    with open(path, "rb") as stream:
        n, d = struct.unpack("<II", stream.read(8))
    if path.stat().st_size != 8 + n * d * np.dtype(dtype).itemsize:
        raise ValueError(f"Invalid size for {path}")
    return np.memmap(path, dtype=dtype, mode="r", offset=8, shape=(n, d))


def save(path, data):
    partial = path.with_suffix(".partial")
    with partial.open("wb") as stream:
        stream.write(struct.pack("<II", *data.shape))
        data.tofile(stream)
    partial.replace(path)


def exact_sha(path, expected=None):
    digest = sha(path)
    if expected is not None and digest != expected:
        raise ValueError(f"SHA-256 disagreement for {path}")
    return digest


def norms(values):
    return {"mean": float(values.mean(dtype="float64")),
            "std": float(values.std(dtype="float64")),
            "quantiles": dict(zip(["min", "p01", "p05", "p50", "p95", "p99", "max"],
                                  np.quantile(values, [0, .01, .05, .5, .95, .99, 1]).tolist()))}


def shard(name):
    data = np.load(SOURCE / name, mmap_mode="r", allow_pickle=False)
    assert data.shape == SHAPE and data.dtype == np.dtype("<f2") and data.flags.c_contiguous
    return data


def prepare():
    manifest = DATA / "data_manifest.json"
    if manifest.exists():
        return
    started = time.monotonic()
    names = ("img_emb_0.npy", "img_emb_1.npy", "text_emb_2.npy")
    checksums = dict(line.split()[::-1] for line in (RUN / "logs/source_sha256.txt").read_text().splitlines())
    sources = {name: {"shape": SHAPE, "dtype": "float16", "source_sha256": exact_sha(
        SOURCE / name, checksums["downloads/" + name]),
        "bytes": (SOURCE / name).stat().st_size} for name in names}

    norm = np.empty(N, dtype="<f4")
    counts = {}
    base_hash = hashlib.sha256()
    n = 0
    partial = DATA / "base.partial"
    with partial.open("wb") as output:
        header = struct.pack("<II", N, D)
        output.write(header)
        base_hash.update(header)
        with (DATA / "base_source_rows.i32").open("wb") as rows:
            for shard_id, name in enumerate(names[:2]):
                raw = shard(name)
                first = n
                scanned = invalid = 0
                for lo in range(0, len(raw), 8192):
                    x = np.asarray(raw[lo:lo + 8192], dtype="<f4")
                    ok = np.isfinite(x).all(1) & np.any(x != 0, axis=1)
                    take = np.flatnonzero(ok)[:N - n]
                    scanned += len(x) if n + len(take) < N else int(take[-1]) + 1
                    invalid += int((~ok[:len(x) if n + len(take) < N else take[-1] + 1]).sum())
                    x = x[take]
                    coords = np.empty((len(take), 2), dtype="<i4")
                    coords[:, 0] = shard_id
                    coords[:, 1] = lo + take
                    coords.tofile(rows)
                    x.tofile(output)
                    base_hash.update(memoryview(x))
                    norm[n:n + len(x)] = np.linalg.norm(x, axis=1)
                    n += len(x)
                    if n == N:
                        break
                counts[name] = {"selected": n - first, "scanned": scanned, "invalid": invalid}
    if n != N:
        raise ValueError(f"Only {n} legal image rows in the two specified shards")
    base_path = DATA / "base.fbin"
    partial.replace(base_path)
    exact_sha(base_path, base_hash.hexdigest())

    raw = shard(names[2])
    webvid = fbin(WEBVID)
    assert webvid.shape == (10_000, D)
    webvid_bytes = {row.tobytes() for row in webvid}
    seen = set()
    rows, selected = [], []
    rejected = {"invalid": 0, "duplicates": 0, "webvid_identical": 0}
    for i in np.random.default_rng(SEED).permutation(len(raw)):
        x = np.asarray(raw[i], dtype="<f4")
        if not np.isfinite(x).all() or not np.any(x):
            rejected["invalid"] += 1
            continue
        key = x.tobytes()
        if key in seen:
            rejected["duplicates"] += 1
            continue
        if key in webvid_bytes:
            rejected["webvid_identical"] += 1
            continue
        seen.add(key)
        rows.append(i)
        selected.append(x)
        if len(rows) == TRAIN + TEST:
            break
    assert len(rows) == len(set(rows)) == len(seen) == TRAIN + TEST and not seen & webvid_bytes
    selected = np.asarray(selected, dtype="<f4")
    query_splits = {"train": (0, TRAIN), "test": (TRAIN, TRAIN + TEST)}
    generated = {base_path.name: base_hash.hexdigest()}
    for name, (lo, hi) in query_splits.items():
        path = DATA / (name + ".fbin")
        save(path, selected[lo:hi])
        assert np.array_equal(fbin(path).view("<u4"), selected[lo:hi].view("<u4"))
        digest = hashlib.sha256(struct.pack("<II", hi - lo, D) + selected[lo:hi].tobytes()).hexdigest()
        generated[path.name] = exact_sha(path, digest)
    source_rows = DATA / "text_source_rows.i32"
    np.asarray(rows, dtype="<i4").tofile(source_rows)
    for path in (source_rows, DATA / "base_source_rows.i32"):
        generated[path.name] = exact_sha(path)
    write_json(manifest, {"dataset": "LAION-2M", "metric": "raw_ip", "N": N, "d": D,
                          "sources": sources, "base": counts, "query_seed": SEED,
                          "text_shard": 2, "query_rejected": rejected,
                          "roles": {"fit": [0, FIT], "calibration": [FIT, TRAIN], "test": [TRAIN, TRAIN + TEST]},
                          "WebVid_public_query_path": str(WEBVID), "WebVid_public_sha256": sha(WEBVID),
                          "test_train_intersection": 0, "WebVid_public_intersection": len(webvid_bytes & seen),
                          "norms": {"base": norms(norm), "train": norms(np.linalg.norm(selected[:TRAIN], axis=1)),
                                    "test": norms(np.linalg.norm(selected[TRAIN:], axis=1))},
                          "sha256": generated, "seconds": time.monotonic() - started})
    for name in names:
        (SOURCE / name).unlink()
    print(f"Data verified and downloaded shards removed: {counts}", flush=True)


def ground_truth():
    import faiss
    import resource

    manifest = DATA / "gt_manifest.json"
    if manifest.exists():
        return
    started = time.monotonic()
    faiss.omp_set_num_threads(16)
    assert faiss.omp_get_max_threads() == 16
    base = fbin(DATA / "base.fbin")
    assert base.shape == (N, D)
    index = faiss.IndexFlatIP(D)
    index.add(base)
    rec = {"method": "Faiss IndexFlatIP", "faiss_version": faiss.__version__, "threads": 16,
           "query_batch_cap": 4096, "scipy_or_approximation": False, "roles": {}}
    for split in ("train", "test"):
        queries = fbin(DATA / f"{split}.fbin")
        labels = np.empty((len(queries), 100), dtype="<i4")
        scores = np.empty(labels.shape, dtype="<f4")
        start = time.monotonic()
        for lo in range(0, len(queries), 4096):
            hi = min(lo + 4096, len(queries))
            value, indices = index.search(queries[lo:hi], 100)
            assert np.isfinite(value).all() and indices.min() >= 0 and indices.max() < N
            assert np.all(np.diff(value, axis=1) <= 0)
            assert np.all(np.diff(np.sort(indices, axis=1), axis=1) > 0)
            labels[lo:hi], scores[lo:hi] = indices, value
            print(split, hi, len(queries), time.monotonic() - start, flush=True)
        path, score_path = DATA / f"{split}.gt.bin", DATA / f"{split}.gt_scores.fbin"
        save(path, labels)
        save(score_path, scores)
        rec["roles"][split] = {"n": len(queries), "sha256": sha(path), "score_sha256": sha(score_path),
                                "seconds": time.monotonic() - start}
    rec["seconds"] = time.monotonic() - started
    rec["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    assert rec["peak_rss_kib"] * 1024 < 40_000_000_000
    write_json(manifest, rec)


if __name__ == "__main__":
    {"prepare": prepare, "gt": ground_truth}[sys.argv[1]]()
