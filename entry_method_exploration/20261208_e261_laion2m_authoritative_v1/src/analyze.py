"""Verify the native packets and report only observed fixed-recall QPS."""
import csv
from decimal import Decimal, ROUND_CEILING
import hashlib
import math
import re
import struct

import numpy as np

from data import DATA, N, D, TRAIN, TEST, RUN, fbin, sha, write_json
from run import CFG, INDICES, LOGS, MODELS, RESULTS, ROAR, HUBS, members, read, union

ANALYSIS = RUN/"analysis"
NATIVE = ("ids.i32", "distances.f32", "entry_ids.i32", "profile_distances.f32")
DISPLAY = {"GT10": "Ours-Route (GT10)", "Greedy32": "Ours-B32 (Greedy32)", "Greedy64": "Ours (Greedy64)"}
MAIN = ("NSG", "GATE", "HNSW", "RoarGraph", "GT10", "Greedy32", "Greedy64")
EXTRA = ("Freq64", "GATE+Greedy64", "HNSW+GT10", "HNSW+GT10+Greedy64")
COMPARATORS = ("NSG", "GATE", "HNSW", "RoarGraph", "GT10", "Greedy32", "Freq64", "HNSW+GT10")


def csv_write(name, rows):
    assert rows
    fields = list(dict.fromkeys(key for r in rows for key in r))
    with (ANALYSIS/name).open("w", newline="") as stream:
        out = csv.DictWriter(stream, fields)
        out.writeheader()
        out.writerows(rows)


def native_packet(path, k, n=TEST):
    raw = path/"raw"
    chunks = [(raw/file).read_bytes() for file in NATIVE]
    assert list(map(len, chunks)) == [n*k*4, n*k*4, n*12, n*12], path
    digest = hashlib.sha256(struct.pack("<QQ", n,k))
    for payload in chunks:
        digest.update(payload)
    digest.update(bytes(n*16))
    ids = np.frombuffer(chunks[0], "<i4").reshape(n,k)
    return ids, digest.hexdigest()


def result_point(method, k, level, rounds, ids, gt, raw, sweep):
    assert all(r["threads"] == 1 and r["cpu"] == 15 and math.isclose(r["qps"], TEST/r["seconds"])
               for r in rounds) and len(rounds) == 2
    assert ids.shape == (TEST, k) and ids.min() >= 0 and ids.max() < N
    hits = members(ids, gt).sum(axis=1)
    qps = [r["qps"] for r in rounds]
    return {"dataset":"LAION-2M", "metric":"raw-IP", "K":k, "method":DISPLAY.get(method,method),
            "arm":method, "parameter":level, "parameter_kind":"efSearch" if method.startswith("HNSW") else "L",
            "sweep":sweep, "n_queries":TEST, "hits":int(hits.sum()), "recall":float(hits.mean()/k),
            "query_failure_rate_lt_10pct":float((hits*10 < k).mean()) if k == 100 else None,
            "seconds_r1":rounds[0]["seconds"],"seconds_r2":rounds[1]["seconds"],
            "qps_r1":qps[0],"qps_r2":qps[1],"qps_mean":sum(qps)/2,"cpu":15,"threads":1,
            "repeat_match":True,"raw":str(raw.relative_to(RUN))}


def native_points(directory, gt, sweep):
    points = []
    for log in sorted(directory.glob("K*_P*/*/round0.json")):
        path = log.parent
        if not (path.parent/"complete.json").exists():
            continue
        a,b = read(log),read(path/"round1.json")
        k,level,arm = a["K"],a["param"],a["method"]
        ids,digest = native_packet(path,k)
        assert digest == a["sha256"] == b["sha256"], path
        points.append(result_point(arm,k,level,[a,b],ids,gt,path/"raw",sweep))
    return points


def points_from_disk(gt):
    config = read(CFG/"evaluation.json")
    nsg = native_points(RESULTS/"formal_nsg",gt,"main")
    hnsw = native_points(RESULTS/"formal_hnsw",gt,"main")
    roar = []
    for k in (1,100):
        for l in config["roar_grids"][str(k)]:
            path = ROAR/"raw"/f"K{k}_L{l}"
            rec = read(path/"result.json")
            for name, suffix in (("ids","u32"),("distances","f32")):
                assert all(sha(path/f"{name}.r{i}.{suffix}") == rec["sha256"][name] for i in (1,2))
            ids = np.fromfile(path/"ids.r1.u32","<u4").reshape(TEST,k)
            roar.append(result_point("RoarGraph",k,l,rec["rounds"],ids,gt,path,"main"))
    expected = {
        **{a:config["nsg_grids"] for a in ("NSG","GATE","GT10","Greedy32","Greedy64","Freq64","GATE+Greedy64")},
        **{a:config["hnsw_grids"] for a in ("HNSW","HNSW+GT10","HNSW+GT10+Greedy64")},
        "RoarGraph":config["roar_grids"]}
    formal = nsg+hnsw+roar
    for arm in MAIN + EXTRA:
        for k in (1,100):
            seen = sorted(p["parameter"] for p in formal if p["K"] == k and p["arm"] == arm)
            assert seen == expected[arm][str(k)], (arm, k, seen)
    gate = native_points(RESULTS/"formal_gate_check",gt,"gate_check")
    return sorted(formal,key=lambda p:(p["K"],p["arm"],p["parameter"])),gate


def targets(points):
    out = []
    for k, choices in read(CFG/"evaluation.json")["recall_targets"].items():
        k = int(k)
        for target in choices:
            threshold = int((Decimal(target)*TEST*k).to_integral_value(rounding=ROUND_CEILING))
            best = {}
            for arm in MAIN + EXTRA:
                qualifying = [p for p in points if (p["arm"],p["K"]) == (arm,k) and p["hits"] >= threshold]
                if qualifying:
                    best[arm] = max(qualifying, key=lambda p:(p["qps_mean"],-p["parameter"]))
            for arm in MAIN + EXTRA:
                point = best.get(arm,{})
                row = {"dataset":"LAION-2M","metric":"raw-IP","K":k,"target_recall":target,
                       "target_hits":threshold,"method":DISPLAY.get(arm,arm),"arm":arm,
                       "status":"reached" if point else "unreached_in_grid"}
                row.update({key:point.get(key) for key in
                            ("parameter","parameter_kind","hits","recall","qps_mean","qps_r1","qps_r2")})
                for comparator in COMPARATORS:
                    ref = best.get(comparator)
                    row[f"speedup_vs_{comparator}"] = point["qps_mean"]/ref["qps_mean"] if point and ref else None
                    row[f"slow_beats_fast_vs_{comparator}"] = (
                        min(point["qps_r1"],point["qps_r2"]) > max(ref["qps_r1"],ref["qps_r2"])
                        if point and ref else None)
                out.append(row)
    return out


def point(points, arm, k, l):
    return next(p for p in points if (p["arm"],p["K"],p["parameter"]) == (arm,k,l))


def memberships(raw, gt):
    ids = np.fromfile(raw/"ids.i32","<i4").reshape(len(gt), -1)
    return [set(map(int,row[m])) for row,m in zip(ids,members(ids,gt))]


def compiler(points, targets_table, gt):
    teacher = RUN/"events/GT10"
    routes = np.fromfile(teacher/"routes.i32","<i4").reshape(TRAIN,3)
    eq = np.fromfile(teacher/"token_queries.i32","<i4")
    et = np.fromfile(teacher/"token_targets.i32","<i4")
    test_raw = RUN/point(points,"GT10",100,200)["raw"]
    test_routes = np.fromfile(test_raw/"entry_ids.i32","<i4").reshape(TEST,3)
    initial = memberships(test_raw,gt)
    test_main = np.fromfile(test_raw/"ids.i32","<i4").reshape(TEST,100)
    method_dup = {}
    table_rows, per_query = [],[]
    for arm, cap in (("Freq64",64),("Greedy32",32),("Greedy64",64)):
        folder = MODELS/"tables"/arm
        training = list(union(folder,HUBS,routes,cap))
        repeat_train = np.array([slots-len(ids) for ids,slots in training])
        for row, (candidate_ids, slots) in enumerate(training):
            per_query.append({"split":"train","query":row,"arm":arm,"raw_postings":slots,
                              "unique_union":len(candidate_ids),"duplicate_postings":int(repeat_train[row])})
        covered = sum(int(t) in training[q][0] for q,t in zip(eq,et))
        receipt = read(folder/"complete.json")
        assert covered == receipt["fit_covered"] and receipt["fit_events"] == len(et)
        method = point(points,arm,100,200)
        result_raw = RUN/method["raw"]
        assert np.array_equal(np.fromfile(result_raw/"entry_ids.i32","<i4").reshape(TEST,3),test_routes)
        final = memberships(result_raw,gt)
        test = list(union(folder,HUBS,test_routes,cap))
        repeat_test = np.array([slots-len(ids) for ids,slots in test])
        method_dup[arm] = repeat_test
        added = np.array([len(b-a) for a,b in zip(initial,final)])
        lost = np.array([len(a-b) for a,b in zip(initial,final)])
        exact = np.array([len(c-set(r)) for (c,_),r in zip(test,test_main)])
        missing_covered = np.array([len((set(g)-a)&c) for g,a,(c,_) in zip(gt,initial,test)])
        assert int(added.sum()-lost.sum()) == method["hits"] - point(points,"GT10",100,200)["hits"]
        assert np.all(added <= missing_covered)
        for row in range(TEST):
            per_query.append({"split":"test","query":row,"arm":arm,"raw_postings":test[row][1],
                              "unique_union":len(test[row][0]),"duplicate_postings":int(repeat_test[row]),
                              "scored_after_main_exclusion":int(exact[row]),"covered_misses":int(missing_covered[row]),
                              "added_correct":int(added[row]),"lost_correct":int(lost[row])})
        table_rows.append({"arm":arm,"capacity":cap,"train_event_count":len(et),"F_T":covered,
                       "train_coverage":covered/len(et),"train_duplicate_per_query":repeat_train.mean(),
                       "train_raw_postings_per_query":np.mean([slots for _,slots in training]),
                       "test_raw_postings_per_query":np.mean([slots for _,slots in test]),
                       "test_duplicate_per_query":repeat_test.mean(),"test_unique_union_per_query":np.mean([len(ids) for ids,_ in test]),
                       "test_exact_after_main_exclusion_per_query":exact.mean(),"test_K":100,"test_L":200,
                       "test_miss_coverage":int(missing_covered.sum())/(TEST*100-sum(map(len,initial))),
                       "test_members_rescued":int(added.sum()),"test_members_lost":int(lost.sum()),
                       "test_net_rescue":int((added-lost).sum()),"test_recall":method["recall"],"test_qps_at_200":method["qps_mean"]})
    rng = np.random.default_rng(257)
    delta = method_dup["Freq64"] - method_dup["Greedy64"]
    boot = np.concatenate([delta[rng.integers(TEST,size=(100,TEST))].mean(1) for _ in range(40)])
    table_rows[-1].update(zip(("test_duplicate_reduction_mean","test_duplicate_reduction_p025","test_duplicate_reduction_p975"),
                              (delta.mean(),*np.quantile(boot,[.025,.975]))))
    for row in targets_table:
        if row["arm"] in ("Freq64","Greedy64") and row["status"] == "reached":
            table_rows.append({"arm":row["arm"],"test_K":row["K"],"target_recall":row["target_recall"],
                               "qualifying_L":row["parameter"],"qualifying_recall":row["recall"],
                               "qualifying_qps":row["qps_mean"],"speedup_vs_Freq64":row["speedup_vs_Freq64"]})
    csv_write("laion2m_compiler_per_query.csv",per_query)
    return table_rows


def process_usage(stage, suffix=""):
    path = LOGS/f"{stage}.time"
    txt = path.read_text()
    elapsed = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)",txt)[1]
    wall = 0
    for token in elapsed.split(":"):
        wall = wall*60+float(token)
    kb = int(re.search(r"Maximum resident set size \(kbytes\): (\d+)",txt)[1])
    assert "Exit status: 0" in txt and kb*1024 < 40_000_000_000, path
    return {f"wall_s{suffix}":wall,f"peak_RSS_bytes{suffix}":kb*1024,"receipt":str(path.relative_to(RUN))}


def costs(points, gate_points):
    nsg_rss = read(RESULTS/"formal_nsg/complete.json")
    roar_rss = read(ROAR/"complete.json")["index_load_rss_bytes"]
    roar_graph = INDICES/"roar.index"
    roar_structure = read(INDICES/"roar_audit.json")
    hnsw_mem = read(RESULTS/"formal_hnsw/complete.json")["memory"]
    out = [{"category":"build","component":stage,**process_usage(stage)} for stage in
           ("prepare","gt","nsg","hnsw","roar","gate_features","gate_labels","gate_train","gt10_fit",
            "router_hard","router_soft","router_gate")]
    for row in out:
        stage = row["component"]
        if stage == "roar":
            row.update(index_bytes=roar_graph.stat().st_size,graph_edges=roar_structure["edges"],
                       graph_vertices_reachable=roar_structure["reachable"],query_load_RSS_bytes=roar_rss,
                       query_max_RSS_bytes=max(r["resident_bytes"] for p in points if p["arm"]=="RoarGraph"
                                               for r in read(RUN/p["raw"]/"result.json")["rounds"]))
        elif stage == "nsg":
            row.update(index_bytes=(INDICES/"acosp_nsg.json").stat().st_size,
                       query_load_RSS_bytes=nsg_rss["index_load_rss_bytes"],
                       query_max_RSS_bytes=nsg_rss["query_resident_bytes"])
        elif stage == "hnsw":
            row.update(index_bytes=(INDICES/"hnsw.faiss").stat().st_size,base_bytes=hnsw_mem["base_bytes"],
                       graph_bytes=hnsw_mem["graph_bytes"],query_process_peak_RSS_bytes=process_usage("formal_hnsw")["peak_RSS_bytes"])
    for row in out:
        if row["component"] == "gt":
            rec = read(DATA/"gt_manifest.json")
            row.update(gt_train_s=rec["roles"]["train"]["seconds"],gt_test_s=rec["roles"]["test"]["seconds"])
    teacher_names = {"GT10":("teacher_full","GT10"),"GATE":("teacher_full","GATE")}
    builds = {"Greedy32":"GT10","Greedy64":"GT10","Freq64":"GT10","GATE+Greedy64":"GATE","HNSW+GT10+Greedy64":"HNSW",
              "Fit-Greedy64":"fit"}
    for method, teacher in builds.items():
        rec = read(MODELS/"tables"/method/"complete.json")
        event = read(RUN/"events"/teacher/"complete.json")
        r = {"category":"plugin_update","component":method,
             "compiler_core_s":rec["seconds"],"table_payload_bytes":rec["table_payload_bytes"],
             "events_materialization_s":event["seconds"], **process_usage("compile_"+method)}
        if teacher in teacher_names:
            scope,arm = teacher_names[teacher]
            paths = list((RESULTS/scope).glob(f"L*/{arm}_L*/round0.json"))
            assert len(paths) == 3
            r.update(teacher_batch_s=sum(read(p)["seconds"] for p in paths),
                     teacher_shared_process_peak_RSS_bytes=process_usage(scope)["peak_RSS_bytes"])
        elif teacher == "HNSW":
            results = read(RESULTS/"teacher_hnsw/complete.json")["results"]
            r.update(teacher_batch_s=sum(item["search_seconds"] for item in results),
                     teacher_shared_process_peak_RSS_bytes=process_usage("teacher_hnsw")["peak_RSS_bytes"])
        else:
            r.update(teacher_batch_s=read(RESULTS/"teacher_fit/L200/GT10_L200/round0.json")["seconds"],
                     teacher_shared_process_peak_RSS_bytes=process_usage("teacher_fit")["peak_RSS_bytes"])
        r.update(teacher_events_compiler_s=r["teacher_batch_s"]+r["events_materialization_s"]+r["wall_s"])
        out.append(r)
    for k in (1,100):
        for method in ("GT10","Greedy32","Greedy64","Freq64","GATE","GATE+Greedy64"):
            path = RESULTS/"profile_nsg"/f"K{k}_P200"/f"{method}_L200"
            normal = point(points,method,k,200)
            _,digest = native_packet(path,k)
            _,normal_digest = native_packet((RUN/normal["raw"]).parent,k)
            repeats = [read(path/f"round{i}.json") for i in (0,1)]
            assert digest == normal_digest == repeats[0]["sha256"] == repeats[1]["sha256"], path
            samples = np.concatenate([np.fromfile(path/f"stages{i}.f64","<f8").reshape(TEST,4) for i in (0,1)])
            assert np.isfinite(samples).all() and samples.min() >= 0
            means = samples.mean(axis=0)
            wall = np.mean([r["seconds"] for r in repeats])*1e6/TEST
            keys = ("Route","Main_Search","Lookup_Dedup","Score_Merge")
            out.append({"category":"L200_microseconds","component":method,"K":k,"L":200,
                        **{f"{key}_us":value for key,value in zip(keys,means)},
                        **{f"{key}_p95_us":value for key,value in zip(keys,np.quantile(samples,.95,axis=0))},
                        "other_us":wall-float(means.sum()),"instrumented_total_us":wall,
                        "ordinary_complete_us":1e6/normal["qps_mean"],"packet_parity":True})
    gate = read(MODELS/"gate_freeze.json")
    ref_l = gate["cal_control_L"] or 200
    for k in (1,100):
        fit = point(gate_points,"Fit-Greedy64",k,200)
        base = point(gate_points,"GT10",k,200)
        ref = point(gate_points,"GT10",100,ref_l) if k==100 else base
        out.append({"category":"offline_gate","component":"Fit-Greedy64","K":k,"L":200,
                    **gate,"test_Fit_Greedy64_recall":fit["recall"],"test_GT10_L200_recall":base["recall"],
                    "test_Fit_Greedy64_qps":fit["qps_mean"],"test_GT10_L200_qps":base["qps_mean"],
                    "test_cal_matched_control_L":ref["parameter"],"test_cal_matched_control_qps":ref["qps_mean"],
                    "test_cal_matched_control_recall":ref["recall"],"test_net_recall_vs_cal_L":fit["recall"]-ref["recall"],
                    "test_qps_ratio_vs_cal_L":fit["qps_mean"]/ref["qps_mean"],
                    "test_selected_arm":"Fit-Greedy64" if gate["decision"]=="ENABLE" else "GT10",
                    "test_selected_qps":fit["qps_mean"] if gate["decision"]=="ENABLE" else base["qps_mean"]})
    return out


def plots(points):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter, ScalarFormatter

    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":9,"pdf.fonttype":42,
                         "axes.spines.top":False,"axes.spines.right":False,
                         "axes.titleweight":"semibold","figure.dpi":130})
    colors = {"NSG":"#57636D","GATE":"#9467BD","HNSW":"#27837C","RoarGraph":"#C3772A",
              "GT10":"#2671B8","Greedy32":"#75A8D1","Greedy64":"#B43B48","GATE+Greedy64":"#8E43A6",
              "HNSW+GT10":"#266395","HNSW+GT10+Greedy64":"#B43B48"}
    markers = ("o","s","^","D","P","v","X")
    panels = [(1,MAIN,"(a) Main comparison · K = 1"),(100,MAIN,"(b) Main comparison · K = 100"),
              (100,("GATE","GATE+Greedy64","GT10","Greedy64"),"(c) Route × completion · K = 100"),
              (100,("HNSW","HNSW+GT10","HNSW+GT10+Greedy64"),"(d) Frozen HNSW · K = 100")]
    fig, axes = plt.subplots(2,2,figsize=(11,7.6),layout="constrained")
    for ax,(k,arms,title) in zip(axes.flat,panels):
        low, high = 1.,0.
        for i,arm in enumerate(arms):
            series = sorted((p for p in points if (p["K"],p["arm"])==(k,arm) and p["recall"]>=.45),
                            key=lambda p:(-p["recall"],-p["qps_mean"]))
            frontier, max_qps = [],0
            for p in series:
                if p["qps_mean"] > max_qps:
                    frontier.append(p)
                    max_qps = p["qps_mean"]
            xy = sorted((p["recall"],p["qps_mean"]) for p in frontier)
            if not xy:
                continue
            x,y = zip(*xy)
            low,high = min(low,min(x)),max(high,max(x))
            ax.plot(x,y,label=DISPLAY.get(arm,arm),color=colors[arm],marker=markers[i],
                    linewidth=1.5,markersize=3,alpha=.94)
        ax.set_title(title,loc="left",pad=7)
        ax.set_xlabel(f"Recall@{k}")
        ax.set_ylabel("Queries per second")
        ax.set_yscale("log")
        if high>low:
            ax.set_xlim(max(0,low-.015),min(1.005,high+.015))
        ax.xaxis.set_major_formatter(PercentFormatter(1,decimals=0))
        ax.yaxis.set_major_formatter(ScalarFormatter())
        ax.grid(alpha=.2,which="major")
        ax.legend(loc="best",frameon=True,framealpha=.90,fontsize=7.4,ncol=1 if len(arms)<6 else 2)
    fig.suptitle("LAION-2M  ·  2 million images, independent text queries, raw inner product",
                 fontsize=13,fontweight="semibold")
    fig.savefig(ANALYSIS/"fig_laion2m_overview.pdf")
    fig.savefig(ANALYSIS/"fig_laion2m_overview.png",dpi=275)
    plt.close(fig)


def comparisons(table, method, control):
    field, strict = f"speedup_vs_{control}", f"slow_beats_fast_vs_{control}"
    rows = [r for r in table if r["arm"] == method and r.get(field) is not None]
    if not rows:
        return (0,0,0,None)
    return len(rows),sum(r[field]>1 for r in rows),sum(r[strict] for r in rows),max(rows,key=lambda r:r[field])


def report(points, target_rows, mechanism, overhead):
    inputs = read(DATA/"data_manifest.json")
    family = read(MODELS/"family_freeze.json")
    timing = [r for r in overhead if r["category"] == "L200_microseconds"]
    cal = [r for r in overhead if r["category"] == "offline_gate"]
    sample = []
    for k in (1,100):
        reached = [(r["target_recall"],r["arm"]) for r in target_rows if r["K"]==k and r["status"]=="reached"]
        preferred = sorted(set(t for t,_ in reached),key=float,reverse=True)
        if preferred:
            coverage = {t:sum(t==t0 and a in MAIN for t0,a in reached) for t in preferred}
            peak = max(coverage.values())
            chosen = [t for t in preferred if coverage[t]==peak][:2]
            sample.extend((k,t) for t in reversed(chosen))
    head = [
        "# E261_laion2m_authoritative_v1",
        "",
        f"LAION-2M 来自 [LAION-400M 官方嵌入](https://deploy.laion.ai/)。两百万底库图像均为 512 维 float32，使用原始内积。"
        f"测试使用 3,072 条不同分片的文本查询，训练 24,192 条（fit 19,353，校准 4,839）。",
        "",
        f"训练与测试逐字节交集为 0，和 WebVid、COCO、Flickr30k 公共查询交集均为 0。"
        f"预处理剔除 {inputs['query_rejected']['webvid_identical']} 条 WebVid 同字节候选。"
        f"底库范数 P01/P50/P99 为 {inputs['norms']['base']['quantiles']['p01']:.6f}/"
        f"{inputs['norms']['base']['quantiles']['p50']:.6f}/{inputs['norms']['base']['quantiles']['p99']:.6f}。"
        f"真实 K1/K100 共 {len(points)} 点、{2*len(points)} 批，CPU15 单线程，两遍原生返回一致。"
        f"GT10 校准选择 **{family['family']}**。",
        "",
        "## 固定召回门槛",
        "",
        "表内是实际最快达标 QPS。星号标出该行最高 QPS。短横线表示测量网格内未达到。",
        "",
        "| K | 目标 | NSG | GATE | HNSW | RoarGraph | Ours-Route | Ours-B32 | Ours |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for k,t in sample:
        rows = {r["arm"]:r["qps_mean"] for r in target_rows if (r["K"],r["target_recall"])==(k,t)}
        best = max((rows[a] or 0 for a in MAIN))
        numbers = ["—" if rows[a] is None else f"{rows[a]:,.0f}" + ("*" if rows[a]==best else "") for a in MAIN]
        head.append(f"| {k} | {float(t):.1%} | " + " | ".join(numbers) + " |")
    head += [
        "",
        "| 对照 | 共同达标 | 均值更快 | 慢遍仍快 | 最高达标 QPS 比 |",
        "|---|---:|---:|---:|---|",
    ]
    cmp = [("Greedy64","NSG"),("Greedy64","GATE"),("Greedy64","RoarGraph"),("Greedy64","HNSW"),("Greedy64","GT10"),
           ("Greedy64","Greedy32"),("Greedy64","Freq64"),("GATE+Greedy64","GATE"),
           ("HNSW+GT10","HNSW"),("HNSW+GT10+Greedy64","HNSW"),("HNSW+GT10+Greedy64","HNSW+GT10")]
    for arm,base in cmp:
        n,win,strict,best = comparisons(target_rows,arm,base)
        column = "—" if best is None else f"{best[f'speedup_vs_{base}']:.3f}×（K{best['K']}，{float(best['target_recall']):.1%}）"
        head.append(f"| {DISPLAY.get(arm,arm)} / {DISPLAY.get(base,base)} | {n} | {win} | {strict} | {column} |")
    head += ["","## 编译、分段与自动开关","",
             "| 表 | 训练 F(T) | 测试重复项/查询 | K100/L200 净救回 | K100/L200 QPS |",
             "|---|---:|---:|---:|---:|"]
    for r in mechanism[:3]:
        head.append(f"| {r['arm']} | {r['F_T']:,}（{r['train_coverage']:.2%}） | {r['test_duplicate_per_query']:.2f} | "
                    f"{r['test_net_rescue']:+,} | {r['test_qps_at_200']:,.0f} |")
    row = next(r for r in timing if r["K"]==100 and r["component"]=="Greedy64")
    head.append("")
    head.append(f"Ours 在 K100/L200 的 Route、Main Search、Lookup+Dedup、Score+Merge 分别为 "
                f"{row['Route_us']:.2f}、{row['Main_Search_us']:.2f}、{row['Lookup_Dedup_us']:.2f}、"
                f"{row['Score_Merge_us']:.2f} μs/query。独立插桩返回与正式计时一致。")
    roll = next(r for r in cal if r["K"]==100)
    cal_delta = roll["cal_latency_delta_recall"]
    delta_label = f"{cal_delta*100:+.3f} pp" if cal_delta is not None else "无可匹配点"
    head += ["",f"自动开关 **{roll['decision']}**。校准漏点覆盖 {roll['cal_miss_coverage']:.2%}，"
             f"同 L200 净救回 {roll['cal_net_rescues_per_query']:+.3f} 个/查询，"
             f"同延迟预算 ΔRecall {delta_label}（GT10 L{roll['cal_control_L']}）。"
             f"测试按该对照 L 得到 {roll['test_net_recall_vs_cal_L']*100:+.3f} pp、"
             f"{roll['test_qps_ratio_vs_cal_L']:.3f}× QPS。"]
    head += ["","## 离线成本","",
             "| 环节 | 完整墙钟 s | 峰值 RSS GB | 文件 GB |",
             "|---|---:|---:|---:|"]
    for name,label in (("gt","精确 GT100"),("nsg","NSG 构建"),("hnsw","HNSW 构建"),("roar","RoarGraph 整图重构"),
                       ("gate_features","GATE 特征"),("gate_labels","GATE 标签"),("gate_train","GATE 训练"),
                       ("gt10_fit","QGT 与 GT10 画像"),("Greedy64","Greedy64 编译")):
        r = next(o for o in overhead if o["component"]==name and o["category"]!="L200_microseconds")
        gb = r.get("index_bytes",r.get("table_payload_bytes"))
        size = f"{gb/1e9:.6f}" if gb else "—"
        head.append(f"| {label} | {r['wall_s']:.2f} | {r['peak_RSS_bytes']/1e9:.3f} | {size} |")
    plugin = next(r for r in overhead if r["category"]=="plugin_update" and r["component"]=="Greedy64")
    roar = next(r for r in overhead if r["component"]=="roar")
    stage_rss = max(plugin["peak_RSS_bytes"],plugin["teacher_shared_process_peak_RSS_bytes"])
    head += ["", f"冻结图 Greedy64 更新的教师查询、事件整理、编译合计 {plugin['teacher_events_compiler_s']:.2f} s，"
             f"测得分阶段峰值 RSS 最大 {stage_rss/1e9:.3f} GB。RoarGraph 查询载入 RSS "
             f"{roar['query_load_RSS_bytes']/1e9:.3f} GB，查询阶段最大实测 RSS {roar['query_max_RSS_bytes']/1e9:.3f} GB。"
             "HNSW 索引在插件测量前后全文件 SHA-256 一致。",
             "",
             f"RoarGraph 官方入口通过训练 GT100 接入文本监督。构建和搜索使用原底库数值。"
             f"从冻结入口实际可达 {roar['graph_vertices_reachable']:,}/{N:,} 个节点。"]
    n,win,strict,_ = comparisons(target_rows,"Greedy64","GT10")
    g_n,g_win,_,_ = comparisons(target_rows,"GATE+Greedy64","GATE")
    h_n,h_win,_,_ = comparisons(target_rows,"HNSW+GT10+Greedy64","HNSW+GT10")
    head += ["","## 结论","",
             f"- 完整 Ours 相对单独画像路由赢得 {win}/{n} 个共同召回门槛，慢遍仍领先 {strict} 个。"
             f"跨路由 GATE 插件赢得 {g_win}/{g_n} 个，跨索引 HNSW 插件相对其纯路由赢得 {h_win}/{h_n} 个。",
             f"- 自动开关冻结为 {roll['decision']}。各门槛的实际达标 L/ef 和两遍波动见 CSV。",
             "",
             "[逐点](analysis/laion2m_main_points.csv) · [固定门槛](analysis/laion2m_main_targets.csv) · "
             "[成本、分段与开关](analysis/laion2m_overhead_and_gate.csv) · [编译机制](analysis/laion2m_compiler_mechanism.csv) · "
             "[PDF](analysis/fig_laion2m_overview.pdf) · [PNG](analysis/fig_laion2m_overview.png)"]
    assert len(head) <= 110
    (RUN/"report.md").write_text("\n".join(head)+"\n")


def main():
    assert read(RUN/"timing_complete.json")["status"] == "PASS_E261_TIMING"
    gt_path = DATA/"test.gt.bin"
    assert sha(gt_path) == read(DATA/"gt_manifest.json")["roles"]["test"]["sha256"]
    gt = fbin(gt_path,"<i4")
    points, gate_points = points_from_disk(gt)
    table = targets(points)
    overhead = costs(points,gate_points)
    mechanism = compiler(points,table,gt)
    csv_write("laion2m_main_points.csv",points+gate_points)
    csv_write("laion2m_main_targets.csv",table)
    csv_write("laion2m_overhead_and_gate.csv",overhead)
    csv_write("laion2m_compiler_mechanism.csv",mechanism)
    plots(points)
    report(points,table,mechanism,overhead)
    audit = {"formal_main_points":len(points), "gate_check_points":len(gate_points),
             "formal_main_batches":2*len(points), "fixed_target_rows":len(table),
             "profile_points":sum(r["category"]=="L200_microseconds" for r in overhead),
             "timing_and_native_repeat_parity":True,"gt100_test_sha256":sha(gt_path),
             "gt10_family":read(MODELS/"family_freeze.json")["family"],
             "gate_decision":read(MODELS/"gate_freeze.json")["decision"]}
    write_json(ANALYSIS/"audit.json",audit)
    evidence = [RUN/"report.md",RUN/"formal_freeze.json",RUN/"timing_complete.json",*ANALYSIS.glob("*")]
    write_json(RUN/"seal.json", {"status":"SEALED_E261",**audit,
               "files":{str(p.relative_to(RUN)):sha(p) for p in sorted(evidence) if p.is_file()}})
    print(audit,flush=True)


if __name__ == "__main__":
    main()
