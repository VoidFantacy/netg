"""Audit sealed timing packets, score the locked query windows, and select measured targets."""
from collections import defaultdict
import csv
import hashlib
import math
from pathlib import Path
import struct

import numpy as np

from setup import DATASETS, E213, E252, E253, E254, ROOT, config, digest, read, verify, write

METHODS = ("NSG", "GATE", "HNSW", "GT10", "GT10+B32", "GT10+Mixed64")
BASELINES = ("NSG", "GATE", "HNSW", "GT10")
LABEL = {"GT10": "GT10", "B32": "GT10+B32", "Mixed64": "GT10+Mixed64"}
PACKETS = ("ids.i32", "distances.f32", "entry_ids.i32", "profile_distances.f32")
POINT_FIELDS = ("dataset", "metric", "method", "K", "param_L_or_ef", "recall", "qps_mean", "qps_r1", "qps_r2")

def write_csv(filename, rows, fields=None):
    path = ROOT / "analysis" / filename
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields or list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)

def read_csv(path):
    with Path(path).open(newline="") as stream:
        return list(csv.DictReader(stream))

def gt_rows(spec, physical, nbase):
    verify(spec["path"], {"size": spec["n"] * (101 if spec["format"] == "ivecs" else 100) *
                         (8 if spec["format"] == "raw_i64" else 4), "sha256": spec["expected_sha256"]})
    if spec["format"] == "ivecs":
        packed = np.memmap(spec["path"], "<i4", "r").reshape(spec["n"], 101)
        assert (packed[:, 0] == 100).all()
        dense = packed[:, 1:]
    else:
        dtype = "<i8" if spec["format"] == "raw_i64" else "<i4"
        dense = np.memmap(spec["path"], dtype, "r").reshape(spec["n"], 100)
        if "ivecs" in spec:
            assert digest(spec["ivecs"]) == spec["ivecs_sha256"]
            packed = np.memmap(spec["ivecs"], "<i4", "r").reshape(spec["n"], 101)
            assert (packed[:, 0] == 100).all() and np.array_equal(dense, packed[:, 1:])
    gt = np.asarray(dense[physical], dtype=np.int64)
    assert gt.min() >= 0 and gt.max() < nbase
    assert (np.diff(np.sort(gt, axis=1), axis=1) > 0).all()
    return gt

def packet(folder, n, k):
    chunks = [(folder / "raw" / name).read_bytes() for name in PACKETS]
    assert list(map(len, chunks)) == [4*n*k, 4*n*k, 12*n, 12*n], folder
    checksum = hashlib.sha256(struct.pack("<QQ", n, k))
    for chunk in chunks:
        checksum.update(chunk)
    checksum.update(bytes(n*16))
    return (np.frombuffer(chunks[0], "<i4").reshape(n, k),
            np.frombuffer(chunks[1], "<f4").reshape(n, k), checksum.hexdigest())

def batches(folder, method, k, param, n, checksum):
    data = [read(folder / f"round{rep}.json") for rep in range(2)]
    for rep, row in enumerate(data):
        assert (row["method"], row["K"], row["param"], row["n"], row["rep"], row["cpu"],
                row["threads"], row["sha256"]) == (method, k, param, n, rep, 15, 1, checksum), folder
        assert row["seconds"] > 0 and math.isclose(row["qps"], n/row["seconds"], rel_tol=1e-13)
    return data

def point(label, metric, method, k, param, hits, n, qps1, qps2):
    return dict(dataset=label, metric=metric, method=method, K=k, param_L_or_ef=param,
                recall=hits/(n*k), qps_mean=(qps1+qps2)/2, qps_r1=qps1, qps_r2=qps2)

def score_dataset(ds, gt_spec, old_points):
    label = DATASETS[ds][0]
    c = read(config(ds))
    folder = Path(c["output_dir"])
    cert = read(folder / "complete.json")
    ip = c["metric_id"] == 0
    metric = "raw-IP" if ip else "squared-L2"
    assert cert["backend"] == ("SPAN4" if ip else "scalar") and cert["hnsw"]
    n, nbase = c["eval_n"], c["base"]["n"]
    physical = np.fromfile(c["rows"], "<i4")
    assert physical.shape == (n,) and (np.diff(physical) > 0).all()
    assert 0 <= physical[0] and physical[-1] < gt_spec["n"]
    truth = gt_rows(gt_spec, physical, nbase)
    offsets = nbase*np.arange(n, dtype=np.int64)[:, None]
    points, exact_hits, padding = [], {}, []
    parity_count, e213_parity, wall_seconds = 0, 0, 0.0
    for k in (1, 100):
        gt = truth[:, :k]
        gt_keys = np.sort((gt+offsets).ravel())
        l_grid, ef_grid = (c[key][str(k)] for key in ("grids", "ef_grids"))
        allowed = ("NSG", "GATE", "GT10", "B32", "Mixed64") if ip else ("NSG", "GATE")
        for param in sorted(set(l_grid) | set(ef_grid)):
            methods = tuple(allowed if param in l_grid else ()) + (("HNSW",) if param in ef_grid else ())
            group = folder / f"K{k}_P{param}"
            assert read(group / "complete.json") == {"points": len(methods), "batches": len(methods)*2}
            orders = []
            for method in methods:
                raw = group / method
                ids, distances, sha = packet(raw, n, k)
                rounds = batches(raw, method, k, param, n, sha)
                assert np.all((-1 if method == "HNSW" else 0) <= ids) and np.all(ids < nbase)
                valid = ids >= 0
                assert np.isfinite(distances[valid]).all()
                if method == "HNSW" and not valid.all():
                    padding.append(dict(dataset=label, K=k, efSearch=param, missing=int((~valid).sum())))
                sorted_ids = np.sort(ids, axis=1)
                assert not ((np.diff(sorted_ids, axis=1) == 0) & (sorted_ids[:, 1:] >= 0)).any()
                keys = (ids + offsets)[valid]
                insertion = np.minimum(np.searchsorted(gt_keys, keys), len(gt_keys)-1)
                hits = int(np.count_nonzero(gt_keys[insertion] == keys))
                if k == 1:
                    assert hits == int(np.count_nonzero(ids == gt))
                else:
                    independent = sum(len(set(ids[j]) & set(gt[j])) for j in range(0, n, 23))
                    sample = np.isin((ids + offsets)[::23].ravel(), gt_keys).sum()
                    # A missing label at row j has the previous row's largest key.
                    sample_padding = np.isin((ids + offsets)[::23][~valid[::23]], gt_keys).sum()
                    assert independent == sample - sample_padding
                if ip and method in ("NSG", "GATE") and np.array_equal(physical, np.arange(n)):
                    previous = E213 / "data" / ds / f"K{k}_L{param}" / f"{method}-SPAN4"
                    if (previous / "raw").is_dir():
                        _, _, prior_sha = packet(previous, n, k)
                        assert prior_sha == sha, ("E213 return parity", ds, k, param, method)
                        e213_parity += 1
                if method in LABEL:
                    old = old_points[k, param, method]
                    assert sha == old["packet_sha256"] and hits == int(old["hits"]), (ds, k, param, method)
                    parity_count += 1
                final_name = LABEL.get(method, method)
                qps1, qps2 = (row["qps"] for row in rounds)
                points.append(point(label, metric, final_name, k, param, hits, n, qps1, qps2))
                exact_hits[final_name, k, param] = hits
                orders.append([row["order"] for row in rounds])
                wall_seconds += sum(row["seconds"] for row in rounds)
            assert sorted(v[0] for v in orders) == list(range(1, len(methods)+1))
            assert all(sum(v) == 2*len(methods)+1 for v in orders), (ds, k, param, orders)
        if not ip:
            for param in l_grid:
                for method, final_name in LABEL.items():
                    old = old_points[k, param, method]
                    hits = int(old["hits"])
                    assert int(old["queries"]) == n and math.isclose(float(old["recall_pct"]), hits/(n*k)*100)
                    p = point(label, metric, final_name, k, param, hits, n, float(old["qps0"]), float(old["qps1"]))
                    assert math.isclose(p["qps_mean"], float(old["qps"]))
                    points.append(p)
                    exact_hits[final_name, k, param] = hits
    assert len(points) == cert["points"] + (0 if ip else len(old_points))
    ranges = {}
    for k in (1, 100):
        source = [float(old["recall_pct"])/100 for key, old in old_points.items() if key[0] == k]
        hnsw = [p["recall"] for p in points if p["K"] == k and p["method"] == "HNSW"]
        ranges[k] = {"frozen_nsg_family": [min(source), max(source)], "HNSW": [min(hnsw), max(hnsw)]}
    receipt = dict(n=n, new_points=cert["points"], imported_points=0 if ip else len(old_points),
                   parity_with_E254=parity_count, parity_with_E213=e213_parity, formal_wall_seconds=wall_seconds,
                   hnsw_recall_ranges=ranges, padding=padding)
    return points, exact_hits, receipt

def targets(points, exact_hits, fixed, history):
    groups = defaultdict(list)
    for p in points:
        groups[p["K"], p["method"]].append(p)
    rows = []
    for target in fixed:
        k, minimum = int(target["K"]), int(target["target_hits"])
        best = {}
        for method in METHODS:
            good = [p for p in groups[k, method] if exact_hits[method, k, p["param_L_or_ef"]] >= minimum]
            if good:
                best[method] = max(good, key=lambda p: (p["qps_mean"], -p["param_L_or_ef"]))
        for method in METHODS:
            p = best.get(method, {})
            row = dict(dataset=points[0]["dataset"], metric=points[0]["metric"], K=k,
                       target_recall=float(target["target_pct"])/100, target_hits=minimum, method=method,
                       timing_source=history if history == "E253" and method in LABEL.values() else "E255",
                       status="reached" if p else "not_reached")
            row.update({f: p.get(f) for f in ("param_L_or_ef", "recall", "qps_mean", "qps_r1", "qps_r2")})
            for baseline in BASELINES:
                row[f"speedup_vs_{baseline}"] = p["qps_mean"]/best[baseline]["qps_mean"] if p and baseline in best else None
            rows.append(row)
    return rows

def score():
    timing = read(ROOT / "timing_complete.json")
    assert timing["status"] == "PASS_E255_TIMING" and timing["datasets"] == list(DATASETS)
    specs = read(E213 / "gt_eval.json") | read(E252 / "configs/score.json")["truth"]
    historical = {}
    for root in (E253, E254):
        seal = read(root/"seal.json")["files"]
        files = ("analysis/points.csv", "analysis/targets.csv")
        for name in files:
            verify(root/name, seal[name])
        historical[root] = [read_csv(root / name) for name in files]
    points, selected, audit = [], [], {}
    for ds, (name, root) in DATASETS.items():
        old_rows, fixed_rows = historical[root]
        old_points = {(int(r["K"]), int(r["L"]), r["method"]): r for r in old_rows if r["dataset"] == ds}
        p, counts, audit[ds] = score_dataset(ds, specs[ds], old_points)
        points.extend(p)
        selected.extend(targets(p, counts, [r for r in fixed_rows if r["dataset"] == ds],
                                "E253" if root == E253 else "E254"))
        print(f"{name} validated {len(p)} points", flush=True)
    assert sum(a["new_points"] for a in audit.values()) == timing["points"]
    assert len(points) == timing["points"] + 288 and len({tuple(p[k] for k in POINT_FIELDS[:5]) for p in points}) == len(points)
    assert sum(a["parity_with_E254"] for a in audit.values()) == 465
    assert len(selected) == len(METHODS)*sum(len(records[1]) for records in historical.values())
    write_csv("unified_points.csv", points, POINT_FIELDS)
    write_csv("unified_targets.csv", selected)
    write(ROOT / "analysis" / "audit.json", dict(status="PASS_E255_SCORING", datasets=audit, points=len(points),
                                                targets=len(selected)//len(METHODS)))
    return points, selected, audit
