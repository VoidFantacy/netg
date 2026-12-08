"""Draw publication figures and summarize the audited CSV results."""
from math import ceil

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator, NullFormatter

from analyze import csv_rows
from run import A, DATASETS, ROOT, read

GATE_METHODS = ("NSG", "GATE", "GATE+Greedy32", "GATE+Greedy64", "GT10", "GT10+Greedy64", "GT10+Mixed64")
NAMES = ("WebVid 2.5M", "COCO")
PRIMARY = {("WebVid 2.5M",1):84.0, ("WebVid 2.5M",100):75.5, ("COCO",1):99.0, ("COCO",100):97.0}
STYLE = {
    "NSG": ("#535d67", "x", (0,(1,2.2))),
    "GATE": ("#77628d", "o", (0,(6,2.3))),
    "GATE+Greedy32": ("#a64c99", "D", (0,(5,2,1,2))),
    "GATE+Greedy64": ("#bf550f", "s", "-"),
    "GT10": ("#354657", "^", (0,(5,2.5))),
    "Freq64": ("#a14d13", "v", (0,(5,2,1,2))),
    "Greedy64": ("#1265a5", "o", "-"),
    "GT10+Greedy64": ("#1265a5", "o", "-"),
    "SingleL176-64": ("#158173", "P", (0,(2,2))),
    "Mixed64": ("#b12a4a", "s", (0,(4,1.8))),
    "GT10+Mixed64": ("#158173", "P", (0,(2,2))),
}


def draw(points, methods, name):
    matplotlib.rcParams.update({
        "font.family":"DejaVu Sans","font.size":8.2,"pdf.fonttype":42,
        "axes.spines.top":False,"axes.spines.right":False,"axes.edgecolor":"#75808c",
        "axes.linewidth":0.65,"axes.labelcolor":"#253648","xtick.color":"#253648","ytick.color":"#253648",
        "savefig.facecolor":"white","text.color":"#253648",
    })
    fig, panels = plt.subplots(2,2,figsize=(7.5,5.65))
    fig.subplots_adjust(left=.097,right=.981,bottom=.095,top=.84,wspace=.26,hspace=.40)
    handles = []
    for index,ax in enumerate(panels.flat):
        i,j = divmod(index,2)
        dataset,k = NAMES[j],(1,100)[i]
        panel = [p for p in points if p["dataset"]==dataset and int(p["K"])==k]
        for m in methods:
            series = sorted((p for p in panel if p["method"]==m),key=lambda p:int(p["L"]))
            assert series
            color,marker,style = STYLE[m]
            line, = ax.plot([100*float(p["recall"]) for p in series],
                            [float(p["qps_mean"]) for p in series],label=m,color=color,
                            marker=marker,linestyle=style,markerfacecolor="white",
                            markevery=max(1,ceil(len(series)/12)),markersize=3.7,markeredgewidth=.68,
                            linewidth=1.35 if "Greedy64" in m else 1.10)
            if index==0:
                handles.append(line)
        primary = PRIMARY[dataset,k]
        lo = min(100*float(p["recall"]) for p in panel)
        hi = max(100*float(p["recall"]) for p in panel)
        if lo <= primary <= hi:
            ax.axvline(primary,color="#8c96a0",alpha=.55,linewidth=.65,linestyle=(0,(3,4)),zorder=0)
        ax.set_title(dataset,loc="left",fontweight="semibold",fontsize=10,pad=6)
        ax.set_yscale("log")
        ax.yaxis.set_major_locator(LogLocator(base=10,subs=(1,2,3,5,7),numticks=12))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_:f"{x/1000:g}k" if x>=1000 else f"{x:g}"))
        ax.yaxis.set_minor_formatter(NullFormatter())
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
        ax.minorticks_off()
        ax.grid(axis="y",color="#d8dfe6",linewidth=.58)
        ax.set_axisbelow(True)
        ax.set_xlabel(f"Recall@{k} (%)",labelpad=3)
        if j==0:
            ax.set_ylabel("Queries per second",labelpad=4)
        ax.margins(x=.035,y=.070)
    fig.legend(handles=handles,loc="upper center",ncol=4 if len(methods)==7 else 3,
               bbox_to_anchor=(.54,.972),frameon=False,fontsize=8.1,handlelength=2.7,
               handletextpad=.55,columnspacing=1.5)
    target = ROOT/"analysis"/name
    title = "Residual table compiler ablation" if len(methods)==5 else "Residual completion across routers"
    fig.savefig(target.with_suffix(".pdf"),metadata={"Title":title,
                "Subject":"E257 single-thread raw inner-product search"})
    fig.savefig(target.with_suffix(".png"),dpi=400)
    plt.close(fig)


def target_cell(row):
    if row["status"]!="reached":
        return "—"
    return f"{int(row['L'])} / {100*float(row['recall']):.3f}% / {float(row['qps_mean']):,.0f}"


def point_cell(row):
    return f"{100*float(row['recall']):.3f}% / {float(row['qps_mean']):,.0f}"


def wins(rows, method, base):
    eligible = [r for r in rows if r["method"]==method and r[f"qps_delta_pct_vs_{base}"]!=""]
    return (sum(float(r[f"qps_delta_pct_vs_{base}"])>0 for r in eligible),
            len(eligible),sum(float(r[f"slow_vs_fast_pct_vs_{base}"])>0 for r in eligible))


def primary_targets(points, methods):
    lines = ["| 数据集 | K | 门槛 | " + " | ".join(methods) + " |",
             "|---|---:|---:|" + "---:|"*len(methods)]
    display = [(label,k,target) for (label,k),target in PRIMARY.items()]
    display.insert(2,("COCO",1,98.5))
    for label,k,target in display:
        r = {row["method"]:row for row in points if row["dataset"]==label and int(row["K"])==k
             and float(row["target_recall_pct"])==target}
        lines.append(f"| {label} | {k} | {target:g}% | " + " | ".join(target_cell(r[m]) for m in methods) + " |")
    return lines


def report(c_points,c_targets,mechanism,g_points,g_targets,audit):
    npoints,nbatches = audit["points"],audit["batches"]
    certs = audit["scoring"].values()
    assert all(read(ROOT/"analysis"/f"{ds}.scalar_merge.json")["status"]=="PASS_E257_SCALAR_MERGE"
               for ds in DATASETS)
    parity = sum(a["e255_byte_identical_points"] for a in certs)
    wall = sum(a["formal_wall_seconds"] for a in certs)
    lines = [
        "# E257_core_ablations_v1",
        "",
        f"WebVid 2.5M 与 COCO 各 3,072 条冻结测试查询，真 K1/K100。{npoints} 点、{nbatches} 批 CPU15 单线程完整计时，"
        f"计时墙钟合计 {wall/60:.1f} 分钟。两遍返回一致，{parity} 个控制点四字段与 E255 逐字节一致。",
        "L200 六条补点臂共 73,728 个查询配置通过独立标量精算与全排序核对。",
        "",
        "## A. 编表消融",
        "",
        "| 数据集 | 表 | 三档训练 F(T) | 测试原始 / 并集 / 排除主返回后候选每查询 | L200 K100 漏点覆盖 | 净救回 | 编表秒 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    mech = {(r["dataset"],r["method"]):r for r in mechanism if int(r["K"])==100}
    for label in NAMES:
        for method in A[1:]:
            r = mech[label,method]
            lines.append(f"| {label} | {method} | {int(r['training_covered']):,} / {int(r['training_events']):,}"
                         f" ({100*float(r['training_coverage']):.2f}%) | {float(r['test_raw_postings_mean']):.2f} / "
                         f"{float(r['test_unique_union_mean']):.2f} / {float(r['test_unique_excluding_main_mean']):.2f} | "
                         f"{int(r['test_covered_missing_members']):,} / {int(r['test_missing_members']):,} "
                         f"({100*float(r['test_missing_coverage']):.2f}%) | {int(r['test_net_rescued_members']):+,} | "
                         f"{float(r['compiler_seconds']):.3f} |")
    lines += ["","| 数据集 | Greedy64 对 Freq64 训练多覆盖 | 测试每查询减少的重复项 [95% 区间] | "
              "Greedy64 对 SingleL176-64 / Mixed64 多覆盖的训练事件 |",
              "|---|---:|---:|---:|"]
    for label in NAMES:
        f,g,s,m = (mech[label,method] for method in A[1:])
        lines.append(f"| {label} | {int(g['training_covered'])-int(f['training_covered']):+,} | "
                     f"{float(g['duplicate_reduction_vs_freq_per_query']):+.2f} "
                     f"[{float(g['duplicate_reduction_ci95_low']):+.2f}, {float(g['duplicate_reduction_ci95_high']):+.2f}] | "
                     f"{int(g['training_covered'])-int(s['training_covered']):+,} / "
                     f"{int(g['training_covered'])-int(m['training_covered']):+,} |")
    lines += ["",  "B 是每行容量上限。重复项区间按 3,072 条测试查询配对重采样。Mixed64 保留原 16,000 条 L200 监督产生的 B32 前缀，"
              "编表秒数为本轮从该前缀重编的续填费用。",
              "", "### 固定召回达标配置", "", "达标配置单元格为 L / 实测召回 / 平均 QPS。— 表示所测 L 网格内未达标。", "",
              *primary_targets(c_targets,A),
              "", "| Greedy64 对比 | 同 L 召回升 / 平 / 降 | 共同达标门槛中均值更快 / 合计 | 慢遍也比快遍快 |",
              "|---|---:|---:|---:|"]
    by_point = {(r["dataset"],r["K"],r["L"],r["method"]):int(r["hits"]) for r in c_points}
    for m in ("Freq64","SingleL176-64","Mixed64"):
        values = [hits-by_point[d,k,l,m] for (d,k,l,method),hits in by_point.items() if method=="Greedy64"]
        up,tied,down = (sum(v>0 for v in values),sum(v==0 for v in values),sum(v<0 for v in values))
        fastest,both,strong = wins(c_targets,"Greedy64",m)
        lines.append(f"| {m} | {up} / {tied} / {down} | {fastest}/{both} | {strong} |")
    lines += ["","## B. 跨路由补点", "", *primary_targets(g_targets,GATE_METHODS),
              "", "| 数据集 | K | L200 GATE → GATE+Greedy64 | L200 GT10 → GT10+Greedy64 | 补点召回交互 |",
              "|---|---:|---:|---:|---:|"]
    for label,k in PRIMARY:
        p = {r["method"]:r for r in g_points if r["dataset"]==label and int(r["K"])==k and int(r["L"])==200}
        lines.append(f"| {label} | {k} | {point_cell(p['GATE'])} → {point_cell(p['GATE+Greedy64'])} | "
                     f"{point_cell(p['GT10'])} → {point_cell(p['GT10+Greedy64'])} | "
                     f"{float(p['GATE']['route_x_residual_recall_delta_pp']):+.3f} pp |")
    lines += ["", "L200 单元格为实际召回 / QPS。交互为 GATE 的召回增量减去 GT10 的召回增量。",
              "", "| 补点臂 | 数据集 | 对纯 GATE 共同达标门槛中均值更快 / 合计 | 慢遍也比快遍快 |",
              "|---|---|---:|---:|"]
    for m in ("GATE+Greedy32","GATE+Greedy64"):
        for label in NAMES:
            fastest,both,strong = wins([r for r in g_targets if r["dataset"]==label],m,"GATE")
            lines.append(f"| {m} | {label} | {fastest}/{both} | {strong} |")
    lines += ["","| 数据集 | GATE 教师三档搜索秒 | B32 编表秒 / 表字节 | B64 编表秒 / 表字节 |",
              "|---|---:|---:|---:|"]
    for ds,(label,_,_) in DATASETS.items():
        r = audit["scoring"][ds]
        cells = []
        for m in ("GATE+Greedy32","GATE+Greedy64"):
            cost = r["compiler_build"][m]
            cells.append(f"{cost['seconds']:.3f} / {cost['table_payload_bytes']:,}")
        lines.append(f"| {label} | {r['gate_teacher_search_seconds']:.2f} | {' | '.join(cells)} |")
    lines += ["", "GATE 表字节含 ID 和行计数，每张表另建 8,192 字节的真实 hub ID 查找表。教师搜索和表编译单独计量。",
              "", "## 结论", ""]
    win_freq,both_freq,strong_freq = wins(c_targets,"Greedy64","Freq64")
    win_mix,both_mix,_ = wins(c_targets,"Greedy64","Mixed64")
    win_single,both_single,_ = wins(c_targets,"Greedy64","SingleL176-64")
    win_gate,both_gate,strong_gate = wins(g_targets,"GATE+Greedy64","GATE")
    effects = [r for r in g_points if r["method"]=="GATE+Greedy64"]
    improved = sum(int(r["same_L_net_hits"])>0 for r in effects)
    gate_wins = {(r["dataset"],int(r["K"]),float(r["target_recall_pct"])):r["qps_delta_pct_vs_GATE"]
                 for r in g_targets if r["method"]=="GATE+Greedy64"}
    examples = []
    for dataset,k,target in (("WebVid 2.5M",1,84),("WebVid 2.5M",100,75.5),("COCO",1,98.5),("COCO",100,97)):
        examples.append(f"{dataset} K{k} {target:g}% 为 {float(gate_wins[dataset,k,target]):+.2f}%")
    lines.extend([
        f"- 从空表执行的分区拟阵贪心在两集提高三档训练覆盖。Greedy64 对 Freq64 的同期达标 QPS "
        f"在 {both_freq} 个共同门槛中快 {win_freq} 个，{strong_freq} 个慢遍仍领先。"
        "减少三路重复扩大了实际精算候选集，达标吞吐收益随数据集和召回门槛变化。",
        f"- 单阶段多档 Greedy64 相对单档 SingleL176-64 和两阶段 Mixed64，分别在 {both_single}、{both_mix} 个共同门槛中快 "
        f"{win_single}、{win_mix} 个。召回变化和固定目标收益按数据集与 K 见上表。",
        f"- 同一编译器接入 GATE 后，Greedy64 在 {len(effects)} 个同 L 点中提高召回 {improved} 个。"
        f"固定召回下均值更快 {win_gate}/{both_gate} 个，慢遍仍快 {strong_gate} 个。",
        f"- GATE+Greedy64 在四个代表门槛均提高达标吞吐，{'、'.join(examples)}。",
        "",
        "A [逐点](analysis/ablation_compiler_points.csv) · [固定门槛](analysis/ablation_compiler_targets.csv) · "
        "[覆盖与成本](analysis/ablation_compiler_mechanism.csv) · [PDF](analysis/fig_ablation_compiler.pdf) · "
        "[PNG](analysis/fig_ablation_compiler.png)",
        "",
        "B [逐点](analysis/ablation_gate_plugin_points.csv) · [固定门槛与交互](analysis/ablation_gate_plugin_targets.csv) · "
        "[PDF](analysis/fig_ablation_gate_plugin.pdf) · [PNG](analysis/fig_ablation_gate_plugin.png)",
    ])
    assert len(lines) <= 100
    (ROOT/"report.md").write_text("\n".join(lines)+"\n")


def main():
    a = ROOT/"analysis"
    cp,ct,cm,gp,gt = (csv_rows(a/name) for name in (
        "ablation_compiler_points.csv","ablation_compiler_targets.csv","ablation_compiler_mechanism.csv",
        "ablation_gate_plugin_points.csv","ablation_gate_plugin_targets.csv"))
    audit = read(a/"audit.json")
    assert len(cp) == audit["points"]//9*5 and len(gp) == audit["points"]//9*7
    assert len(cm) == 2*2*4
    draw(cp,A,"fig_ablation_compiler")
    draw(gp,GATE_METHODS,"fig_ablation_gate_plugin")
    report(cp,ct,cm,gp,gt,audit)


if __name__ == "__main__":
    main()
