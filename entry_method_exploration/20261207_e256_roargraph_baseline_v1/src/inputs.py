"""Bind upstream build inputs to the frozen E255/Mixed64 experiments."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTS = ROOT.parent
REPO = EXPERIMENTS.parent
E255 = EXPERIMENTS / "20261207_e255_paper_main_baselines_v1"
E251 = EXPERIMENTS / "20261123_b64_four_dataset_retest_v1"
E213 = EXPERIMENTS / "20261121_span4_gt10_b32_nsg_gate_v1"
DATASETS = {
    "coco": ("COCO", "20261123_coco_b64_multibudget_training_v1"),
    "flickr30k": ("Flickr30k", E251.name),
    "webvid2_5m_light_v1": ("WebVid 2.5M", "20261123_b64_multibudget_training_v1"),
    "yandex_t2i_official10M_ip_v1": ("Yandex first10M", E251.name),
}


def read(path):
    return json.loads(Path(path).read_text())


def write(path, obj):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(obj, indent=2) + "\n")
    temp.replace(path)


def digest(path):
    with Path(path).open("rb") as stream:
        checksum = hashlib.sha256()
        for block in iter(lambda: stream.read(2**22), b""):
            checksum.update(block)
    return checksum.hexdigest()


def verify(path, expected):
    st = Path(path).stat()
    assert st.st_size == expected.get("size", expected.get("bytes")), path
    if "mtime_ns" in expected:
        assert st.st_mtime_ns == expected["mtime_ns"], path
    if "resolved" in expected:
        assert str(Path(path).resolve()) == expected["resolved"], path
    if expected.get("sha256"):
        assert digest(path) == expected["sha256"], path


def from_seal(root, names):
    seal = read(root / "seal.json")
    assert seal["status"].startswith("SEALED_"), root
    for name in names:
        verify(root / name, seal["files"][name])


def config(dataset):
    from_seal(E255, ["protocol.md", "execution_freeze.json"])
    execution = read(E255 / "execution_freeze.json")
    for path in (E255 / "inputs.json", E255 / "configs" / f"{dataset}.json"):
        verify(path, execution[str(path)])
    c = read(E255 / "configs" / f"{dataset}.json")
    assert c["metric_id"] == 0 and c["threads"] == 1 and c["cpu"] == 15
    assert c["eval_n"] == 3072 and c["queries"]["row_start"] == 0
    locked = read(E255 / "inputs.json")
    for path in (c["base"]["path"], c["queries"]["path"], c["rows"]):
        verify(path, locked[path])
    return c


def vectors(spec):
    n, d = spec["n"], spec["d"]
    if spec["format"] == "raw_f32":
        return np.memmap(spec["path"], "<f4", "r", shape=(n, d))
    assert spec["format"] == "fvecs"
    packed = np.memmap(spec["path"], "<i4", "r", shape=(n, d + 1))
    assert np.all(packed[:, 0] == d), spec["path"]
    return packed[:, 1:].view("<f4")


def convert(path, matrix):
    """Write an 8-byte row/width header and the original row-major payload."""
    n, d = matrix.shape
    checksum = hashlib.sha256()
    temp = path.with_suffix(".part")
    with temp.open("wb") as stream:
        header = struct.pack("<II", n, d)
        stream.write(header)
        checksum.update(header)
        for start in range(0, n, 16384):
            block = np.ascontiguousarray(matrix[start:start + 16384])
            assert np.isfinite(block).all(), path
            stream.write(memoryview(block).cast("B"))
            checksum.update(block)
    assert temp.stat().st_size == n*d*matrix.dtype.itemsize + 8
    temp.replace(path)
    return dict(bytes=path.stat().st_size, sha256=checksum.hexdigest())


def public_queries(c):
    rows = np.fromfile(c["rows"], "<i4")
    assert len(rows) == 3072 and np.all(np.diff(rows) > 0)
    assert 0 <= rows[0] <= rows[-1] < c["queries"]["n"]
    return rows, vectors(c["queries"])[rows]


def prep_build(dataset, c, scope):
    start = time.monotonic()
    source = EXPERIMENTS / DATASETS[dataset][1]
    if source == E251:
        files = [f"models/{dataset}/{name}" for name in ("train.f32", "train.gt.i32", "roles.json")]
    else:
        files = [f"models/train/{name}" for name in ("queries.f32", "gt.i32", "roles.json")]
    from_seal(source, files)
    role = read(source / files[2])
    n, d, nq = c["base"]["n"], c["base"]["d"], role["n"]
    assert nq == (20096 if dataset in ("coco", "flickr30k") else 24192)
    fit = vectors(dict(path=source/files[0], format="raw_f32", n=nq, d=d))
    gt = np.memmap(source/files[1], "<i4", "r", shape=(nq, 100))
    assert gt.min() >= 0 and gt.max() < n and np.all(np.diff(np.sort(gt, axis=1), axis=1) > 0)
    rows, eval_query = public_queries(c)
    fit_keys = {row.tobytes() for row in fit}
    intersection = sum(row.tobytes() in fit_keys for row in eval_query)
    assert intersection == 0, (dataset, intersection)
    records = {
        "base.fbin": convert(scope/"base.fbin", vectors(c["base"])),
        "train.fbin": convert(scope/"train.fbin", fit),
        "train.gt.bin": convert(scope/"train.gt.bin", gt),
    }
    write(scope/"build_inputs.json", dict(
        dataset=dataset, base=c["base"], train_source=str(source), source_files=files,
        train_roles=role, n=n, d=d, train_queries=nq, training_topk=100,
        formal_rows_path=c["rows"], formal_rows_sha256=digest(c["rows"]),
        formal_queries_sha256=hashlib.sha256(eval_query).hexdigest(),
        unique_training_vectors=len(fit_keys), exact_eval_train_overlap=intersection,
        converted=records, prepare_seconds=time.monotonic()-start,
    ))


def main():
    dataset, stage = sys.argv[1:]
    c = config(dataset)
    scope = ROOT / "data" / dataset
    scope.mkdir(parents=True, exist_ok=True)
    if stage == "build":
        prep_build(dataset, c, scope)
    else:
        assert stage == "search" and (scope/"roar.index").is_file()
        _, query = public_queries(c)
        assert hashlib.sha256(query).hexdigest() == read(scope/"build_inputs.json")["formal_queries_sha256"]
        write(scope/"eval_input.json", convert(scope/"eval.fbin", query))


if __name__ == "__main__":
    main()
