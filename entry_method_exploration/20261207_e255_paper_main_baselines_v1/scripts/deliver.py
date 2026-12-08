"""Write the publication figures and concise E255 report."""
from collections import Counter, defaultdict
from math import ceil

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator, NullFormatter

from closeout import closeout
from overhead import cost_rows
from score import BASELINES, METHODS, score
from setup import DATASETS, E254, ROOT, read

DISPLAYS = {
    "NSG": ("#526070", "o", (0, (3, 2))),
    "GATE": ("#9052a0", "P", (0, (5, 2))),
    "HNSW": ("#007c76", "D", (0, (2, 1))),
    "GT10": ("#1972b6", "^", "-"),
    "GT10+B32": ("#b67415", "v", (0, (5, 2, 1, 2))),
    "GT10+Mixed64": ("#b83042", "s", "-"),
}
PRIMARY = {
    "COCO": (99, 97), "Flickr30k": (99.5, 97.5), "WebVid 2.5M": (84, 75.5),
    "Yandex first10M": (92, 90), "Deep10M": (98, 98),
    "BIGANN-SIFT10M": (99, 99), "GIST1M": (96, 85),
}

def draw(points):
    matplotlib.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8.5, "pdf.fonttype": 42,
        "axes.spines.top": False, "axes.spines.right": False, "axes.labelcolor": "#18222c",
        "axes.edgecolor": "#59636d", "axes.linewidth": 0.65, "xtick.color": "#25303a", "ytick.color": "#25303a",
        "savefig.facecolor": "white",
    })
    datasets = [name for name, history in DATASETS.values() if history == E254]
    for k in (1, 100):
        fig, panels = plt.subplots(2, 2, figsize=(7.8, 5.25))
        fig.subplots_adjust(left=.087, right=.982, bottom=.112, top=.862, wspace=.27, hspace=.41)
        handles = []
        for i, (ax, name) in enumerate(zip(panels.flat, datasets)):
            panel = [p for p in points if (p["dataset"], p["K"]) == (name, k)]
            inset = ax.inset_axes([.066, .10, .34, .32], facecolor="white") if k == 1 else None
            for method in METHODS:
                series = sorted((p for p in panel if p["method"] == method), key=lambda p: p["param_L_or_ef"])
                color, marker, style = DISPLAYS[method]
                x = [p["recall"]*100 for p in series]
                y = [p["qps_mean"] for p in series]
                line, = ax.plot(x, y, color=color, label=method, linestyle=style, marker=marker,
                                markersize=3.0, markevery=max(1, ceil(len(series)/10)), markeredgewidth=.45,
                                markerfacecolor="white", linewidth=1.4 if method == "GT10+Mixed64" else 1.13)
                if inset is not None:
                    inset.plot(x, y, color=color, linestyle=style, linewidth=.75)
                if i == 0:
                    handles.append(line)
            ax.set_title(name, loc="left", fontsize=10, fontweight="semibold", pad=5)
            ax.set_yscale("log")
            ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 2, 5), numticks=8))
            ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x/1000:g}k" if x >= 1000 else f"{x:g}"))
            ax.yaxis.set_minor_formatter(NullFormatter())
            ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
            ax.grid(axis="y", color="#d8dfe5", linewidth=.55, alpha=.85)
            ax.set_axisbelow(True)
            ax.set_xlabel(f"Recall@{k} (%)", labelpad=3)
            if i % 2 == 0:
                ax.set_ylabel("Queries per second", labelpad=4)
            ax.margins(x=.032, y=.085)
            if inset is not None:
                bottom = min(p["recall"]*100 for p in panel if p["method"] != "HNSW")
                top = max(p["recall"]*100 for p in panel)
                margin = (top - bottom)*.045
                ax.set_xlim(bottom-margin, min(100.5, top+margin))
                focus = [p["qps_mean"] for p in panel if p["recall"]*100 >= bottom-margin]
                ax.set_ylim(min(focus)*.85, max(focus)*1.18)
                inset.set_title("Full recall range", loc="left", fontsize=5.8, pad=2)
                inset.set_yscale("log")
                inset.set_yticks([], minor=False)
                inset.set_yticks([], minor=True)
                inset.xaxis.set_major_locator(MaxNLocator(nbins=3))
                inset.tick_params(axis="x", labelsize=5.5, length=2, pad=1)
                for spine in inset.spines.values():
                    spine.set_linewidth(.45)
        fig.legend(handles=handles, loc="upper center", ncol=3, frameon=False, fontsize=8.4,
                   bbox_to_anchor=(.52, .983), handletextpad=.48, columnspacing=2.5)
        out = ROOT / "analysis" / f"fig_main_multimodal_k{k}"
        fig.savefig(out.with_suffix(".pdf"))
        fig.savefig(out.with_suffix(".png"), dpi=320)
        plt.close(fig)

def report(points, targets, audit, costs):
    timing = read(ROOT / "timing_complete.json")
    groups = defaultdict(list)
    for row in targets:
        groups[row["dataset"], row["K"], row["target_recall"]].append(row)
    head = [
        "# E255_paper_main_baselines_v1",
        "",
        f"七集六方法共 {len(points):,} 点。E255 新测 {timing['points']:,} 点、{timing['batches']:,} 批，"
        f"完整计时合计 {sum(a['formal_wall_seconds'] for a in audit.values())/60:.2f} 分钟。"
        "多模态的五种 NSG 族方法同期重跑，465 个 GT10、B32、Mixed64 返回包与 E254 一致。"
        "经典 L2 沿用 E253 的 288 点。全部使用冻结查询行、真 K1/K100、CPU15 单线程及两遍完整墙钟 QPS 的算术均值。",
        "",
        "## 固定召回门槛",
        "",
        "每格为最快实测达标的参数 / 实际 Recall（%）/ QPS。HNSW 参数为 efSearch，其余为 L。"
        "表中列出代表门槛，全量达标点和倍率见 [unified_targets.csv](analysis/unified_targets.csv)。",
        "",
        "| 数据集 | K | 门槛 | NSG | GATE | HNSW | GT10 | GT10+B32 | GT10+Mixed64 |",
        "| --- | ---: | ---: | --- | --- | --- | --- | --- | --- |",
    ]
    for name, _ in DATASETS.values():
        for k, target_pct in zip((1, 100), PRIMARY[name]):
            rows = groups.get((name, k, target_pct/100), ())
            if not rows:
                continue
            cells = [f"{r['param_L_or_ef']} / {r['recall']*100:.3f} / {r['qps_mean']:,.1f}"
                     if r["qps_mean"] is not None else "—" for r in rows]
            head.append(f"| {name} | {k} | {target_pct:g}% | " + " | ".join(cells) + " |")
    head += ["", "## 达标速度", ""]
    for metric in ("raw-IP", "squared-L2"):
        winners = Counter()
        for rows in groups.values():
            reached = [r for r in rows if r["metric"] == metric and r["qps_mean"] is not None]
            if reached:
                winners[max(reached, key=lambda r: r["qps_mean"])["method"]] += 1
        wins = "、".join(f"{m} {winners[m]}" for m in METHODS if winners[m])
        head.append(f"- {metric} 的 {sum(winners.values())} 个可达固定门槛中，各方法最快次数为 {wins}。")
    for name, k in (("COCO", 100), ("Flickr30k", 100), ("WebVid 2.5M", 1),
                    ("WebVid 2.5M", 100), ("Yandex first10M", 100)):
        target_pct = PRIMARY[name][k == 100]
        matched = groups.get((name, k, target_pct/100), [])
        r = next((row for row in matched if row["method"] == "GT10+Mixed64" and row["qps_mean"] is not None), None)
        if r:
            ratios = "、".join(f"{m} {r[f'speedup_vs_{m}']:.2f}×" for m in BASELINES if r[f"speedup_vs_{m}"] is not None)
            head.append(f"- {name} K{k} 在 {target_pct:g}% 门槛，Mixed64 的达标 QPS 相对 {ratios}。")
    head += [
        "", "## 离线构建与常驻内存", "",
        "HNSW 使用 16 个 OpenMP 线程。主索引 RAM 含原始向量和图，插件 RAM 按已加载的数据结构估算。"
        "历史构建收据和各阶段计时见 [index_overhead.csv](analysis/index_overhead.csv)。",
        "",
        "| 数据集 | Faiss add（秒） | Faiss 完整构建（秒） | Faiss RAM（MB） | NSG RAM（MB） | GT10 画像及小图（MB） | B32 / Mixed64 载荷（字节） |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    cost = {(r["dataset"], r["method"]): r for r in costs}
    for name, _ in DATASETS.values():
        h, n, g, m = (cost[name, method] for method in ("HNSW", "NSG", "GT10", "GT10+Mixed64"))
        head.append(f"| {name} | {h['offline_index_build_s']:.2f} | {h['offline_index_end_to_end_s']:.2f} | "
                    f"{h['index_ram_MB']:,.2f} | {n['index_ram_MB']:,.2f} | {g['plugin_ram_MB']:.2f} | "
                    f"{m['B32_table_bytes']:,} / {m['Mixed64_table_bytes']:,} |")
    head += ["", "## 异常与口径", "",
             "- L2 门槛倍率使用 E253 的 GT10 三臂和 E255 的新基线，均为冻结同窗和相同 CPU15 单线程计时口径。"]
    if (ROOT / "logs/host_restart.json").exists():
        head.append("- 主机重启中断了首次 Yandex HNSW 构建。表中采用重建成功的计时收据，正式计时均在重启之后。")
    coverage = []
    for ds, info in audit.items():
        for k, spans in info["hnsw_recall_ranges"].items():
            low, high = spans["frozen_nsg_family"]
            hlow, hhigh = spans["HNSW"]
            if hlow > low or hhigh < high:
                coverage.append(f"{DATASETS[ds][0]} K{k} {hlow*100:.2f}–{hhigh*100:.2f}%（原曲线 {low*100:.2f}–{high*100:.2f}%）")
    if coverage:
        head.append("- HNSW 冻结网格存在召回区间覆盖缺口的场景为 " + "，".join(coverage) + "。")
    if any(a["padding"] for a in audit.values()):
        head.append("- Faiss 的 −1 填充按漏检计，点位及数量见 [audit.json](analysis/audit.json)。")
    slow = [r["dataset"] for r in costs if r["method"] == "HNSW" and r["offline_index_end_to_end_s"] > 3600]
    if slow:
        head.append("- HNSW 构建逾 60 分钟的集合为 " + "、".join(slow) + "。GIST1M 与四个多模态已优先完成。")
    head.append("- 比较在各方法已测参数内选点。未达标的倍率留空。历史缺少独立离线收据的字段留空。")
    head += ["", "K1 主图放大 NSG 族所覆盖的召回区间，小图保留完整 efSearch 曲线。", "", "[逐点数据](analysis/unified_points.csv) · [K1 PDF](analysis/fig_main_multimodal_k1.pdf) · "
             "[K100 PDF](analysis/fig_main_multimodal_k100.pdf) · [计时口径](protocol.md)"]
    assert len(head) <= 120
    (ROOT / "report.md").write_text("\n".join(head) + "\n")

if __name__ == "__main__":
    points, targets, audit = score()
    costs = cost_rows()
    draw(points)
    report(points, targets, audit, costs)
    closeout()
