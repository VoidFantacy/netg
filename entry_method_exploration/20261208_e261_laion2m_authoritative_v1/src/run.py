"""Run the E261 model, training, and formal search stages in order."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

from data import RUN, ROOT, DATA, N, D, FIT, TRAIN, TEST, fbin, sha, write_json

EXPS = RUN.parent
E97 = EXPS / "20260915_gate_l2_r1_r100_v1"
E255 = EXPS / "20261207_e255_paper_main_baselines_v1"
E256 = EXPS / "20261207_e256_roargraph_baseline_v1"
E257 = EXPS / "20261208_e257_core_ablations_v1"
LOGS, CFG, BIN, INDICES, MODELS, RESULTS = (RUN / name for name in
    ("logs", "configs", "bin", "indices", "models", "results"))
ROAR = RESULTS / "roar"
HUBS = MODELS / "gt10/ids.i32"
GATE_HUBS = RUN / "inputs/laion2m/gate.ids.i32"
TEACHER = (176, 192, 208)
CAL_GRID = (192, 200, 202, 204, 206, 208, 212, 216, 224, 232, 248, 272)


def read(path):
    return json.loads(Path(path).read_text())


def paths(value):
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {k: paths(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [paths(v) for v in value]
    return value


def config(name, value):
    dest = CFG / f"{name}.json"
    val = paths(value)
    if dest.exists():
        assert read(dest) == val, f"configuration changed: {dest}"
    else:
        write_json(dest, val)
    return dest


def call(name, args, threads=1, omp_only=False):
    env = os.environ.copy()
    env.update(TMPDIR=str(RUN/"tmp"), XDG_CACHE_HOME=str(RUN/"tmp"),
               MPLCONFIGDIR=str(RUN/"tmp/matplotlib"), PYTHONDONTWRITEBYTECODE="1", OMP_DYNAMIC="FALSE")
    for lib in ("OMP", "OPENBLAS", "BLAS", "MKL", "NUMEXPR", "BLIS", "VECLIB_MAXIMUM"):
        env[lib + "_NUM_THREADS"] = str(1 if omp_only and lib != "OMP" else threads)
    affinity = "15" if threads == 1 else "0-15"
    log = LOGS / f"{name}.log"
    receipt = LOGS / f"{name}.time"
    if log.exists():
        suffix = f".attempt.{time.time_ns()}"
        for path in (log, receipt):
            if path.exists():
                path.rename(path.with_name(path.name + suffix))
    cmd = ["/usr/bin/time", "-v", "-o", str(receipt), "taskset", "-c", affinity,
           "prlimit", "--as=39000000000:39000000000", "--", *map(str, args)]
    write_json(LOGS / f"{name}.command.json", {"command": cmd, "threads": threads, "cpu_affinity": affinity})
    print("START", name, time.strftime("%FT%T%z"), flush=True)
    with log.open("wb") as stream:
        subprocess.run(cmd, cwd=RUN, env=env, stdout=stream, stderr=subprocess.STDOUT, check=True)
    print("DONE", name, time.strftime("%FT%T%z"), flush=True)


def matrix(name, n, start=0):
    return {"path": DATA/f"{name}.fbin", "format": "fbin", "d": D, "n": n, "row_start": start,
            "total_n": {"base": N, "train": TRAIN, "test": TEST}[name]}


def router(name):
    if name == "gate":
        w = MODELS/"laion2m/gate_disjoint_labels_v1/W.f32"
        ids, scope, order = GATE_HUBS, MODELS/"laion2m/gate_disjoint_labels_v1", "heap_pop"
    else:
        scope = MODELS/"gt10"
        w, ids, order = scope/f"{name}.W.f32", HUBS, "sorted_ids"
    return {"name": name, "ids": ids, "W": w, "graph": scope/f"{name}.micro.hnsw",
            "gate": name == "gate", "route_order": order, "base_n": N, "d": D,
            "lookup": scope/f"{name}.lookup.bin"}


def router_build(name):
    c = router(name)
    if not c["lookup"].exists():
        if c["graph"].exists():
            c["graph"].rename(c["graph"].with_suffix(f".incomplete.{time.time_ns()}"))
        call(f"router_{name}", [BIN/"nsg", "router", config(f"router_{name}", c)])
    return {"router": c, "lookup": c["lookup"]}


def group(k, name, jobs, rotation=0):
    items = [{"K": k, "L": l, "arm": arm, "route": route, "group": name} for arm, route, l in jobs]
    offset = rotation % len(items)
    return items[offset:] + items[:offset]


def nsg(name, query, routes, schedule, tables=None, rounds=2, profile=False):
    out = RESULTS / name
    c = {"base": matrix("base", N), "index": INDICES/"acosp_nsg.json", "metric_id": 0,
         "cpu": 15, "threads": 1, "dataset": "laion2m", "queries": query, "eval_n": query["n"],
         "output_dir": out, "routes": routes, "schedule": schedule, "rounds": rounds,
         "tables": tables or {}}
    if not (out/"complete.json").exists():
        call(name, [BIN/"nsg", "profile" if profile else "normal", config(name, c)])
    return out


def table_spec(path, route, cap=64):
    return {"path": path, "B": cap, "route": route}


def k100(path, n):
    return np.fromfile(path/"ids.i32", "<i4").reshape(n, 100)


def members(result, gt):
    if result.shape[1] == 1:
        return result == gt[:, :1]
    return np.array([np.isin(ids, truth, assume_unique=True) for ids, truth in zip(result, gt)])


def mean_latency(path):
    repetitions = [read(path/f"round{i}.json") for i in range(2)]
    assert repetitions[0]["sha256"] == repetitions[1]["sha256"]
    return sum(r["seconds"] * 1e6 / r["n"] for r in repetitions) / 2


def event_source(name, packets, gt):
    out = RUN / "events" / name
    if (out/"complete.json").exists():
        return out
    start = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    first = None
    counts = []
    with (out/"token_queries.i32").open("wb") as qf, (out/"token_targets.i32").open("wb") as tf:
        for raw in packets:
            main = k100(raw, len(gt))
            routes = np.fromfile(raw/"entry_ids.i32", "<i4").reshape(len(gt), 3)
            if first is None:
                routes.tofile(out/"routes.i32")
                first = routes
            else:
                assert np.array_equal(first, routes)
            missed = ~members(gt, main)
            rows, ranks = np.where(missed)
            rows.astype("<i4").tofile(qf)
            gt[rows, ranks].astype("<i4").tofile(tf)
            counts.append(len(ranks))
    write_json(out/"complete.json", {"seconds": time.monotonic()-start, "events": counts,
                                   "n": len(gt), "packets": list(map(str, packets))})
    return out


def compile_table(name, events, hubs, cap=64, objective="greedy"):
    out = MODELS / "tables" / name
    if not (out/"complete.json").exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.is_dir():
            out.rename(out.with_name(out.name + f".incomplete.{time.time_ns()}"))
        c = {"base_n": N, "capacity": cap, "method": name, "objective": objective, "output_dir": out,
             "events": events, "hubs": hubs}
        call("compile_" + name, [E257/"bin/benchmark", "compile", config(f"compile_{name}", c)])
    return out


def union(path, hubs, routes, cap=64):
    labels = np.fromfile(hubs, "<i4")
    ids = np.fromfile(path/f"B{cap}.ids.i32", "<i4").reshape(len(labels), cap)
    counts = np.fromfile(path/f"B{cap}.counts.i8", "u1")
    lookup = {int(h): row[:n] for h, row, n in zip(labels, ids, counts)}
    for row in routes:
        entries = [lookup[int(h)] for h in row]
        candidates = set(map(int, np.concatenate(entries)))
        yield candidates, sum(map(len, entries))


def select_family(routes, gt_train):
    names = ("hard", "soft")
    out = nsg("cal_family", matrix("train", TRAIN-FIT, FIT), routes,
              [group(100,"L200",[(name, name, 200) for name in names])])
    cal_gt = gt_train[FIT:]
    records = {}
    for name in names:
        point = out/f"L200/{name}_L200"
        hits = int(members(k100(point/"raw", len(cal_gt)), cal_gt).sum())
        records[name] = {"hits": hits, "recall": hits/(len(cal_gt)*100), "complete_us": mean_latency(point)}
    family = max(names, key=lambda name: records[name]["hits"])
    write_json(MODELS/"family_freeze.json", {"family": family, "rule": "maximum true K100/L200 hit count; hard on tie",
                                            "calibration": records})
    return family


def choose_gate(routes, gt_train, fit_table):
    cal_gt = gt_train[FIT:]
    out = nsg("cal_gate", matrix("train", TRAIN-FIT, FIT), routes,
              [group(100, "cal", [("GT10","selected",l) for l in CAL_GRID] +
                     [("Fit-Greedy64","selected",200)], 3)], {"Fit-Greedy64": table_spec(fit_table,"selected")})
    candidate = out/"cal/Fit-Greedy64_L200"
    latency = mean_latency(candidate)
    controls = {l: mean_latency(out/f"cal/GT10_L{l}") for l in CAL_GRID}
    eligible = [l for l in CAL_GRID if controls[l] <= latency]
    fit = k100(candidate/"raw", len(cal_gt))
    base_dir = out/"cal/GT10_L200/raw"
    main = k100(base_dir, len(cal_gt))
    same_l = members(main, cal_gt)
    plus = members(fit, cal_gt)
    misses = ~members(cal_gt, main)
    routes_at_200 = np.fromfile(base_dir/"entry_ids.i32", "<i4").reshape(len(cal_gt), 3)
    coverage = exact = 0
    for ground, mask, original, final, (candidates, _) in zip(
            cal_gt, misses, main, fit, union(fit_table, HUBS, routes_at_200)):
        candidates.difference_update(original)
        exact += len(candidates)
        coverage += sum(x in candidates for x in ground[mask])
        assert set(final).issubset(candidates.union(original))
    control_l = max(eligible, default=None)
    ref_hits = int(members(k100(out/f"cal/GT10_L{control_l}/raw", len(cal_gt)), cal_gt).sum()) if control_l else None
    gain = int(plus.sum()) - ref_hits if ref_hits is not None else None
    longer = next((l for l in CAL_GRID if control_l is not None and l > control_l), None)
    longer_hits = int(members(k100(out/f"cal/GT10_L{longer}/raw",len(cal_gt)),cal_gt).sum()) if longer else None
    rec = {"fit": FIT, "calibration": len(cal_gt), "cal_misses": int(misses.sum()), "cal_covered_misses": coverage,
            "cal_miss_coverage": coverage/int(misses.sum()) if misses.any() else 0.,
           "cal_rescues_per_query": coverage/len(cal_gt),
           "cal_net_rescues_per_query": (int(plus.sum())-int(same_l.sum()))/len(cal_gt),
           "cal_exact_evals_per_query": exact/len(cal_gt),
           "cal_rescue_per_100_evals": 100*coverage/exact if exact else 0.,
           "cal_fit64_hits": int(plus.sum()), "cal_control_hits": ref_hits, "cal_fit64_us": latency,
           "cal_control_L": control_l, "cal_control_us": controls.get(control_l),
           "cal_latency_slack_us": latency-controls[control_l] if control_l else None,
           "cal_latency_delta_recall": gain/(len(cal_gt)*100) if gain is not None else None,
           "nearest_larger_L": longer, "nearest_larger_us": controls.get(longer),
           "nearest_larger_delta_recall": (int(plus.sum())-longer_hits)/(len(cal_gt)*100) if longer else None,
           "decision": "ENABLE" if gain is not None and gain > 0 else "DISABLE",
           "fit_table_sha256": sha(fit_table/"B64.ids.i32"), "selection_inputs": "training only"}
    return rec


def hnsw_config(out, family, query, grids=None, table=None):
    c = {"hnsw": INDICES/"hnsw.faiss", "router": router(family), "base_n": N, "d": D,
         "threads": 1, "cpu": 15, "queries": query, "eval_n": query["n"], "output_dir": out}
    if grids is not None:
        c["rows"] = DATA/"test_local_rows.i32"
        c["ef_grids"], c["hubs"], c["banks"] = grids, HUBS, [table]
    return c


def run():
    for path in (MODELS, RESULTS):
        path.mkdir(exist_ok=True)
    read(DATA/"gt_manifest.json")
    index_paths = [INDICES/name for name in ("acosp_nsg.json","hnsw.faiss","roar.index")]
    before = {str(path): sha(path) for path in index_paths}
    before_receipt = RUN/"index_fingerprints_before_plugins.json"
    if before_receipt.exists():
        assert read(before_receipt) == before
    else:
        write_json(before_receipt,before)
    if not (INDICES/"roar_audit.json").exists():
        call("roar_audit",[E256/"bin/graph_audit",INDICES/"roar.index"])
        graph = read(LOGS/"roar_audit.log")
        assert graph["vertices"] == N, graph
        write_json(INDICES/"roar_audit.json",graph)
    full_gt = fbin(DATA/"train.gt.bin", "<i4")
    if not (MODELS/"gt10/complete.json").exists():
        call("gt10_fit", [sys.executable, "-B", RUN/"src/models.py", "gt10"], 16)
    routes = {name: router_build(name) for name in ("hard","soft")}
    if (MODELS/"family_freeze.json").exists():
        family = read(MODELS/"family_freeze.json")["family"]
    else:
        family = select_family(routes, full_gt)
    routes = {"selected": routes[family]}
    if not (MODELS/"gate_freeze.json").exists():
        fit_out = nsg("teacher_fit", matrix("train", FIT), routes,
                      [group(100,"L200",[("GT10","selected",200)])], rounds=1)
        events = event_source("fit", [fit_out/"L200/GT10_L200/raw"], full_gt[:FIT])
        fit_table = compile_table("Fit-Greedy64", events, HUBS)
        write_json(MODELS/"gate_freeze.json", choose_gate(routes, full_gt, fit_table))
    fit_table = MODELS/"tables/Fit-Greedy64"

    if not (RUN/"inputs/laion2m/gate_release10_features.json").exists():
        call("gate_features", [sys.executable, "-B", RUN/"src/models.py", "gate_features"], 16)
    labels = RUN/"inputs/laion2m/labels"
    if not (labels/"complete.json").exists():
        call("gate_labels", [E97/"bin/labels", labels.parent, labels], 16, omp_only=True)
    if not (MODELS/"laion2m/gate_disjoint_labels_v1/complete.json").exists():
        call("gate_train", [sys.executable, "-B", RUN/"src/models.py", "gate_train"], 16)
    routes["gate"] = router_build("gate")

    train = matrix("train", TRAIN)
    out = nsg("teacher_full", train, routes,
              [group(100,f"L{l}",[("GT10","selected",l),("GATE","gate",l)]) for l in TEACHER], rounds=1)
    events = {arm: event_source(arm,[out/f"L{l}/{arm}_L{l}/raw" for l in TEACHER],full_gt)
              for arm in ("GT10","GATE")}
    hnsw = RESULTS/"teacher_hnsw"
    if not (hnsw/"complete.json").exists():
        call("teacher_hnsw", [BIN/"hnsw", "teacher", config("teacher_hnsw", hnsw_config(hnsw, family, train))])
    h_events = event_source("HNSW", [hnsw/f"K100_L{l}/raw" for l in TEACHER], full_gt)
    tables = {
        "Greedy32": table_spec(compile_table("Greedy32",events["GT10"],HUBS,32),"selected",32),
        "Greedy64": table_spec(compile_table("Greedy64",events["GT10"],HUBS),"selected"),
        "Freq64": table_spec(compile_table("Freq64",events["GT10"],HUBS,objective="frequency"),"selected"),
        "GATE+Greedy64": table_spec(compile_table("GATE+Greedy64",events["GATE"],GATE_HUBS),"gate"),
        "Fit-Greedy64": table_spec(fit_table,"selected"),
    }
    h_table = compile_table("HNSW+GT10+Greedy64", h_events, HUBS)

    # Bind the whole index and table files before any public-query search.
    frozen = RUN/"formal_freeze.json"
    test_rows = DATA/"test_local_rows.i32"
    if not test_rows.exists():
        np.arange(TEST, dtype="<i4").tofile(test_rows)
    assert np.array_equal(np.fromfile(test_rows,"<i4"),np.arange(TEST))
    file_paths = [DATA/"data_manifest.json", DATA/"sources.json", DATA/"public_query_overlap.json", DATA/"gt_manifest.json", test_rows, DATA/"test.fbin", RUN/"protocol.md", CFG/"evaluation.json",
                  INDICES/"acosp_nsg.json", INDICES/"hnsw.faiss", INDICES/"roar.index",
                  MODELS/"family_freeze.json", MODELS/"gate_freeze.json", BIN/"nsg", BIN/"hnsw",
                  E257/"bin/benchmark", E256/"bin/benchmark",
                  E256/"upstream_build/tests/test_build_roargraph"]
    file_paths.extend(sorted((RUN/"src").glob("*.*")))
    file_paths.extend([E255/"bin/hnsw_build", E97/"bin/labels", E97/"src/train_gate.py",
                       E97/"src/resume_hbkm.py", E97/"sources/fast_builder.py", E97/"sources/kmeans.py",
                       E97/"sources/subgraph2json.py", E97/"sources/graph2vec_embed.py",
                       EXPS/"20261120_span4_production_default_v1/release/libACSG.a"])
    for router_name in (family, "gate"):
        r = router(router_name)
        file_paths.extend(r[key] for key in ("ids","W","graph","lookup"))
    for table in [*tables.values(), table_spec(h_table,"selected")]:
        file_paths.extend(table["path"]/f"B{table['B']}.{suffix}" for suffix in ("ids.i32","counts.i8"))
    if not frozen.exists():
        write_json(frozen, {"seconds_unix": time.time(), "files": {str(p): sha(p) for p in file_paths}})
    else:
        for path, digest in read(frozen)["files"].items():
            assert sha(path) == digest, path

    assert all(read(frozen)["files"][path] == digest for path,digest in before.items())
    formal = read(CFG/"evaluation.json")
    test = matrix("test", TEST)
    schedule = []
    main = [("NSG",""),("GATE","gate"),("GT10","selected"),("Greedy32","selected"),
            ("Greedy64","selected"),("Freq64","selected"),("GATE+Greedy64","gate")]
    for k in (1, 100):
        levels = formal["nsg_grids"][str(k)]
        for pos, l in enumerate(levels):
            schedule.append(group(k,f"K{k}_P{l}",[(arm, route, l) for arm, route in main], pos))
    nsg("formal_nsg", test, routes, schedule, tables)
    gate = read(MODELS/"gate_freeze.json")
    gate_eval = int(gate["cal_control_L"] or 200)
    if gate_eval != 200:
        # Include the exact offline comparator L if it falls between formal grid points.
        supplement = [group(100, f"K100_P{gate_eval}", [("GT10","selected",gate_eval)])]
    else:
        supplement = []
    gate_schedule = [group(k,f"K{k}_P200",[("GT10","selected",200),("Fit-Greedy64","selected",200)], k)
                     for k in (1,100)] + supplement
    nsg("formal_gate_check",test,routes,gate_schedule,tables)
    profile = [group(k,f"K{k}_P200",[(arm,route,200) for arm,route in main if arm in
                                    ("GT10","Greedy32","Greedy64","Freq64","GATE","GATE+Greedy64")], k)
               for k in (1, 100)]
    nsg("profile_nsg", test, routes, profile, tables, profile=True)

    out = RESULTS/"formal_hnsw"
    if not (out/"complete.json").exists():
        call("formal_hnsw", [BIN/"hnsw","formal",config("formal_hnsw",hnsw_config(out,family,test,
              formal["hnsw_grids"],h_table))])
    digest_after = sha(INDICES/"hnsw.faiss")
    digest_before = read(frozen)["files"][str(INDICES/"hnsw.faiss")]
    assert digest_before == digest_after

    ROAR.mkdir(exist_ok=True)
    for name, source in {"base.fbin": DATA/"base.fbin", "eval.fbin": DATA/"test.fbin",
                         "roar.index": INDICES/"roar.index"}.items():
        if not (ROAR/name).is_symlink():
            (ROAR/name).symlink_to(source)
    if not (ROAR/"complete.json").exists():
        from roar_run import run_roar
        run_roar(formal["roar_grids"])
    for name in ("acosp_nsg.json", "roar.index"):
        path = INDICES/name
        assert sha(path) == read(frozen)["files"][str(path)]
    write_json(RUN/"timing_complete.json", {"status": "PASS_E261_TIMING", "threads": 1, "cpu": 15,
               "hnsw_frozen_sha256": digest_after, "public_GT_scored": False})


if __name__ == "__main__":
    with (RUN/"run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run()
