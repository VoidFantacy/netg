"""Audit E260 after timing, and publish the four-dataset point and metadata CSVs."""

import csv
import heapq
import json
from itertools import groupby
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
E251 = X / "20261123_b64_four_dataset_retest_v1"
E255 = X / "20261207_e255_paper_main_baselines_v1"
E257 = X / "20261208_e257_core_ablations_v1"
E258 = X / "20261208_e258_sensitivity_overhead_gate_v1"
DATASETS = {
    "flickr30k": ("Flickr30k", 20096),
    "yandex_t2i_official10M_ip_v1": ("Yandex first10M", 24192),
}
METHODS = ("GT10", "Mixed64", "Greedy64")
sys.path.insert(0, str(E257 / "scripts"))
import analyze as reference
from run import (digest, historical, identity, read, verify, write, native_b32_labels,
                 E213, ENV, LEVELS, event_arrays, save_events)
sys.path.pop(0)


def rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def save(name, items):
    assert items
    path = ROOT / "analysis" / name
    temp = path.with_suffix(".tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(items[0]))
        writer.writeheader()
        writer.writerows(items)
    temp.replace(path)


def candidate_banks(c, ds):
    labels = native_b32_labels(c["table"])
    for method in ("Freq64", "Greedy64"):
        folder = ROOT / "models" / ds / method
        ids = np.fromfile(folder / "B64.ids.i32", "<i4").reshape(len(labels), 64)
        counts = np.fromfile(folder / "B64.counts.i8", "u1")
        assert counts.shape == labels.shape and (counts <= 64).all()
        lookup = {}
        for hub, count, row in zip(labels, counts, ids):
            bank = row[:count].tolist()
            assert len(set(bank)) == count and all(0 <= i < c["base"]["n"] for i in bank)
            assert (row[count:] == -1).all()
            lookup[int(hub)] = bank
        assert len(lookup) == len(labels)
        yield method, folder, lookup


def audit_greedy(selections, lookup, route, q, t, nbase):
    """Replay exact gains by decrementing incident candidates as each event is covered."""
    hubs = np.array(list(lookup))
    order = np.argsort(hubs)
    routed_slots = order[np.searchsorted(hubs[order], route[q])]
    assert np.array_equal(hubs[routed_slots], route[q])
    keys, event_candidates, gains = np.unique((routed_slots*nbase + t[:, None]).ravel(),
                                              return_inverse=True, return_counts=True)
    by_candidate = np.argsort(event_candidates, kind="stable") // 3
    starts = np.concatenate(([0], gains.cumsum()))
    event_candidates = event_candidates.reshape(-1, 3)
    slots, targets = np.divmod(keys, nbase)
    fill = np.zeros(len(hubs), dtype=np.int32)
    covered = np.zeros(len(q), dtype=bool)
    heap = [(-int(gain), index) for index, gain in enumerate(gains)]
    heapq.heapify(heap)
    for selection in selections:
        while heap:
            priority, index = heapq.heappop(heap)
            estimate = -priority
            row, gain = slots[index], gains[index]
            if fill[row] == 64 or gain == 0:
                continue
            if estimate != gain:
                assert estimate > gain
                heapq.heappush(heap, (-int(gain), index))
                continue
            break
        else:
            raise AssertionError("No feasible positive-gain candidate")
        assert (row, targets[index], gain) == (selection["row"], selection["target"], selection["gain"])
        events = by_candidate[starts[index]:starts[index + 1]]
        new = events[~covered[events]]
        assert len(new) == gain
        covered[new] = True
        fill[row] += 1
        np.subtract.at(gains, event_candidates[new].ravel(), 1)
    assert not (gains[fill[slots] < 64] > 0).any()
    return int(covered.sum())


def audit_bank(ds, config, at200, gt):
    label, n = DATASETS[ds]
    event_dir = ROOT / "models" / ds / "events"
    q = np.fromfile(event_dir / "token_queries.i32", "<i4")
    t = np.fromfile(event_dir / "token_targets.i32", "<i4")
    route = np.fromfile(event_dir / "routes.i32", "<i4").reshape(len(LEVELS), n, 3)
    assert (route == route[0]).all()
    out = []
    main, test_routes = at200[100]["GT10"]
    for method, folder, lookup in candidate_banks(config, ds):
        info = read(folder / "complete.json")
        train_unique, train_raw = reference.unions(lookup, route[0])
        covered = sum(int(target) in train_unique[i % n] for i, target in zip(q, t))
        assert info["prefix_covered"] == 0 and info["fit_events"] == len(t)
        assert covered == info["fit_covered"]
        if method == "Freq64":
            reference.frequency_audit(lookup, route.reshape(-1, 3), q, t, config["base"]["n"])
        else:
            selections = read(folder / "selections.json")
            ordered = sorted(selections, key=lambda step: step["row"])
            assert sum(s["gain"] for s in selections) == covered
            assert all(s["gain"] > 0 for s in selections)
            assert audit_greedy(selections, lookup, route.reshape(-1, 3), q, t,
                                config["base"]["n"]) == covered
            tables = list(lookup.values())
            for row, steps in groupby(ordered, key=lambda s: s["row"]):
                assert tables[row] == [s["target"] for s in steps]
        test_unique, test_raw = reference.unions(lookup, test_routes)
        test_cover = sum(len((set(g) - set(a)) & pool) for g, a, pool in zip(gt, main, test_unique))
        rescued = lost = None
        if method == "Greedy64":
            rescued = lost = 0
            for g, a, b, pool in zip(gt, main, at200[100][method][0], test_unique):
                gold, before, after = set(g), set(a), set(b)
                assert after - before <= pool - before
                rescued += len((after - before) & gold)
                lost += len((before - after) & gold)
            assert rescued <= test_cover
        out.append(dict(
            dataset=label, dataset_key=ds, method=method, K=100, L=200,
            training_queries=n, training_events=len(t), training_covered=covered,
            training_coverage=covered / len(t),
            training_duplicate_postings_mean=float(train_raw.mean() - np.mean(list(map(len, train_unique)))),
            test_duplicate_postings_mean=float(test_raw.mean() - np.mean(list(map(len, test_unique)))),
            test_covered_missing_members=test_cover, test_rescued_members=rescued,
            test_lost_members=lost, test_net_rescued_members=rescued-lost if rescued is not None else None,
            compiler_seconds=info["seconds"], hubs=info["hubs"], table_payload_bytes=info["table_payload_bytes"],
            table_lookup_ram_bytes=8*(1 << (2*info["hubs"]-1).bit_length()), postings=info["postings"],
        ))
    return out


def metadata(mechanisms):
    configs = read(historical(E255, "execution_freeze.json"))
    locked = E255 / "inputs.json"
    verify(locked, configs[str(locked)])
    inputs = read(locked)
    gates = rows(historical(E258, "analysis/offline_gate_7datasets.csv"))
    main = rows(historical(E255, "analysis/unified_points.csv"))
    specs = []
    for g in gates:
        name, ds = g["dataset"], g["dataset_key"]
        config_path = E255 / "configs" / f"{ds}.json"
        verify(config_path, configs[str(config_path)])
        c = read(config_path)
        posting = Path(c["table"])
        router_ids = Path(c["router"]["ids"])
        for path in (posting, router_ids):
            verify(path, inputs[str(path)])
        assert len(native_b32_labels(posting)) == router_ids.stat().st_size // 4
        m = next((r for r in mechanisms if r["dataset"] == name), None)
        metrics = {r["metric"] for r in main if r["dataset"] == name}
        assert metrics == ({"raw-IP"} if c["metric_id"] == 0 else {"squared-L2"})
        specs.append(dict(dataset=name, dataset_key=ds, N=c["base"]["n"], d=c["base"]["d"],
                          metric=metrics.pop(), train_queries=m["training_queries"] if m else g["train_queries"],
                          public_queries_available=c["queries"]["n"], test_queries=c["eval_n"],
                          hubs=len(native_b32_labels(posting))))
    return specs


def cached_update(label, dataset, n, source, compiler, input_lock):
    if source == E251:
        gt_path = historical(source, f"models/{dataset}/train.gt.i32")
        teacher = source / "data" / "teachers" / dataset
        original_events = ROOT / "models" / dataset / "events"
        bank = ROOT / "models" / dataset / "Greedy64"
        labels = ROOT / "models" / dataset / "hubs.i32"
        old_lock = read(historical(source, f"models/{dataset}/teacher_outputs.json"))
    else:
        gt_path = historical(source, "models/train/gt.i32")
        teacher = source / "data/teacher"
        original_events = E257 / "models" / dataset / "gt10_events"
        bank = E257 / "models" / dataset / "Greedy64"
        labels = E257 / "models" / dataset / "gt10_hubs.i32"
        old_lock = input_lock
    config = read(E255 / "configs" / f"{dataset}.json")
    nbase = config["base"]["n"]
    for level in LEVELS:
        for field in ("ids.i32", "entry_ids.i32"):
            path = teacher / f"K100_L{level}" / "raw" / field
            verify(path, old_lock[str(path)])
    work = ROOT / "models" / "cached_update_replay" / dataset
    work.mkdir(parents=True, exist_ok=True)
    receipt = work / "update.json"
    if receipt.exists():
        result = read(receipt)
    else:
        attempt = work / str(len(list(work.iterdir())) + 1)
        attempt.mkdir()
        artifact = attempt / "Greedy64"
        cfg = dict(base_n=nbase, capacity=64, method="Greedy64", events=str(attempt / "events"),
                   hubs=str(labels), objective="greedy", output_dir=str(artifact))
        config_path = attempt / "compile.json"
        write(config_path, cfg)
        log = attempt / "compile.log"
        env = ENV | {"TMPDIR": str(ROOT / "tmp"), "XDG_CACHE_HOME": str(ROOT / "tmp"),
                     "MPLCONFIGDIR": str(ROOT / "tmp/matplotlib")}
        with log.open("x") as stream:
            start = monotonic()
            gt = np.fromfile(gt_path, "<i4").reshape(n, 100)
            save_events(attempt / "events", event_arrays(gt, teacher, LEVELS, nbase))
            event_s = monotonic() - start
            subprocess.run(["taskset", "-c", "15", str(compiler), "compile", str(config_path)],
                           env=env, check=True, stdout=stream, stderr=subprocess.STDOUT)
            total = monotonic() - start
        result = dict(dataset=label, path=str(attempt), cached_update_s=total, event_extraction_s=event_s,
                      replay_compiler_seconds=read(artifact / "complete.json")["seconds"])
    attempt = Path(result["path"])
    for name in ("token_queries.i32", "token_targets.i32", "routes.i32"):
        assert (attempt / "events" / name).read_bytes() == (original_events / name).read_bytes()
    for name in ("B64.ids.i32", "B64.counts.i8", "selections.json"):
        assert (attempt / "Greedy64" / name).read_bytes() == (bank / name).read_bytes()
    if not receipt.exists():
        write(receipt, result)
    return result


def plugin_costs(mechanisms, source_lock):
    """Measure a complete cached update and bind historical teacher stage receipts."""
    teachers = {
        "COCO": (X / "20261123_coco_b64_multibudget_training_v1", "logs/teacher.log"),
        "WebVid 2.5M": (X / "20261123_b64_multibudget_training_v1", "logs/teacher.log"),
        **{label: (E251, f"logs/{ds}.teacher.log") for ds, (label, _) in DATASETS.items()},
    }
    freeze = read(historical(E257, "execution_freeze.json"))
    compiler = E257 / "bin/benchmark"
    verify(compiler, freeze["bin/benchmark"])
    out = []
    for m in mechanisms:
        if m["method"] != "Greedy64" or int(m["K"]) != 100:
            continue
        source, name = teachers[m["dataset"]]
        path = historical(source, name)
        timing = {r["L"]: r for r in (json.loads(x) for x in path.read_text().splitlines() if x.startswith('{"L":'))}
        assert set(LEVELS) <= timing.keys()
        assert all((timing[l]["threads"], timing[l]["n"]) == (1, int(m["training_queries"])) for l in LEVELS)
        stage_total = sum(timing[l]["seconds"] for l in LEVELS)
        replay = cached_update(m["dataset"], m["dataset_key"], int(m["training_queries"]),
                               source, compiler, source_lock)
        out.append(dict(dataset=m["dataset"], method="Greedy64",
                        teacher_l176_s=timing[176]["seconds"], teacher_l192_s=timing[192]["seconds"],
                        teacher_l208_s=timing[208]["seconds"], teacher_body_s=stage_total,
                        compiler_seconds=m["compiler_seconds"], cached_update_s=replay["cached_update_s"],
                        event_extraction_s=replay["event_extraction_s"],
                        replay_compiler_seconds=replay["replay_compiler_seconds"],
                        update_recorded_components_s=stage_total+replay["cached_update_s"],
                        table_payload_bytes=m["table_payload_bytes"], table_lookup_ram_bytes=m["table_lookup_ram_bytes"],
                        teacher_receipt=str(path.relative_to(X.parent)), teacher_receipt_sha256=digest(path)))
    assert len(out) == 4
    return out


def main():
    assert os.sched_getaffinity(0) == {15}
    receipt = read(ROOT / "timing_complete.json")
    assert receipt["status"] == "PASS_E260_TIMING"
    source_lock = read(historical(E257, "inputs.json"))
    gt_path = E213 / "gt_eval.json"
    verify(gt_path, source_lock[str(gt_path)])
    gt_specs = read(gt_path)

    # Reuse the E257 scorer with the E260 experiment matrix and exact same packet checks.
    reference.ROOT = ROOT
    reference.DATASETS = DATASETS
    reference.METHODS = METHODS
    reference.E255_CONTROLS = METHODS[:2]
    reference.RESIDUAL = METHODS[1:]
    points, mechanisms, details = [], [], {}
    for ds in DATASETS:
        c = read(ROOT / "configs" / f"{ds}.formal.json")
        groups, at200, gt, audit = reference.score_dataset(ds, gt_specs[ds])
        assert len(groups)*len(METHODS) == receipt["datasets"][ds]
        assert audit["e255_byte_identical_points"] == 2*len(groups)
        m = audit_bank(ds, c, at200, gt)
        assert m[1]["test_net_rescued_members"] == groups[100, 200]["Greedy64"]["same_L_net_hits"]
        mechanisms.extend(m)
        points.extend(dict(p, timing_source="E260") for by_method in groups.values() for p in by_method.values())
        details[ds] = audit | dict(exact_greedy_sequence_verified=True,
                                   public_gt_sha256=gt_specs[ds]["expected_sha256"],
                                   roles=read(ROOT / "configs" / f"{ds}.roles.json"))
    save("greedy64_new_points.csv", points)
    old = rows(historical(E257, "analysis/ablation_compiler_points.csv"))
    all4 = [dict(p, timing_source="E257") for p in old if p["method"] in METHODS] + points
    assert len({(r["dataset"], r["K"], r["L"], r["method"]) for r in all4}) == len(all4)
    save("greedy64_multimodal_all4.csv", all4)
    save("compiler_mechanism.csv", mechanisms)
    historic = rows(historical(E257, "analysis/ablation_compiler_mechanism.csv"))
    save("dataset_specs.csv", metadata(historic + mechanisms))
    save("greedy64_update_costs.csv", plugin_costs(historic + mechanisms, source_lock))
    write(ROOT / "analysis" / "audit.json", dict(status="PASS_E260_SCORED", **{
        k: receipt[k] for k in ("points", "batches", "datasets")
    }, all4_points=len(all4), scoring=details))
    print(json.dumps(details, indent=2))

    source_files = ["src", "scripts", "configs", "models", "data", "bin", "analysis"]
    files = [p for folder in source_files for p in (ROOT / folder).rglob("*")
             if p.is_file() and ".work" not in str(p) and p.suffix != ".pyc"]
    files += [ROOT / name for name in ("protocol.md", "inputs.json", "execution_freeze.json",
                                       "timing_complete.json")]
    seal = ROOT / "seal.json"
    assert not seal.exists(), "Preserve the experiment seal"
    write(seal, dict(status="SEALED_E260", points=receipt["points"], batches=receipt["batches"],
                     files={str(p.relative_to(ROOT)): dict(bytes=p.stat().st_size, sha256=digest(p))
                            for p in sorted(files)}))


if __name__ == "__main__":
    main()
