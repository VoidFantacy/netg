"""Audit native outputs, join the sealed E255 tables, and render the paper figures."""
from collections import Counter, defaultdict
import csv
from io import StringIO
import json
import math
from pathlib import Path
import subprocess

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator, NullFormatter

from inputs import DATASETS, E255, EXPERIMENTS, ROOT, config, digest, from_seal, public_queries, read, vectors, verify, write
from run import GRIDS, Y, actual_hits, scope_for, truth

MB = 1_000_000
METHODS = ("NSG", "GATE", "HNSW", "RoarGraph", "GT10", "GT10+B32", "GT10+Mixed64")
MAIN = {
    "COCO": (.99, .97), "Flickr30k": (.995, .975),
    "WebVid 2.5M": (.84, .755), "Yandex first10M": (.92, .90),
}
COLORS = {
    "NSG": ("#64748b", "o", (0, (3, 2))),
    "GATE": ("#86559a", "P", (0, (5, 2))),
    "HNSW": ("#008671", "D", (0, (2, 1))),
    "RoarGraph": ("#151c2b", "X", "-"),
    "GT10": ("#2e6eac", "^", "-"),
    "GT10+B32": ("#b47919", "v", (0, (5, 2, 1, 2))),
    "GT10+Mixed64": ("#b32b46", "s", "-"),
}
SPEED_COLUMNS = {
    "NSG": "NSG", "GATE": "GATE", "HNSW": "HNSW", "RoarGraph": "RoarGraph", "GT10": "GT10",
    "GT10+B32": "GT10_B32", "GT10+Mixed64": "GT10_Mixed64",
}


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def csv_output(name, rows):
    path = ROOT/"analysis"/name
    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(buffer.getvalue())


def audit_dataset(dataset, c):
    scope = scope_for(dataset)
    receipt = read(scope/"build.json")
    build_source = read(scope/"build_inputs.json")
    assert build_source["exact_eval_train_overlap"] == 0 and build_source["training_topk"] == 100
    assert build_source["train_queries"] == build_source["unique_training_vectors"]
    assert receipt["max_threads"] == 16 and receipt["requested_threads"] == 16
    assert receipt["peak_rss_bytes"] > 0 and receipt["wall_seconds"] > 0
    if receipt["status"] == "aborted":
        assert dataset == Y and receipt["abort_reason"] and not (scope/"roar.index").exists()
        return [], dict(build_status="aborted", reason=receipt["abort_reason"])

    complete = read(scope/"complete.json")
    verify(scope/"roar.index", receipt["index"])
    graph = json.loads(subprocess.check_output([str(ROOT/"bin/graph_audit"), str(scope/"roar.index")]))
    assert graph["entry"] == receipt["entry_id"] and graph["vertices"] == c["base"]["n"]
    assert (graph["min_degree"],graph["max_degree"]) == (receipt["min_degree"],receipt["max_degree"])
    graph["exact_average_degree"] = graph["edges"]/graph["vertices"]

    gt = truth(dataset, c)
    exact_hits = actual_hits(scope, gt, c["base"]["n"])
    assert exact_hits == {(r["K"],r["L"]):r["hits"] for r in complete["counts"]}
    assert complete["points"]*2 == complete["batches"] == 2*len(exact_hits)
    assert all(set(seed) <= {l for (topk,l) in exact_hits if topk == k} for k,seed in GRIDS.items())
    rows, walls, rss, load_rss, load_delta = [], [], [], [], []
    max_score_error = 0.0
    physical, queries = public_queries(c)
    assert len(physical) == 3072
    base = vectors(c["base"])
    score_rows = np.arange(0,3072,307, dtype=int)
    for (k,l), count in sorted(exact_hits.items()):
        point = scope/"raw"/f"K{k}_L{l}"
        p = read(point/"result.json")
        assert (p["K"],p["param_L"],p["Nq"]) == (k,l,3072) and l >= k
        r1,r2 = p["rounds"]
        for field,suffix in (("ids","u32"),("distances","f32")):
            for repeat in (r1,r2):
                expected = repeat[field+"_sha256"]
                path = point/f"{field}.r{repeat['rep']}.{suffix}"
                verify(path, dict(size=3072*k*4, sha256=expected))
            assert r1[field+"_sha256"] == r2[field+"_sha256"]
        ids = np.fromfile(point/"ids.r1.u32","<u4").reshape(3072,k)
        actual = np.fromfile(point/"distances.r1.f32","<f4").reshape(3072,k)
        gt_sorted = np.sort(gt[:,:k], axis=1)
        query_offset = c["base"]["n"] * np.arange(3072,dtype=np.int64)[:,None]
        truth_index = (gt_sorted + query_offset).ravel()
        returned = ids + query_offset
        pos = np.clip(np.searchsorted(truth_index,returned), 0, len(truth_index)-1)
        assert int((truth_index[pos] == returned).sum()) == count
        expected_d = -np.einsum("nkd,nd->nk", base[ids[score_rows]].astype("f8"), queries[score_rows])
        delta = abs(expected_d-actual[score_rows])
        assert np.all(delta <= 8e-5 + 5e-6*abs(expected_d)), (dataset,k,l,delta.max())
        max_score_error = max(max_score_error, float(delta.max()))
        for rep, r in enumerate((r1,r2),1):
            assert r["rep"] == rep and r["threads"] == 1 and r["cpu"] == 15
            assert math.isclose(r["qps"],3072/r["wall_seconds"],rel_tol=1e-13)
            walls.append(r["wall_seconds"])
            rss.append(r["rss_bytes"])
        load_rss.append(p["query_rss_loaded_bytes"])
        load_delta.append(p["load_rss_delta_bytes"])
        rows.append(dict(dataset=DATASETS[dataset][0], metric="raw-IP", method="RoarGraph", K=k, param_L=l,
                         recall=count/(3072*k), qps_mean=(r1["qps"]+r2["qps"])*.5, qps_r1=r1["qps"],qps_r2=r2["qps"]))
    return rows, dict(build_status="built", graph=graph, points=len(rows), batches=len(walls), wall_seconds=sum(walls),
                      query_rss_loaded_bytes=max(load_rss), query_rss_max_sampled_bytes=max(rss),
                      index_load_rss_delta_bytes=max(load_delta),
                      checked_raw_ip_scores=len(score_rows)*sum(r["K"] for r in rows), max_abs_score_error=max_score_error)


def compare_targets(ours, audit):
    source = read_csv(E255/"analysis/unified_targets.csv")
    original_points = defaultdict(list)
    for p in read_csv(E255/"analysis/unified_points.csv"):
        if p["dataset"] in audit:
            original_points[p["dataset"],int(p["K"]),p["method"]].append(p)
    targets = defaultdict(dict)
    for r in source:
        if r["dataset"] in audit:
            assert r["metric"] == "raw-IP"
            targets[r["dataset"],int(r["K"]),int(r["target_hits"])][r["method"]] = r
    out = []
    for (name,k,hits), baselines in targets.items():
        assert set(baselines) == set(METHODS)-{"RoarGraph"}
        sample = baselines["NSG"]
        for method, row in baselines.items():
            eligible = [p for p in original_points[name,k,method] if round(float(p["recall"])*3072*k) >= hits]
            original = max(eligible, key=lambda p: (float(p["qps_mean"]),-int(p["param_L_or_ef"])), default=None)
            if original is None:
                assert row["status"] == "not_reached" and not row["qps_mean"]
            else:
                assert row["status"] == "reached"
                for field in ("param_L_or_ef","recall","qps_mean","qps_r1","qps_r2"):
                    assert row[field] == original[field], (name,k,hits,method,field)
        reached = [r for r in ours if r["dataset"] == name and r["K"] == k and round(r["recall"]*3072*k) >= hits]
        best = max(reached, key=lambda r: (r["qps_mean"],-r["param_L"]), default=None)
        status = "reached" if best else ("build_aborted" if audit[name]["build_status"] == "aborted" else "not_reached")
        baselines["RoarGraph"] = dict(status=status, param_L_or_ef=best["param_L"] if best else "",
                                     recall=best["recall"] if best else "", qps_mean=best["qps_mean"] if best else "",
                                     qps_r1=best["qps_r1"] if best else "", qps_r2=best["qps_r2"] if best else "",
                                     timing_source="E256")
        for method in METHODS:
            r = baselines[method]
            line = dict(dataset=name, metric="raw-IP", K=k, target_recall=sample["target_recall"],
                        target_hits=hits, method=method, timing_source=r["timing_source"], status=r["status"],
                        param_L_or_ef=r["param_L_or_ef"], recall=r["recall"], qps_mean=r["qps_mean"],
                        qps_r1=r["qps_r1"], qps_r2=r["qps_r2"])
            for other in METHODS:
                a,b = r["qps_mean"], baselines[other]["qps_mean"]
                line["speedup_vs_"+SPEED_COLUMNS[other]] = float(a)/float(b) if a and b else ""
            g = baselines["RoarGraph"]
            line["slow_qps_vs_RoarGraph_fast"] = (
                min(float(r["qps_r1"]),float(r["qps_r2"]))/max(float(g["qps_r1"]),float(g["qps_r2"]))
                if r["qps_mean"] and g["qps_mean"] else ""
            )
            out.append(line)
    return out


def historic_teacher(dataset):
    source = EXPERIMENTS/DATASETS[dataset][1]
    if dataset in ("coco", "webvid2_5m_light_v1"):
        path = "logs/teacher.log"
        from_seal(source,[path])
        rounds = [json.loads(line) for line in (source/path).read_text().splitlines() if line.startswith('{"L":')]
        assert {r["L"] for r in rounds} == {176,192,200,208} and all(r["threads"] == 1 for r in rounds)
        return sum(r["seconds"] for r in rounds), f"{source.name}/{path}"
    return None, ""


def overhead(audit):
    old = read_csv(E255/"analysis/index_overhead.csv")
    rows = []
    for dataset,(name,_) in DATASETS.items():
        if name not in audit:
            continue
        build = read(scope_for(dataset)/"build.json")
        inputs = read(scope_for(dataset)/"build_inputs.json")
        built = build["status"] == "built"
        teacher, teacher_source = historic_teacher(dataset)
        original = {r["method"]:r for r in old if r["dataset"] == name}
        extras = dict(
            timing_source="E256", status=build["status"], offline_scope="whole graph process",
            build_observed_wall_s=build["wall_seconds"], build_estimated_wall_s=build.get("estimated_wall_seconds",""),
            build_abort_reason=build.get("abort_reason",""), projection_stage_s=build.get("projection_seconds",""),
            connectivity_stage_s=build.get("connectivity_seconds",""), format_preparation_s=inputs["prepare_seconds"],
            query_process_rss_after_load_MB=audit[name].get("query_rss_loaded_bytes",0)/MB if built else "",
            query_process_rss_max_sample_MB=audit[name].get("query_rss_max_sampled_bytes",0)/MB if built else "",
            deployment_payload_base_plus_graph_MB=(build["index"]["bytes"]+inputs["n"]*inputs["d"]*4)/MB if built else "",
            mixed64_recorded_teacher_body_s="", mixed64_train_stage_includes_compile="",
        )
        blank = dict.fromkeys(original["NSG"],"")
        base = inputs["n"]*inputs["d"]*4/MB
        roar = blank | dict(dataset=name,metric="raw-IP",method="RoarGraph",
                            index_storage_MB=build["index"]["bytes"]/MB if built else "",
                            index_load_rss_MB=audit[name]["index_load_rss_delta_bytes"]/MB if built else "",
                            base_vector_ram_MB=base, plugin_ram_MB=0,
                            offline_index_build_s=build.get("indexing_seconds",""), offline_index_threads=16,
                            offline_index_end_to_end_s=build["wall_seconds"] if built else "",
                            offline_index_peak_build_rss_MB=build["peak_rss_bytes"]/MB,
                            receipts=f"data/{dataset}/build.json")
        for method in METHODS:
            if method == "RoarGraph":
                rows.append(roar | extras)
            else:
                r = original[method]
                r_extra = dict.fromkeys(extras,"") | dict(timing_source="E255",status="sealed",
                             offline_scope="frozen-graph plugin" if method.startswith("GT10") else "baseline index and method stages")
                if method == "GT10+Mixed64":
                    if teacher is not None:
                        r_extra["mixed64_recorded_teacher_body_s"] = teacher
                        r = r | dict(receipts=r["receipts"]+" | "+teacher_source)
                    else:
                        r_extra["mixed64_train_stage_includes_compile"] = "yes"
                rows.append(r | r_extra)
    return rows


def make_figures(ours, targets, finished):
    source = read_csv(E255/"analysis/unified_points.csv")
    points = [r | dict(K=int(r["K"]),param_L=int(r["param_L_or_ef"]),recall=float(r["recall"]),
                       qps_mean=float(r["qps_mean"])) for r in source if r["dataset"] in finished] + ours
    plt.rcParams.update({
        "font.family":"DejaVu Sans", "font.size":9, "pdf.fonttype":42,
        "axes.spines.top":False, "axes.spines.right":False, "axes.edgecolor":"#637080",
        "axes.linewidth":.65, "xtick.major.width":.65, "ytick.major.width":.65,
        "savefig.facecolor":"white", "axes.labelcolor":"#18222c",
    })

    for k in (1,100):
        nrows,ncols = (1,3) if len(finished) == 3 else (2,2)
        fig, axes = plt.subplots(nrows,ncols,figsize=(11.4,3.55) if nrows==1 else (9.3,6.5), squeeze=False)
        fig.subplots_adjust(left=.077,right=.982,top=.837 if nrows==1 else .87,bottom=.16 if nrows==1 else .085,
                            wspace=.31,hspace=.43)
        legend = []
        for i,(ax,dataset) in enumerate(zip(axes.flat,finished)):
            local = [r for r in points if (r["dataset"],r["K"]) == (dataset,k)]
            limits = [float(r["target_recall"])*100 for r in targets if (r["dataset"],r["K"]) == (dataset,k)]
            top = max(r["recall"]*100 for r in local)
            lower = min(limits)-max(.18, .18*(top-min(limits)))
            upper = min(100.35,top+max(.08,.045*(top-lower)))
            focused = [r["qps_mean"] for r in local if r["recall"]*100 >= lower]
            full = ax.inset_axes([.065,.10,.38,.32], facecolor="white")
            for method in METHODS:
                series = sorted((r for r in local if r["method"] == method),key=lambda r:r["param_L"])
                color, marker, line = COLORS[method]
                x,y = [p["recall"]*100 for p in series],[p["qps_mean"] for p in series]
                profile = 1.75 if method in ("RoarGraph","GT10+Mixed64") else 1.1
                stride = max(1, math.ceil(len(series)/13))
                artist, = ax.plot(x,y,c=color,label=method,linestyle=line,linewidth=profile,marker=marker,
                                  markersize=4.2 if method=="RoarGraph" else 3.0,markevery=stride,
                                  markeredgewidth=.55, markerfacecolor="white", zorder=4 if method=="RoarGraph" else 3)
                full.plot(x,y,c=color,linestyle=line,linewidth=.8)
                if i==0:
                    legend.append(artist)

            ax.set_title(dataset,loc="left",fontsize=11,fontweight="semibold",pad=5)
            ax.set_yscale("log")
            ax.yaxis.set_major_locator(LogLocator(base=10,subs=(1.,2.,5.),numticks=8))
            ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y/1000:g}k" if y>=1000 else f"{y:g}"))
            ax.yaxis.set_minor_formatter(NullFormatter())
            ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
            ax.grid(axis="y",color="#dde4ec",linewidth=.65)
            ax.set_axisbelow(True)
            ax.set_xlim(lower,upper)
            ax.set_ylim(min(focused)*.80,max(focused)*1.34)
            ax.set_xlabel(f"Recall@{k} (%)",labelpad=3)
            if i % ncols == 0:
                ax.set_ylabel("Queries per second",labelpad=4)

            full.set_yscale("log")
            full.xaxis.set_major_locator(MaxNLocator(nbins=3,integer=True))
            full.tick_params(axis="x",labelsize=6,pad=1,length=2)
            full.set_yticks([],minor=False)
            full.set_yticks([],minor=True)
            full.set_title("Full recall range",fontsize=6.6,loc="left",pad=1.7)
            for spine in full.spines.values():
                spine.set_visible(True)
                spine.set_linewidth(.45)
                spine.set_edgecolor("#a7b2bf")
        fig.legend(handles=legend, loc="upper center", ncol=7, fontsize=9, frameon=False,
                   bbox_to_anchor=(.5,.991), handletextpad=.45, columnspacing=1.45)
        output = ROOT/"analysis"/f"fig_roargraph_k{k}"
        fig.savefig(output.with_suffix(".pdf"))
        fig.savefig(output.with_suffix(".png"),dpi=320)
        plt.close(fig)


def qps(value):
    return f"{float(value):,.0f}" if value else "—"


def number(value, precision=2):
    return f"{float(value):,.{precision}f}" if value is not None and value != "" else "—"


def report(ours, targets, costs, audit):
    groups = defaultdict(dict)
    for r in targets:
        groups[r["dataset"],r["K"],float(r["target_recall"])][r["method"]] = r
    shared, graph_wins, mixed_wins, best_e255_wins = Counter(), Counter(), Counter(), Counter()
    all_measured = 0
    for (name,k,target), comparison in groups.items():
        g = comparison["RoarGraph"]["qps_mean"]
        old = [float(r["qps_mean"]) for method,r in comparison.items() if method != "RoarGraph" and r["qps_mean"]]
        m = comparison["GT10+Mixed64"]["qps_mean"]
        if g and old:
            all_measured += 1
            graph_wins[name] += float(g) > max(old)
            best_e255_wins[name] += max(old) > float(g)
        if g and m:
            shared[name] += 1
            mixed_wins[name] += float(m) > float(g)
    blocks = [
        "# E256_roargraph_baseline_v1", "",
        f"RoarGraph 在 {sum(a['build_status']=='built' for a in audit.values())} 集完成 {len(ours)} 点、{2*len(ours)} 个完整批次。"
        f"在 {all_measured} 个与 E255 至少一臂共同达标的门槛中，RoarGraph 最快 {sum(graph_wins.values())} 个，E255 最快 {sum(best_e255_wins.values())} 个。",
        "",
        "## E255 代表召回门槛", "",
        "| 数据集 | K | Recall 目标 | RoarGraph L / 实际 Recall | NSG | GATE | HNSW | RoarGraph | GT10 | GT10+B32 | GT10+Mixed64 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, thresholds in MAIN.items():
        for k,target in zip((1,100),thresholds):
            group = groups.get((name,k,target))
            if not group:
                continue
            g = group["RoarGraph"]
            config_cell = f"{g['param_L_or_ef']} / {100*float(g['recall']):.3f}%" if g["qps_mean"] else "—"
            blocks.append(f"| {name} | {k} | {target:.2%} | {config_cell} | " +
                          " | ".join(qps(group[method]["qps_mean"]) for method in METHODS) + " |")
    blocks += ["", "表中速度单位为 QPS，各方法取最快实测达标点。全部门槛、实际 Recall、L/ef 和成对速度比见[门槛表](analysis/roargraph_vs_e255_targets.csv)。", "",
               "| 数据集 | 共同达标门槛 | RoarGraph 更快 | Mixed64 更快 | Mixed64 / RoarGraph QPS 范围 |",
               "|---|---:|---:|---:|---:|"]
    for name in MAIN:
        ratios = [float(g["GT10+Mixed64"]["speedup_vs_RoarGraph"]) for key,g in groups.items() if key[0]==name
                  and g["GT10+Mixed64"]["speedup_vs_RoarGraph"]]
        if ratios:
            blocks.append(f"| {name} | {shared[name]} | {sum(r<1 for r in ratios)} | {mixed_wins[name]} | {min(ratios):.2f}–{max(ratios):.2f}× |")
    blocks += ["", "| 数据集 | K1 实测 Recall 范围 | K100 实测 Recall 范围 | RoarGraph 达标 / 门槛数 |",
               "|---|---:|---:|---:|"]
    for name in audit:
        ranges = []
        for k in (1,100):
            recalls = [p["recall"] for p in ours if p["dataset"] == name and p["K"] == k]
            ranges.append(f"{min(recalls):.2%}–{max(recalls):.2%}" if recalls else "—")
        group = [r for r in targets if r["dataset"] == name and r["method"] == "RoarGraph"]
        recovered = sum(r["status"] == "reached" for r in group)
        blocks.append(f"| {name} | {ranges[0]} | {ranges[1]} | {recovered}/{len(group)} |")
    blocks += ["", "## 构建与内存", "",
               "| 数据集 | RoarGraph 整图 s | 建图峰值 MB | 图文件 / 含向量 MB | 查询常驻 MB | B32 生成 s | Mixed64 更新 s | Mixed64 插件 MB |",
               "|---|---:|---:|---:|---:|---:|---:|---:|"]
    cost = {(r["dataset"],r["method"]):r for r in costs}
    for name in audit:
        r,b,m = (cost[name,method] for method in ("RoarGraph","GT10+B32","GT10+Mixed64"))
        update = m["offline_Mixed64_train_stage_s"]
        if not update:
            update = float(m["mixed64_recorded_teacher_body_s"])+float(m["offline_Mixed64_compile_s"])
            update = number(update)+"†"
        else:
            update = number(update)
        graph = f"{number(r['index_storage_MB'])} / {number(r['deployment_payload_base_plus_graph_MB'])}" if r["index_storage_MB"] else "—"
        elapsed = number(r["build_observed_wall_s"])+( "（中止）" if r["status"]=="aborted" else "")
        blocks.append(f"| {name} | {elapsed} | {number(r['offline_index_peak_build_rss_MB'])} | {graph} | "
                      f"{number(r['query_process_rss_max_sample_MB'])} | "
                      f"{number(float(b['offline_B32_teacher_s'])+float(b['offline_B32_compile_s']))} | "
                      f"{update} | {number(m['plugin_ram_MB'])} |")
    completed_names = [name for name,a in audit.items() if a["build_status"] == "built"]
    if completed_names:
        build_ratios = {}
        for name in completed_names:
            r,m = cost[name,"RoarGraph"],cost[name,"GT10+Mixed64"]
            update = (float(m["offline_Mixed64_train_stage_s"]) if m["offline_Mixed64_train_stage_s"] else
                      float(m["mixed64_recorded_teacher_body_s"])+float(m["offline_Mixed64_compile_s"]))
            build_ratios[name] = float(r["build_observed_wall_s"])/update
        cheaper = [name for name,ratio in build_ratios.items() if ratio<1]
        expensive = [name for name,ratio in build_ratios.items() if ratio>=1]
        summary = []
        if cheaper:
            summary.append("、".join(cheaper)+" 的 RoarGraph 整图更快")
        if expensive:
            summary.append("、".join(expensive)+" 的 Mixed64 冻结图更新更快")
        blocks += ["", "按上述已记录阶段耗时，"+"。".join(summary)+"。"]
    blocks += ["", "MB 为十进制。B32 为原教师生成加编表。† COCO、WebVid 的 Mixed64 为四档原始教师正文加编表，"
               "Flickr30k、Yandex 使用含编表的原阶段墙钟。插件 MB 为 E255 路由和补点表的额外内存。"
               "RoarGraph 查询 RSS 含原底库、图、加载后的查询及进程工作区。详见[成本表](analysis/roargraph_overhead.csv)。"]
    for dataset,(name,_) in DATASETS.items():
        if name in audit and audit[name]["build_status"] == "aborted":
            b = read(scope_for(dataset)/"build.json")
            estimate = number(b.get("estimated_wall_seconds"))
            blocks += ["", f"**{name}** 建图在 {b['wall_seconds']:.1f} 秒、峰值 {b['peak_rss_bytes']/MB:,.0f} MB 时中止。"
                       f"预计整图 {estimate} 秒，监控触发项为 `{b['abort_reason']}`。"]
    blocks += ["", "## 实验配置", "",
               "- 官方 RoarGraph `"+(ROOT/"logs/upstream_commit.txt").read_text().strip()[:12]+
               "`，CMake 3.31.10、GCC 11.4 Release `-Ofast -march=native`，本机支持 AVX-512F/DQ。"
               "建图使用官方 `ip` 即 raw-IP MIPS，float32，`M_sq=100, M_pjbp=35, L_pjpq=500, T=16`。",
               "- 每集使用封存 Mixed64 的合法训练查询和 GT100。COCO、Flickr30k 各 20,096 条，WebVid、Yandex 各 24,192 条。"
               "训练和 E255 的 3,072 条正式向量逐字节交集均为 0。COCO、Flickr30k 另核源组交集为 0。",
               "- CPU15/T1、raw-IP，独立 K=1/K=100。每批预热 256 条，完整墙钟两遍，ID 和原生分数逐字节一致。"
               "E255 六臂采用封存计时。RoarGraph 按固定门槛区间加密 L，各图和训练参数固定。",
               "- 正式包装器沿用原生搜索，修复末邻居越界预取和已对齐向量的重复复制及不匹配释放。"
               "建图使用原版官方目标。修改见[补丁](src/search_compat.patch)。",
               "", "[逐点 CSV](analysis/roargraph_points.csv) · [Recall@1](analysis/fig_roargraph_k1.pdf)"
               " · [Recall@100](analysis/fig_roargraph_k100.pdf) · [验收](analysis/audit.json)"
               " · [官方实现](https://github.com/matchyc/RoarGraph) · [VLDB 论文](https://www.vldb.org/pvldb/vol17/p2735-chen.pdf)"]
    assert len(blocks) <= 100
    (ROOT/"report.md").write_text("\n".join(blocks)+"\n")


def main():
    from_seal(E255, ["analysis/unified_points.csv","analysis/unified_targets.csv","analysis/index_overhead.csv"])
    ours,audit = [],{}
    finished = []
    for dataset,(label,_) in DATASETS.items():
        c = config(dataset)
        scope = scope_for(dataset)
        if not (scope/"build.json").exists():
            continue
        if read(scope/"build.json")["status"] == "built" and not (scope/"complete.json").exists():
            continue
        points, details = audit_dataset(dataset,c)
        audit[label] = details
        if points:
            ours.extend(points)
            finished.append(label)
    assert {"COCO","Flickr30k","WebVid 2.5M"} <= set(finished)
    target_rows = compare_targets(ours, audit)
    costs = overhead(audit)
    csv_output("roargraph_points.csv",ours)
    csv_output("roargraph_vs_e255_targets.csv",target_rows)
    csv_output("roargraph_overhead.csv",costs)
    make_figures(ours,target_rows,finished)
    write(ROOT/"analysis/audit.json",dict(datasets=audit, points=len(ours),batches=len(ours)*2,
        exact_distances_and_ids_two_reps=True, E255_seal_sha256=digest(E255/"seal.json"),
        fixed_targets=len(target_rows)//len(METHODS), timing_boundary="E255 complete packet lifecycle",
        input_policy="E245/E243/E251 train GT only; E255 frozen row selection"))
    report(ours,target_rows,costs,audit)


if __name__ == "__main__":
    main()
