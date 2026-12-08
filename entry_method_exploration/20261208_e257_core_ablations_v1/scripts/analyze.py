"""Audit all timed packets, then score held-out GT and report matched comparisons."""
import csv
from fractions import Fraction
import hashlib
import math
from pathlib import Path
import struct

import numpy as np

from run import (A, B, DATASETS, E213, E254, E255, LEVELS, METHODS, PACKET_FIELDS,
                 ROOT, X, digest, historical, native_b32_labels, read, write)

LABEL_B = {"Greedy64": "GT10+Greedy64", "Mixed64": "GT10+Mixed64"}
A_TABLES = A[1:]
B_TABLES = B[2:4]
RESIDUAL = (*A_TABLES, *B_TABLES)
E255_CONTROLS = ("NSG", "GATE", "GT10", "Mixed64")


def csv_rows(path):
    with Path(path).open(newline="") as stream:
        return list(csv.DictReader(stream))


def csv_write(name, rows):
    assert rows
    path = ROOT/"analysis"/name
    temp = path.with_suffix(".tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def packet(raw, n, k):
    chunks = [(raw/name).read_bytes() for name in PACKET_FIELDS]
    assert list(map(len,chunks)) == [n*k*4,n*k*4,n*12,n*12], raw
    checksum = hashlib.sha256(struct.pack("<QQ",n,k))
    for payload in chunks:
        checksum.update(payload)
    checksum.update(bytes(n*16))
    return chunks, checksum.hexdigest()


def result_ids(chunks, n, k):
    return np.frombuffer(chunks[0], "<i4").reshape(n,k)


def route_ids(chunks, n):
    return np.frombuffer(chunks[2], "<i4").reshape(n,3)


def truth(c, spec):
    path = Path(spec["path"])
    assert digest(path) == spec["expected_sha256"], path
    if spec["format"] == "ivecs":
        gt = np.memmap(path, "<i4", "r").reshape(spec["n"],101)
        assert (gt[:,0] == 100).all()
        gt = gt[:,1:]
    else:
        assert spec["format"] == "raw_i64"
        gt = np.memmap(path, "<i8", "r").reshape(spec["n"],100)
    physical = np.fromfile(c["rows"], "<i4")
    assert physical.shape == (3072,) and (np.diff(physical)>0).all()
    gt = np.asarray(gt[physical], dtype=np.int32)
    assert gt.min() >= 0 and gt.max() < c["base"]["n"]
    assert (np.diff(np.sort(gt,axis=1),axis=1)>0).all()
    return gt


def hit_membership(ids, keys, offsets):
    wanted = (ids+offsets).ravel()
    at = np.minimum(np.searchsorted(keys,wanted),len(keys)-1)
    return (keys[at] == wanted).reshape(ids.shape)


def ratio(a, b):
    if a is None or b is None:
        return None
    return 100*(a/b-1)


def interaction(arms):
    if all(arms.get(m) for m in ("GATE", "GATE+Greedy64", "GT10", "Greedy64")):
        gate0, gate1, gt0, gt1 = (arms[m] for m in ("GATE", "GATE+Greedy64", "GT10", "Greedy64"))
        gate_speed = ratio(gate1["qps_mean"],gate0["qps_mean"])
        gt_speed = ratio(gt1["qps_mean"],gt0["qps_mean"])
        return dict(gate_greedy64_qps_delta_pct=gate_speed, gt10_greedy64_qps_delta_pct=gt_speed,
                    route_x_residual_qps_delta_pp=gate_speed-gt_speed,
                    gate_greedy64_recall_delta_pp=100*(gate1["recall"]-gate0["recall"]),
                    gt10_greedy64_recall_delta_pp=100*(gt1["recall"]-gt0["recall"]),
                    route_x_residual_recall_delta_pp=100*((gate1["recall"]-gate0["recall"])-
                                                        (gt1["recall"]-gt0["recall"])))
    return dict.fromkeys(("gate_greedy64_qps_delta_pct", "gt10_greedy64_qps_delta_pct",
                          "route_x_residual_qps_delta_pp", "gate_greedy64_recall_delta_pp",
                          "gt10_greedy64_recall_delta_pp", "route_x_residual_recall_delta_pp"))


def score_dataset(ds, gt_spec):
    label = DATASETS[ds][0]
    c = read(ROOT/"configs"/f"{ds}.formal.json")
    gt = truth(c,gt_spec)
    n, nbase = c["eval_n"], c["base"]["n"]
    offsets = nbase*np.arange(n,dtype=np.int64)[:,None]
    pairs, at200 = {}, {}
    parity, formal_seconds = 0, 0.0
    for k in (1,100):
        g = gt[:,:k]
        gt_keys = np.sort((g+offsets).ravel())
        for l in c["grids"][str(k)]:
            point = ROOT/"data"/ds/f"K{k}_P{l}"
            assert read(point/"complete.json") == dict(points=len(METHODS),batches=2*len(METHODS))
            chunks_by_method, ids_by_method, membership, group = {}, {}, {}, {}
            for arm, m in enumerate(METHODS):
                folder = point/m
                chunks, sha = packet(folder/"raw",n,k)
                chunks_by_method[m] = chunks
                ids = result_ids(chunks,n,k)
                distances = np.frombuffer(chunks[1],"<f4").reshape(n,k)
                assert ids.min() >= 0 and ids.max() < nbase and np.isfinite(distances).all(), folder
                assert (np.diff(np.sort(ids,axis=1),axis=1)>0).all(), folder
                assert (np.diff(distances,axis=1)>=0).all(), folder
                ids_by_method[m] = ids
                is_hit = hit_membership(ids,gt_keys,offsets)
                membership[m] = is_hit
                hits = int(is_hit.sum())
                if k == 1:
                    assert hits == np.count_nonzero(ids==g)
                else:
                    assert is_hit[::17].sum() == sum(len(set(ids[i])&set(g[i])) for i in range(0,n,17))
                rounds = [read(folder/f"round{rep}.json") for rep in range(2)]
                for rep, row in enumerate(rounds):
                    assert (row["method"],row["K"],row["L"],row["n"],row["cpu"],row["threads"],
                            row["rep"],row["sha256"]) == (m,k,l,n,15,1,rep,sha), folder
                    assert row["seconds"] > 0 and math.isclose(row["qps"],n/row["seconds"],rel_tol=1e-13)
                if m in E255_CONTROLS:
                    previous = E255/"data"/ds/f"K{k}_P{l}"/m
                    old_chunks, old_sha = packet(previous/"raw",n,k)
                    assert chunks == old_chunks and sha == old_sha, previous
                    assert all(read(previous/f"round{rep}.json")["sha256"] == sha for rep in range(2))
                    parity += 1
                wall0, wall1 = (r["seconds"] for r in rounds)
                q0, q1 = (r["qps"] for r in rounds)
                formal_seconds += wall0+wall1
                group[m] = dict(dataset=label, dataset_key=ds, metric="raw-IP", method=m, K=k, L=l,
                                queries=n, hits=hits, recall=hits/(n*k), qps_mean=(q0+q1)/2,
                                qps_r1=q0, qps_r2=q1, wall_r1_s=wall0, wall_r2_s=wall1,
                                order_r1=rounds[0]["order"], order_r2=rounds[1]["order"],
                                cpu=15, threads=1, packet_sha256=sha)
            assert sorted(p["order_r1"] for p in group.values()) == list(range(1,len(METHODS)+1))
            assert all(p["order_r1"]+p["order_r2"] == 2*len(METHODS)+1 for p in group.values())
            for m, row in group.items():
                control = "GATE" if m.startswith("GATE") else "GT10"
                base = group[control]
                if m in RESIDUAL:
                    assert chunks_by_method[m][2:] == chunks_by_method[control][2:], (ds,k,l,m)
                hits_per_query = membership[m].sum(axis=1)
                control_per_query = membership[control].sum(axis=1)
                row.update(route_control=control, same_L_net_hits=row["hits"]-base["hits"],
                           same_L_recall_delta_pp=100*(row["recall"]-base["recall"]),
                           same_L_qps_delta_pct=ratio(row["qps_mean"],base["qps_mean"]),
                           queries_with_more_hits=int((hits_per_query>control_per_query).sum()),
                           queries_with_fewer_hits=int((hits_per_query<control_per_query).sum()),
                           queries_recall_below_10pct=int((10*hits_per_query<k).sum()))
            pairs[k,l] = group
            if l == 200:
                at200[k] = {m:(ids_by_method[m],route_ids(chunks_by_method[m],n)) for m in METHODS}
    return pairs, at200, gt, dict(e255_byte_identical_points=parity,formal_wall_seconds=formal_seconds)


def table(c, ds, m):
    gate = m in B_TABLES
    cap = 32 if m == "GATE+Greedy32" else 64
    hubs = (np.fromfile(c["gate_router"]["ids"],"<i4") if gate else native_b32_labels(c["table"]))
    frozen = Path(c["banks"][m])
    ids = np.fromfile(frozen/f"B{cap}.ids.i32","<i4").reshape(len(hubs),cap)
    counts = np.fromfile(frozen/f"B{cap}.counts.i8","u1")
    lookup = {int(hub): list(map(int,row[:count])) for hub,row,count in zip(hubs,ids,counts)}
    assert len(lookup) == len(hubs) == len(counts)
    return lookup


def unions(tables, routes):
    unique, raw = [], []
    for a,b,c in routes:
        rows = tables[a],tables[b],tables[c]
        unique.append(set().union(*rows))
        raw.append(sum(map(len,rows)))
    return unique,np.array(raw,dtype=np.int32)


def frequency_audit(rows, routes, event_queries, targets, nbase):
    hubs = list(rows)
    order = np.argsort(hubs)
    sorted_hubs = np.array(hubs)[order]
    slots = order[np.searchsorted(sorted_hubs,routes[event_queries])]
    encoded = (slots*nbase + targets[:,None]).ravel()
    keys,counts = np.unique(encoded,return_counts=True)
    slot,target = np.divmod(keys,nbase)
    positions = np.lexsort((target,-counts,slot))
    rank = target[positions]
    starts = np.searchsorted(slot[positions],np.arange(len(hubs)+1))
    for i,hub in enumerate(hubs):
        assert rows[hub] == rank[starts[i]:min(starts[i]+64,starts[i+1])].tolist(), hub


def bootstrap_mean(delta):
    generator = np.random.default_rng(257)
    values = np.empty(4000)
    for i in range(0,len(values),80):
        picks = generator.integers(0,len(delta),size=(80,len(delta)))
        values[i:i+80] = delta[picks].mean(axis=1)
    return np.quantile(values,(.025,.975))


def mechanism(ds, c, at200, gt):
    root = ROOT/"models"/ds
    label, previous, n = DATASETS[ds]
    bank = {m:table(c,ds,m) for m in RESIDUAL}
    build = {}
    for m in RESIDUAL:
        build[m] = read(root/m/"complete.json")
        r = build[m]
        h = r["hubs"]
        r["lookup_bytes"] = 8*(1<<(2*h-1).bit_length())
        if m == "Mixed64":
            r["historical_tail_compile_seconds"] = read(X/previous/"models/mixed/complete.json")["seconds"]
        else:
            r["historical_tail_compile_seconds"] = None

    training = {}
    for route_family, names in (("gt10", A_TABLES), ("gate", B_TABLES)):
        events = root/f"{route_family}_events"
        q = np.fromfile(events/"token_queries.i32","<i4")
        t = np.fromfile(events/"token_targets.i32","<i4")
        routes = np.fromfile(events/"routes.i32","<i4").reshape(len(LEVELS),n,3)
        assert all(np.array_equal(r,routes[0]) for r in routes)
        if route_family == "gt10":
            frequency_audit(bank["Freq64"],routes.reshape(-1,3),q,t,c["base"]["n"])
        for m in names:
            pool, raw = unions(bank[m],routes[0])
            unique = np.array(list(map(len,pool)))
            covered = sum(int(x) in pool[i%n] for i,x in zip(q,t))
            r = build[m]
            if m != "SingleL176-64":
                assert covered == r["fit_covered"], (ds,m,covered,r["fit_covered"])
            training[m] = dict(training_queries=n, training_events=len(q), training_covered=covered,
                               training_coverage=covered/len(q), compiler_fit_events=r["fit_events"],
                               compiler_fit_covered=r["fit_covered"], compiler_seconds=r["seconds"],
                               historical_mixed_tail_seconds=r["historical_tail_compile_seconds"],
                               nominal_B=r["capacity"], hubs=r["hubs"], table_payload_bytes=r["table_payload_bytes"],
                               table_lookup_ram_bytes=r["lookup_bytes"], table_postings=r["postings"],
                               training_raw_postings_mean=raw.mean(), training_unique_union_mean=unique.mean(),
                               training_duplicate_postings_mean=(raw-unique).mean(),
                               training_duplicate_postings_fraction=(raw-unique).sum()/raw.sum())

    held_out = {}
    for k, cases in at200.items():
        per_method = {}
        for m in RESIDUAL:
            baseline = "GATE" if m in B_TABLES else "GT10"
            main, routes = cases[baseline]
            final = cases[m][0]
            unique, raw = unions(bank[m],routes)
            union_sizes = np.array(list(map(len,unique)))
            dup = raw-union_sizes
            test_misses = covered = rescued = lost = 0
            effective = np.empty(len(gt),dtype=np.int32)
            for i, (result, completed, gs, candidates) in enumerate(zip(main,final,gt[:,:k],unique)):
                truth_set, before, after = set(gs), set(result), set(completed)
                missing = truth_set-before
                genuine_candidates = candidates-before
                assert after-before <= genuine_candidates, (ds,k,m,i)
                recover = (after-before)&truth_set
                covered_events = missing&candidates
                assert recover <= covered_events
                test_misses += len(missing)
                covered += len(covered_events)
                rescued += len(recover)
                lost += len((before-after)&truth_set)
                effective[i] = len(genuine_candidates)
            per_method[m] = (dict(test_queries=len(gt),test_raw_postings_mean=raw.mean(),
                                  test_unique_union_mean=union_sizes.mean(),
                                  test_duplicate_postings_mean=dup.mean(),
                                  test_duplicate_postings_fraction=dup.sum()/raw.sum(),
                                  test_unique_excluding_main_mean=effective.mean(),
                                  test_missing_members=test_misses,test_covered_missing_members=covered,
                                  test_missing_coverage=covered/test_misses,
                                  test_rescued_members=rescued,test_lost_members=lost,
                                  test_net_rescued_members=rescued-lost),dup)
        for m, (stats,dup) in per_method.items():
            delta = None if m in B_TABLES else per_method["Freq64"][1]-dup
            low, high = (None,None) if delta is None else bootstrap_mean(delta)
            held_out[k,m] = dict(**stats, duplicate_reduction_vs_freq_per_query=
                                 None if delta is None else delta.mean(),
                                 duplicate_reduction_ci95_low=low,duplicate_reduction_ci95_high=high)
    rows = [dict(dataset=label,dataset_key=ds,method=m,K=k,L=200,**training[m],**held_out[k,m])
            for k in (1,100) for m in RESIDUAL]
    return rows, build


def targets(ds, pairs, fixed_rows, methods):
    values = []
    for target in fixed_rows:
        k, minimum = int(target["K"]),int(target["target_hits"])
        assert math.ceil(Fraction(target["target_pct"])*3072*k/100) == minimum
        gates = {}
        for m in METHODS:
            eligible = [group[m] for (actual_k,_),group in pairs.items()
                        if actual_k == k and group[m]["hits"] >= minimum]
            gates[m] = max(eligible,key=lambda p:(p["qps_mean"],-p["L"]),default=None)
        for m in methods:
            p = gates[m]
            row = dict(dataset=DATASETS[ds][0],dataset_key=ds,K=k,target_recall_pct=float(target["target_pct"]),
                       target_hits=minimum,method=LABEL_B.get(m,m) if methods==B else m,
                       status="reached" if p else "not_reached")
            row.update({name: p[name] if p else None for name in
                        ("L","recall","hits","qps_mean","qps_r1","qps_r2")})
            for comp in (("GT10","Freq64","Greedy64","SingleL176-64","Mixed64") if methods==A else ("NSG","GATE","GT10")):
                b = gates[comp]
                row[f"qps_delta_pct_vs_{comp}"] = ratio(p["qps_mean"],b["qps_mean"]) if p and b else None
                row[f"slow_vs_fast_pct_vs_{comp}"] = (
                    ratio(min(p["qps_r1"],p["qps_r2"]),max(b["qps_r1"],b["qps_r2"])) if p and b else None)
            if methods == B:
                row.update(interaction(gates))
            values.append(row)
    return values


def run():
    receipt = read(ROOT/"timing_complete.json")
    assert receipt["status"] == "PASS_E257_TIMING" and set(receipt["datasets"]) == set(DATASETS)
    assert all(read(ROOT/"data"/ds/"complete.json")["public_GT_read"] is False for ds in DATASETS)
    specs = read(E213/"gt_eval.json")
    predeclared = csv_rows(historical(E254,"analysis/targets.csv"))
    points_a, points_b, targets_a, targets_b, mechanisms = [],[],[],[],[]
    for ds in DATASETS:
        print(f"{ds} scoring frozen held-out GT",flush=True)
        c = read(ROOT/"configs"/f"{ds}.formal.json")
        pairs, at200, gt, audit = score_dataset(ds, specs[ds])
        assert len(pairs)*len(METHODS) == receipt["datasets"][ds]
        assert audit["e255_byte_identical_points"] == len(pairs)*len(E255_CONTROLS)
        rows, build = mechanism(ds,c,at200,gt)
        for r in rows:
            assert r["test_net_rescued_members"] == pairs[r["K"],200][r["method"]]["same_L_net_hits"]
            if r["method"] in A_TABLES:
                mechanisms.append(r)
        for group in pairs.values():
            points_a.extend(group[m] for m in A)
            for m in B:
                r = build.get(m,{})
                points_b.append(dict(group[m],method=LABEL_B.get(m,m),
                    table_payload_bytes=r.get("table_payload_bytes",0), table_lookup_ram_bytes=r.get("lookup_bytes",0),
                    compiler_seconds=r.get("seconds"), **interaction(group)))
        fixed = [row for row in predeclared if row["dataset"] == ds]
        targets_a.extend(targets(ds,pairs,fixed,A))
        targets_b.extend(targets(ds,pairs,fixed,B))
        teacher = ROOT/"data"/f"{ds}.gate_teacher"
        old = read(teacher/"complete.json")
        for item in old["results"]:
            _, sha = packet(teacher/f"K100_L{item['L']}"/"raw",DATASETS[ds][2],100)
            assert sha == item["sha256"]
        audit.update(points=len(pairs)*len(METHODS),batches=2*len(pairs)*len(METHODS),
                     public_gt_sha256=specs[ds]["expected_sha256"],gate_teacher_seconds=old["elapsed_seconds"],
                     gate_teacher_search_seconds=sum(x["search_seconds"] for x in old["results"]),
                     compiler_build=build,held_out_mechanisms=rows)
        receipt.setdefault("scoring",{})[ds] = audit
    csv_write("ablation_compiler_points.csv",points_a)
    csv_write("ablation_compiler_targets.csv",targets_a)
    csv_write("ablation_compiler_mechanism.csv",mechanisms)
    csv_write("ablation_gate_plugin_points.csv",points_b)
    csv_write("ablation_gate_plugin_targets.csv",targets_b)
    write(ROOT/"analysis"/"audit.json",dict(receipt,scoring_status="PASS_E257_SCORING"))
    print("E257 scoring and packet audits passed",flush=True)


if __name__ == "__main__":
    run()
