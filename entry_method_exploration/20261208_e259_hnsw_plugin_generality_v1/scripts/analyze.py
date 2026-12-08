"""Verify persisted packets, score fixed targets, and generate the paper figure."""

from collections import defaultdict
import csv
import math
from pathlib import Path
import sys

import numpy as np

from run import (
    ROOT, E213, E255, E257, DATASETS, GRIDS, LEVELS, METHODS, read, freeze, verify, prior,
)

sys.path.insert(0, str(E255/"scripts"))
from score import gt_rows, packet, batches, PACKETS

ANALYSIS = ROOT/"analysis"
POINT_FIELDS = ("dataset", "metric", "method", "K", "efSearch", "recall", "qps_mean", "qps_r1", "qps_r2")
TARGET_FIELDS = ("dataset", "metric", "K", "target_recall", "target_hits", "method", "status",
                 "efSearch", "recall", "qps_mean", "qps_r1", "qps_r2", "speedup_vs_HNSW",
                 "slow_rep_vs_HNSW_fast_rep", "speedup_vs_HNSW_GT10",
                 "slow_rep_vs_HNSW_GT10_fast_rep")


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows, fields):
    temp = path.with_suffix(".tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def config(ds):
    return read(ROOT/"configs"/f"{ds}.formal.json")


def check_overlap(folder, historic, n, k, sha, hits, e255_recall):
    for field in PACKETS:
        assert (folder/"raw"/field).read_bytes() == (historic/"raw"/field).read_bytes(), (folder, field)
    old_rounds = batches(historic, "HNSW", k, int(folder.parent.name.split("_P")[1]), n, sha)
    assert len(old_rounds) == 2 and hits == round(e255_recall*n*k)


def audit_teacher(ds, train_n):
    folder = ROOT/"data"/f"{ds}.teacher"
    cert = read(folder/"complete.json")
    generated = read(ROOT/"models"/ds/"events"/"complete.json")
    for result, ef in zip(cert["results"], LEVELS, strict=True):
        ids, _, sha = packet(folder/f"K100_L{ef}", train_n, 100)
        assert result["sha256"] == sha and (ids >= 0).all()
        assert int(generated["by_L"][str(ef)]) > 0
    assert generated["events"] == sum(generated["by_L"].values())
    return generated


def score(ds, label, train_n, gt_spec, e255_points):
    c = config(ds)
    old = read(E255/"configs"/f"{ds}.json")
    root = Path(c["output_dir"])
    cert = read(root/"complete.json")
    oracle = read(root/"scalar_merge.json")
    n, nbase = c["eval_n"], c["base_n"]
    assert oracle["status"] == "PASS_E259_SCALAR_MERGE" and oracle["verified_queries"] == 4*n
    physical = np.fromfile(c["rows"], "<i4")
    assert physical.shape == (n,) and (np.diff(physical) > 0).all()
    full_gt = gt_rows(gt_spec, physical, nbase)
    offsets = np.arange(n, dtype=np.int64)[:, None]*nbase
    rows, overlaps = [], []
    timed_wall = 0.0
    padding = []
    for k in (1, 100):
        gt = full_gt[:, :k]
        gt_keys = np.sort((gt+offsets).ravel())
        for index_in_grid, ef in enumerate(GRIDS[ds][str(k)]):
            group = root/f"K{k}_P{ef}"
            assert read(group/"complete.json") == {"points": 4, "batches": 8}
            order_start = (index_in_grid+(len(GRIDS[ds]["1"]) if k == 100 else 0)) % len(METHODS)
            main_route = None
            for arm, method in enumerate(METHODS):
                path = group/method
                ids, distances, sha = packet(path, n, k)
                log = batches(path, method, k, ef, n, sha)
                rotation = (arm-order_start) % len(METHODS)
                assert [r["order"] for r in log] == [1+rotation, 8-rotation]
                valid = ids >= 0
                ordered = np.sort(ids, axis=1)
                assert (ids >= -1).all() and (ids < nbase).all() and np.isfinite(distances[valid]).all()
                assert not ((np.diff(ordered, axis=1) == 0) & (ordered[:, 1:] >= 0)).any()
                if not valid.all():
                    padding.append(dict(K=k, efSearch=ef, method=method, missing=int((~valid).sum())))
                keys = (ids+offsets)[valid]
                positions = np.minimum(np.searchsorted(gt_keys, keys), len(gt_keys)-1)
                hits = int(np.count_nonzero(gt_keys[positions] == keys))
                if k == 1:
                    assert hits == int(np.count_nonzero(ids == gt))
                else:
                    independent = sum(len(set(response).intersection(truth)) for response, truth in zip(ids, gt))
                    assert hits == independent, path
                if arm == 0 and ef in old["ef_grids"][str(k)]:
                    historic = Path(old["output_dir"])/group.name/"HNSW"
                    old_recall = float(e255_points[label, k, ef]["recall"])
                    check_overlap(path, historic, n, k, sha, hits, old_recall)
                    overlaps.append([k, ef])
                if arm == 1:
                    main_route = [(path/"raw"/name).read_bytes() for name in PACKETS[2:]]
                    if ef in old["grids"][str(k)]:
                        history = Path(old["output_dir"])/group.name/"GT10"/"raw"
                        assert main_route == [(history/name).read_bytes() for name in PACKETS[2:]]
                if arm >= 2:
                    assert main_route == [(path/"raw"/name).read_bytes() for name in PACKETS[2:]]
                qps1, qps2 = (r["qps"] for r in log)
                timed_wall += sum(r["seconds"] for r in log)
                rows.append(dict(dataset=label, metric="raw-IP", method=method, K=k, efSearch=ef,
                                 recall=hits/(n*k), qps_mean=(qps1+qps2)/2, qps_r1=qps1, qps_r2=qps2,
                                 hits=hits))
    expected_overlaps = sum(len(set(GRIDS[ds][str(k)]) & set(old["ef_grids"][str(k)])) for k in (1,100))
    assert len(rows) == cert["points"] and len(overlaps) == expected_overlaps
    return rows, dict(points=len(rows), batches=2*len(rows), timing_wall_seconds=timed_wall,
                      native_E255_byte_parity=len(overlaps), overlapping_K_ef=overlaps, padding=padding,
                      scalar_merge_queries=oracle["verified_queries"], train_events=audit_teacher(ds, train_n))


def match_targets(points, fixed):
    groups = defaultdict(list)
    for p in points:
        groups[p["dataset"], p["K"], p["method"]].append(p)
    rows = []
    for f in fixed:
        dataset, k, target, minimum = f["dataset"], int(f["K"]), float(f["target_recall"]), int(f["target_hits"])
        qualifying = {}
        for method in METHODS:
            feasible = [p for p in groups[dataset, k, method] if p["hits"] >= minimum]
            if feasible:
                qualifying[method] = max(feasible, key=lambda p: (p["qps_mean"], -p["efSearch"]))
        assert METHODS[0] in qualifying, f
        for method in METHODS:
            actual = qualifying.get(method, {})
            row = dict(actual) | dict(dataset=dataset, metric="raw-IP", method=method, K=k,
                   status="reached" if actual else "unreached", target_recall=target, target_hits=minimum)
            if actual:
                for comparator, key in ((METHODS[0], "HNSW"), (METHODS[1], "HNSW_GT10")):
                    if comparator in qualifying:
                        control = qualifying[comparator]
                        row[f"speedup_vs_{key}"] = actual["qps_mean"]/control["qps_mean"]
                        row[f"slow_rep_vs_{key}_fast_rep"] = (
                            min(actual["qps_r1"], actual["qps_r2"])/max(control["qps_r1"], control["qps_r2"]))
            rows.append(row)
    return rows


def costs():
    rows = []
    e255_cost = prior.historical(E255, "analysis/index_overhead.csv")
    inherited = {(r["dataset"], r["method"]): r for r in read_csv(e255_cost)}
    for ds, (label, _, train_n) in DATASETS.items():
        receipt = read(Path(config(ds)["output_dir"])/"complete.json")
        teacher = read(ROOT/"data"/f"{ds}.teacher"/"complete.json")
        model = ROOT/"models"/ds
        events = read(model/"event_generation.json")
        sizes = receipt["memory"]
        index_bytes = sizes["base_bytes"]+sizes["graph_bytes"]
        router = sizes["router_profile_bytes"]+sizes["router_micro_hnsw_bytes"]
        assert math.isclose(index_bytes/1e6, float(inherited[label, "HNSW"]["index_ram_MB"]))
        assert math.isclose(router/1e6, float(inherited[label, "GT10"]["plugin_ram_MB"]))
        for arm, method in enumerate(METHODS):
            baseline = arm == 0
            cap = "" if arm < 2 else (32, 64)[arm-2]
            compiled = read(model/f"Greedy{cap}"/"complete.json") if cap else {}
            table = sizes["tables"][arm-2] if cap else {}
            posting = table.get("posting_bytes", 0)
            lookup = table.get("lookup_bytes", 0)
            if cap:
                assert posting == compiled["table_payload_bytes"] == compiled["table_serialized_bytes"]
            resident = (0 if baseline else router) + posting + lookup
            search_times = {r["efSearch"]: r["search_seconds"] for r in teacher["results"]} if cap else {}
            rows.append(dict(dataset=label, method=method, capacity=cap,
                hnsw_index_ram_MB=index_bytes/1e6, hnsw_graph_ram_MB=sizes["graph_bytes"]/1e6,
                router_ram_MB=0 if baseline else router/1e6, table_bytes=posting, table_lookup_bytes=lookup,
                plugin_ram_MB=resident/1e6, plugin_pct_of_hnsw_ram=100*resident/index_bytes,
                teacher_train_queries=train_n if cap else "",
                teacher_ef176_s=search_times.get(176, ""), teacher_ef192_s=search_times.get(192, ""),
                teacher_ef208_s=search_times.get(208, ""), teacher_search_s=sum(search_times.values()) if cap else "",
                teacher_load_to_packets_s=teacher["elapsed_seconds"] if cap else "",
                miss_extraction_s=events["seconds"] if cap else "", compiler_s=compiled.get("seconds", ""),
                teacher_miss_events=compiled.get("fit_events", ""), covered_miss_events=compiled.get("fit_covered", ""),
                offline_teacher_and_compile_s=(teacher["elapsed_seconds"]+events["seconds"]+compiled["seconds"])
                    if cap else 0))
    return rows


def figure(points):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.labelsize": 9,
                         "axes.titlesize": 10, "axes.titleweight": "semibold", "axes.linewidth": 0.7})
    colors = ("#3f4850", "#0072b2", "#d55e00", "#008464")
    markers = ("o", "s", "^", "D")
    patterns = ("--", "-.", "-", "-")
    fig, axes = plt.subplots(2, 2, figsize=(8.3, 5.85))
    handles = []
    for i, label in enumerate(("WebVid 2.5M", "COCO")):
        for j, k in enumerate((1, 100)):
            ax = axes[i, j]
            for method, color, marker, line in zip(METHODS, colors, markers, patterns):
                data = sorted((p for p in points if (p["dataset"], p["K"], p["method"]) == (label, k, method)),
                              key=lambda p: p["efSearch"])
                handle, = ax.plot([100*p["recall"] for p in data], [p["qps_mean"]/1000 for p in data],
                                  color=color, label=method, marker=marker, linestyle=line, linewidth=1.55,
                                  markersize=4.1, markerfacecolor="white", markeredgewidth=0.95)
                if i == j == 0:
                    handles.append(handle)
            ax.set_title(f"{label}  ·  Recall@{k}", loc="left", pad=7)
            ax.set_xlabel(f"Recall@{k} (%)")
            ax.set_ylabel("Throughput (kQPS)")
            ax.set_yscale("log")
            ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 4.0, 6.0)))
            ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:g}"))
            ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
            ax.tick_params(which="minor", left=False, labelleft=False)
            ax.tick_params(which="major", length=3)
            ax.grid(which="major", color="#d6dce0", linewidth=0.6, alpha=0.8)
            ax.set_axisbelow(True)
            ax.set_xlim(right=min(100.25, ax.get_xlim()[1]))
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.985), ncol=4,
               frameon=False, columnspacing=1.55, handlelength=2.5)
    fig.subplots_adjust(top=0.87, bottom=0.13, left=0.085, right=0.98, hspace=0.50, wspace=0.29)
    fig.text(0.5, 0.023, "Frozen HNSW M = 32   ·   raw inner product   ·   single-thread end-to-end throughput",
             ha="center", color="#47525a", fontsize=8)
    fig.savefig(ANALYSIS/"fig_hnsw_plugin.pdf", metadata={"Title": "GT10 and residual completion on frozen HNSW"})
    fig.savefig(ANALYSIS/"fig_hnsw_plugin.png", dpi=320)
    plt.close(fig)


def ratio_cells(row):
    if row["status"] == "unreached":
        return "未达标"
    return f"{row['efSearch']} / {row['recall']:.2%} / {row['qps_mean']:,.0f} / {row['speedup_vs_HNSW']:.2f}×"


def summarize(points, matched):
    summary = {}
    for dataset in ("WebVid 2.5M", "COCO"):
        for k in (1, 100):
            for method in METHODS[1:]:
                key = f"{dataset}|{k}|{method}"
                rows = [r for r in matched if (r["dataset"], r["K"], r["method"]) == (dataset, k, method)]
                reached = [r for r in rows if r["status"] == "reached"]
                native = {p["efSearch"]: p for p in points
                          if (p["dataset"], p["K"], p["method"]) == (dataset, k, METHODS[0])}
                routed = {p["efSearch"]: p for p in points
                          if (p["dataset"], p["K"], p["method"]) == (dataset, k, METHODS[1])}
                plugin = [p for p in points if (p["dataset"], p["K"], p["method"]) == (dataset, k, method)]
                peer = native if method == METHODS[1] else routed
                summary[key] = dict(targets=len(rows), reached=len(reached),
                    mean_faster_than_native=sum(r["speedup_vs_HNSW"] > 1 for r in reached),
                    robust_faster_than_native=sum(r["slow_rep_vs_HNSW_fast_rep"] > 1 for r in reached),
                    common_with_GT10=sum("speedup_vs_HNSW_GT10" in r for r in reached),
                    mean_faster_than_GT10=sum(r.get("speedup_vs_HNSW_GT10",0)>1 for r in reached),
                    robust_faster_than_GT10=sum(r.get("slow_rep_vs_HNSW_GT10_fast_rep",0)>1 for r in reached),
                    same_ef_recall_wins=sum(p["hits"] > peer[p["efSearch"]]["hits"] for p in plugin),
                    same_ef_recall_ties=sum(p["hits"] == peer[p["efSearch"]]["hits"] for p in plugin),
                    same_ef_recall_losses=sum(p["hits"] < peer[p["efSearch"]]["hits"] for p in plugin))
    return summary


def report(matched, overhead, audits, stats, timing):
    reps = (("WebVid 2.5M", 1, .84), ("WebVid 2.5M", 100, .755),
            ("COCO", 1, .98), ("COCO", 100, .97))
    by_key = {(r["dataset"], r["K"], r["target_hits"], r["method"]): r for r in matched}
    parity = sum(a["native_E255_byte_parity"] for a in audits.values())
    scalar = sum(a["scalar_merge_queries"] for a in audits.values())
    both = {}
    for dataset in ("WebVid 2.5M", "COCO"):
        residual = [r for r in matched if r["dataset"] == dataset and r["method"] in METHODS[2:]]
        both[dataset] = len({(r["K"], r["target_hits"]) for r in residual
                             if r.get("slow_rep_vs_HNSW_fast_rep", 0) > 1})
    residual_rows = [r for r in matched if r["method"] in METHODS[2:]]
    additional = len({(r["dataset"], r["K"], r["target_hits"]) for r in residual_rows
                      if r.get("slow_rep_vs_HNSW_GT10_fast_rep", 0) > 1})
    best = max((r for r in residual_rows if "speedup_vs_HNSW" in r), key=lambda r: r["speedup_vs_HNSW"])
    baseline = by_key[best["dataset"], best["K"], best["target_hits"], METHODS[0]]
    count_block = len(matched)//len(METHODS)
    residual_wins = sum(both.values())
    def each_passes(counter):
        return all(sum(s[counter] for key, s in stats.items() if key.endswith("|"+m)) == count_block
                   for m in METHODS[2:])

    if each_passes("robust_faster_than_native") and each_passes("robust_faster_than_GT10"):
        claim = f"Greedy32 和 Greedy64 各自在全部 **{count_block}/{count_block}** 个固定门槛上，慢遍都快于原生 HNSW 及纯 HNSW+GT10 各自的快遍。WebVid 有 {both['WebVid 2.5M']} 个门槛，COCO 有 {both['COCO']} 个。"
    elif residual_wins:
        claim = f"带补点的完整插件在 {residual_wins}/{count_block} 个固定门槛中，至少一个容量的慢遍仍快于原生 HNSW 的快遍。WebVid {both['WebVid 2.5M']} 个，COCO {both['COCO']} 个。"
    else:
        claim = "两阶段插件已在冻结 HNSW 上完成运行及返回核验，固定门槛的两遍结果尚未建立稳定吞吐收益。"
    lines = [
        "# E259 · Frozen HNSW plugin generality",
        "",
        claim,
        "",
        f"最高加速比为 **{best['speedup_vs_HNSW']:.3f}×**，出现在 {best['dataset']} Recall@{best['K']} ≥ {best['target_recall']:.2%}。{best['method']} 将 efSearch 从 {baseline['efSearch']} 降到 {best['efSearch']}，平均 QPS 从 {baseline['qps_mean']:,.0f} 提高到 {best['qps_mean']:,.0f}，实际 Recall 为 {best['recall']:.2%}。",
        "",
        "## E255 代表门槛",
        "",
        "各格依次为 efSearch / 实际 Recall / 平均 QPS / 相对同期 HNSW。按实际整数命中选最快实测达标点。",
        "",
        "| 数据集 | K | 门槛 | HNSW | HNSW+GT10 | +Greedy32 | +Greedy64 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for dataset, k, target in reps:
        hits = next(r["target_hits"] for r in matched if r["dataset"] == dataset and r["K"] == k
                    and math.isclose(r["target_recall"], target))
        cells = [ratio_cells(by_key[dataset, k, hits, method]) for method in METHODS]
        lines.append(f"| {dataset} | {k} | {target:.2%} | "+" | ".join(cells)+" |")
    lines.extend([
        "",
        "## 全部固定门槛",
        "",
        "各格为相对 HNSW 的均值更快数 / 慢遍快于其快遍数 / 达标数。三种插件各自在自己的最快达标点比较。",
        "",
        "| 数据集 | K | 门槛数 | HNSW+GT10 | +Greedy32 | +Greedy64 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for dataset, k, _ in reps:
        values = [stats[f"{dataset}|{k}|{method}"] for method in METHODS[1:]]
        cells = [f"{s['mean_faster_than_native']}/{s['robust_faster_than_native']}/{s['reached']}" for s in values]
        lines.append(f"| {dataset} | {k} | {values[0]['targets']} | "+" | ".join(cells)+" |")
    lines.extend([
        "",
        "## 离线与内存开销",
        "",
        "教师搜索为三档真实 K100 搜索之和。漏点抽取另计。表大小含 ID 和行计数，插件 RAM 另含行查找，分母为冻结 HNSW 向量与图的常驻载荷。",
        "",
        "| 数据集 | 训练行数 | 教师搜索 / 漏点抽取（秒） | 编译 B32 / B64（秒） | B32 / B64 表（字节） | B32 / B64 插件 RAM（MB，占比） |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for dataset in ("WebVid 2.5M", "COCO"):
        b32, b64 = [r for r in overhead if r["dataset"] == dataset and r["capacity"]]
        lines.append(f"| {dataset} | {b32['teacher_train_queries']:,} | {b32['teacher_search_s']:.2f} / {b32['miss_extraction_s']:.2f} | "
                     f"{b32['compiler_s']:.2f} / {b64['compiler_s']:.2f} | "
                     f"{b32['table_bytes']:,} / {b64['table_bytes']:,} | "
                     f"{b32['plugin_ram_MB']:.3f} ({b32['plugin_pct_of_hnsw_ram']:.2f}%) / "
                     f"{b64['plugin_ram_MB']:.3f} ({b64['plugin_pct_of_hnsw_ram']:.2f}%) |")
    lines.extend([
        "",
        "两集均复用 6.127 MB 冻结 GT10 路由器。编表使用 E257 原二进制、合法训练行与 GT100，按 ef176/192/208 的 HNSW 实际漏点从空表独立编译。COCO 按 E257 保留与 3,072 条评测窗源组及向量互斥的扩训行。",
        "",
        f"HNSW 冻结文件执行前后 SHA-256 一致。原生与 E255 在 {parity} 个交叠点四字段逐字节一致。全程 2 集 × 3,072 条公开物理行，真 K1/K100，CPU15 单线程，{timing['points']} 点、{timing['batches']} 个完整批次且两遍返回逐字一致。ef200 独立标量全排序核验 {scalar:,} 个合并结果。计时完成后统一按冻结公开 GT 评分。",
        "",
        "[逐点 CSV](analysis/hnsw_plugin_points.csv) · [全部门槛 CSV](analysis/hnsw_plugin_targets.csv) · [开销 CSV](analysis/hnsw_plugin_overhead.csv) · [论文图 PDF](analysis/fig_hnsw_plugin.pdf) · [PNG](analysis/fig_hnsw_plugin.png)",
        "",
    ])
    assert len(lines) <= 90
    (ROOT/"report.md").write_text("\n".join(lines), encoding="utf-8")
    return dict(residual_win_targets=residual_wins, targets=count_block, by_dataset=both,
                residual_win_vs_GT10_targets=additional, best=best, native_E255_byte_parity=parity,
                scalar_merge_queries=scalar)


def main():
    cert = read(ROOT/"timing_complete.json")
    after = read(ROOT/"inputs_verified_after.json")
    assert cert["status"] == "PASS_E259_TIMING" and not cert["public_GT_read"]
    assert after["index_whole_file_sha256_before_after_equal"]
    gt_spec = read(E213/"gt_eval.json")
    verify(E213/"gt_eval.json", read(E257/"inputs.json")[str(E213/"gt_eval.json")])
    read_points = read_csv(prior.historical(E255, "analysis/unified_points.csv"))
    e255_points = {(p["dataset"], int(p["K"]), int(p["param_L_or_ef"])): p
                   for p in read_points if p["method"] == "HNSW"}
    all_targets = read_csv(prior.historical(E255, "analysis/unified_targets.csv"))
    allowed = {row[0] for row in DATASETS.values()}
    fixed = [r for r in all_targets if r["method"] == "HNSW" and r["dataset"] in allowed]
    assert len(fixed) == 38
    points, audits = [], {}
    for ds, (label, _, train_n) in DATASETS.items():
        fresh, audit = score(ds, label, train_n, gt_spec[ds], e255_points)
        points.extend(fresh)
        audits[ds] = audit
    assert len(points) == cert["points"]
    matched = match_targets(points, fixed)
    overhead = costs()
    write_csv(ANALYSIS/"hnsw_plugin_points.csv", points, POINT_FIELDS)
    write_csv(ANALYSIS/"hnsw_plugin_targets.csv", matched, TARGET_FIELDS)
    write_csv(ANALYSIS/"hnsw_plugin_overhead.csv", overhead, list(overhead[0]))
    figure(points)
    stats = summarize(points, matched)
    outcome = report(matched, overhead, audits, stats, cert)
    freeze(ANALYSIS/"audit.json", dict(status="PASS_E259_SCORING", public_GT_after_timing=True,
        gt={ds: gt_spec[ds] for ds in DATASETS}, datasets=audits, target_summary=stats, outcome=outcome))
    print(f"Scored {len(points)} measured points and {len(matched)} fixed-target rows.", flush=True)


if __name__ == "__main__":
    main()
