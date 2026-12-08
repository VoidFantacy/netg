"""Produce the English figures and compact four-table result summary."""
from collections import Counter
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, StrMethodFormatter
from PIL import Image

from common import *

AN=ROOT/"analysis"
COLORS=("#0072B2","#D55E00","#009E73")
SHORT={"COCO":"COCO","Flickr30k":"Flickr30k","WebVid 2.5M":"WebVid 2.5M",
       "Yandex first10M":"Yandex 10M","Deep10M":"Deep10M","BIGANN-SIFT10M":"BIGANN-SIFT10M","GIST1M":"GIST1M"}
REP=(("WebVid 2.5M",1,84.),("WebVid 2.5M",100,75.5),("COCO",1,98.5),
     ("COCO",1,99.),("COCO",100,97.))

plt.rcParams.update({"font.family":"DejaVu Sans","font.size":8.5,"axes.spines.top":False,
    "axes.spines.right":False,"pdf.fonttype":42,"axes.labelsize":9,"legend.fontsize":8,
    "axes.titleweight":"semibold","axes.titlesize":10,"figure.facecolor":"white",
    "axes.edgecolor":"#52606D","axes.labelcolor":"#263547","xtick.color":"#263547","ytick.color":"#263547"})


def write_figure(fig,stem):
    base=AN/stem
    fig.savefig(base.with_suffix(".pdf"),bbox_inches="tight",pad_inches=.1)
    fig.savefig(base.with_suffix(".png"),dpi=300,bbox_inches="tight",pad_inches=.1)
    plt.close(fig)
    pdf=base.with_suffix(".pdf").read_bytes()
    assert pdf.startswith(b"%PDF-") and b"/Subtype /Image" not in pdf
    with Image.open(base.with_suffix(".png")) as img:
        assert img.width>=2000 and img.height>=1000
        img.verify()


def plot_sensitivity(bt,nt):
    fig,axes=plt.subplots(2,2,figsize=(8.6,5.4),layout="constrained",sharey="row")
    for j,name in enumerate(("WebVid 2.5M","COCO")):
        for i,(rows,var,levels) in enumerate(((bt,"B",list(map(str,B_VALUES))),
                                             (nt,"N_train",[*map(str,PREFIXES),"Full"]))):
            ax=axes[j,i]
            relevant=[r for r in REP if r[0]==name]
            ax.set_title(name+"  |  "+("Table capacity" if i==0 else "Training set size"),loc="left")
            for s,(_,k,target) in enumerate(relevant):
                group={r[var]:r for r in rows if r["dataset"]==name and int(r["K"])==k
                       and float(r["target_recall_pct"])==target}
                qps=[float(group[level]["qps_mean"]) if group[level]["qps_mean"] else np.nan for level in levels]
                ax.plot(range(len(levels)),qps,marker=("o","s","^")[s],lw=1.6,ms=4.5,
                        c=COLORS[s],label=f"K = {k}, {target:g}%")
            ax.set_xticks(range(len(levels)),levels if i==0 else ["2k","4k","8k","16k","Full"])
            ax.set_xlabel("Entries per hub, B" if i==0 else "Training queries")
            ax.grid(axis="y",alpha=.25,lw=.55)
            ax.set_axisbelow(True)
            ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
            ax.yaxis.set_major_locator(MaxNLocator(5))
            if i==0:
                ax.set_ylabel("QPS at recall target")
            ax.legend(loc="lower right",frameon=True,facecolor="white",edgecolor="none",framealpha=.92,
                      ncol=1 if len(relevant)<3 else 2)
    write_figure(fig,"fig_sensitivity_B_Ntrain")


def plot_latency_gate(stages,gates):
    fig,axes=plt.subplots(1,3,figsize=(12.5,4.45),layout="constrained",
                         gridspec_kw={"width_ratios":[1,1,1.33]})
    colors=("#5BB6A9","#3B6894","#E5A741","#BA6270","#CCD3D9")
    series=("route","main_search","res_lookup_dedup","res_score_merge","unassigned")
    stages_keys={(r["dataset"],int(r["K"]),r["method"]):r for r in stages}
    rows=[(name,method) for name in NAMES.values() for method in ("GT10+Mixed64","GT10+Greedy64")
          if (name,1,method) in stages_keys]
    ys=np.arange(len(rows))
    xsmax=max(float(r["t_total_us"]) for r in stages)
    bar_titles=["Micro-HNSW","NSG search","Lookup + dedup","Score + merge","Other wall"]
    for k,ax in zip((1,100),axes[:2]):
        offset=np.zeros(len(rows))
        for part,color,label in zip(series,colors,bar_titles):
            size=np.array([float(stages_keys[d,k,m][f"t_{part}_us"]) for d,m in rows])
            ax.barh(ys,size,left=offset,height=.66,color=color,label=label,linewidth=0)
            offset+=size
        ax.set_xlim(0,xsmax*1.13)
        ax.set_ylim(len(ys)-.45,-.7)
        for i,value in enumerate(offset):
            row=stages_keys[rows[i][0],k,rows[i][1]]
            untraced=float(row["formal_total_us_from_qps"])
            ax.vlines(untraced,i-.30,i+.30,color="#16202A",linewidth=.85)
        ax.set_yticks(ys,[(SHORT[d]+" · "+("Greedy64" if m.endswith("Greedy64") else "Mixed64"))
                         for d,m in rows] if k==1 else [""]*len(ys))
        ax.set_title(f"Online stages  |  K = {k}",loc="left")
        ax.set_xlabel("Mean latency (µs/query)")
        ax.grid(axis="x",alpha=.22,lw=.5)
        ax.set_axisbelow(True)
        ax.xaxis.set_major_locator(MaxNLocator(4))
    ax=axes[2]
    values=np.array([float(r["cal_matched_cost_gain_pp"]) for r in gates])
    ys=np.arange(len(gates))
    tone=[COLORS[2] if g=="ENABLE" else COLORS[1] for g in [r["decision"] for r in gates]]
    ax.barh(ys,values,color=tone,height=.62)
    scale=max(abs(values))
    ax.axvline(0,color="#34465B",lw=.8)
    ax.set_xlim(min(values.min()*1.55,-.48*scale),max(values.max()*1.33,.18*scale))
    for i,value in enumerate(values):
        label=f"{value:+.3f}"
        ax.annotate(label,(value,i),xytext=(4 if value>=0 else -4,0),textcoords="offset points",
                    va="center",ha="left" if value>=0 else "right",fontsize=8)
    ax.set_yticks(ys,[SHORT[r["dataset"]] for r in gates])
    ax.invert_yaxis()
    ax.set_title("Offline gate  |  K = 100",loc="left")
    ax.set_xlabel("Recall gain at matched cost (pp)")
    ax.grid(axis="x",alpha=.22,lw=.5)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_locator(MaxNLocator(5))
    handles,labels=axes[0].get_legend_handles_labels()
    from matplotlib.lines import Line2D
    handles.append(Line2D([0],[0],color="#16202A",lw=1.1,marker="|",linestyle="none",markersize=8))
    labels.append("Uninstrumented total")
    axes[0].legend(handles,labels,loc="upper left",bbox_to_anchor=(0,-.15),ncol=3,frameon=False)
    write_figure(fig,"fig_latency_breakdown_and_gate")


def fnum(v, digits=0):
    return f"{float(v):,.{digits}f}" if v not in ("",None) else "—"


def fastest(rows):
    return max((r for r in rows if r["status"]=="reached"),key=lambda r:float(r["qps_mean"]),default=None)


def header(labels,align=None):
    return ["| "+" | ".join(labels)+" |","| "+" | ".join(align or ["---"]+["---:"]*(len(labels)-1))+" |"]


def tabline(*values):
    return "| "+" | ".join(map(str,values))+" |"


def gates_stats(rows):
    both=[r for r in rows if r["auto_status"]==r["gt10_status"]=="reached"]
    a=sum(r["auto_status"]=="reached" for r in rows)
    g=sum(r["gt10_status"]=="reached" for r in rows)
    wins=sum(float(r["qps_delta_pct_vs_GT10"])>0 for r in both)
    ties=sum(float(r["qps_delta_pct_vs_GT10"])==0 for r in both)
    slow=sum(float(r["qps_slow_vs_GT10_fast_pct"])>0 for r in both)
    return dict(targets=len(rows),auto_reached=a,gt10_reached=g,both=len(both),wins=wins,ties=ties,
                losses=len(both)-wins-ties,slow_wins=slow,
                extra=sum(r["auto_status"]=="reached" and r["gt10_status"]!="reached" for r in rows),
                lost=sum(r["auto_status"]!="reached" and r["gt10_status"]=="reached" for r in rows),
                median_delta_pct=median(float(r["qps_delta_pct_vs_GT10"]) for r in both) if both else None)


def report(bt,nt,stages,gates,overhead,gresults):
    audit=jread(AN/"audit.json")
    b200={(r["dataset"],int(r["B"])):r for r in read_csv(AN/"sensitivity_B_points.csv")
          if r["K"]=="100" and r["L"]=="200"}
    n200={(r["dataset"],r["N_train"]):r for r in read_csv(AN/"sensitivity_Ntrain_points.csv")
          if r["K"]=="100" and r["L"]=="200"}
    costs=[]
    size_effect=[]
    for ds in ("WebVid 2.5M","COCO"):
        b64,b128=[b200[ds,b] for b in (64,128)]
        costs.append(f"{ds} {int(b64['net_rescued_hits']):,}→{int(b128['net_rescued_hits']):,}，"
                     f"精算 {float(b64['exact_evals_per_query']):.1f}→{float(b128['exact_evals_per_query']):.1f} 次/查询")
        small,full=[n200[ds,n] for n in ("2000","Full")]
        size_effect.append(f"{ds} {int(small['net_rescued_hits']):,}→{int(full['net_rescued_hits']):,}")
    opts=[f"{'WebVid' if n.startswith('WebVid') else n} K{k} {t:g}%" for n,k,t in REP]
    stats=gates_stats(gresults)
    slower=[r for r in gresults if r.get("qps_delta_pct_vs_GT10") and float(r["qps_delta_pct_vs_GT10"])<0]
    loss_note=""
    if len(slower)==1:
        r=slower[0]
        loss_note=(f"唯一变慢为 {r['dataset']} K{r['K']} 的 {100*float(r['target_recall']):g}% 门槛，"
                   f"Auto-Gated QPS 低 {abs(float(r['qps_delta_pct_vs_GT10'])):.2f}%。")
    enabled=[r["dataset"] for r in gates if r["decision"]=="ENABLE"]
    disabled=[r["dataset"] for r in gates if r["decision"]=="DISABLE"]
    ref_enabled={"COCO","Flickr30k","WebVid 2.5M"}
    mismatches=(set(enabled)^ref_enabled)
    reached="、".join(enabled) or "无"
    closed="、".join(disabled) or "无"
    outcome=(f"七集符合预期 {7-len(mismatches)}/7。偏差为"+"、".join(n for n in NAMES.values() if n in mismatches)+"。"
             if mismatches else "七集开关均符合预期。")
    lines=["# E258_sensitivity_overhead_gate_v1","",
           f"A/B/C 完成。正常计时 {audit['formal_points']} 点、{audit['formal_batches']} 批，阶段计时另测 {audit['stage_points']} 点、{2*audit['stage_points']} 批。"
           "正式点使用 CPU15 单线程、真 K1/K100，完整 QPS 取两遍算术均值。","",
           "## 1. 表容量 B","",
           *header(["B",*opts])]
    for b in B_VALUES:
        q=[next(r for r in bt if r["B"]==str(b) and r["dataset"]==ds and int(r["K"])==k
                and float(r["target_recall_pct"])==t) for ds,k,t in REP]
        lines.append(tabline(b,*(fnum(r["qps_mean"]) for r in q)))
    picks=[]
    for ds,k,t in REP:
        ps=fastest([r for r in bt if r["dataset"]==ds and int(r["K"])==k and float(r["target_recall_pct"])==t])
        picks.append(f"B{ps['B']}" if ps else "未达标")
    lines+=["",f"表内是最快实际达标 QPS，横线表示网格内未达标。按列最快为 {'、'.join(picks)}。"
               "完整同 L 曲线与编译收据见 CSV。",
            "K100/L200 从 B64 到 B128 的净救回成员数及成本为 " + "。".join(costs) + "。",
            "[同 L 测点](analysis/sensitivity_B_points.csv) · [固定门槛](analysis/sensitivity_B_targets.csv)","",
            "## 2. 训练查询规模（B64）","",*header(["训练查询",*opts])]
    for n in [*map(str,PREFIXES),"Full"]:
        q=[next(r for r in nt if r["N_train"]==n and r["dataset"]==ds and int(r["K"])==k
                and float(r["target_recall_pct"])==t) for ds,k,t in REP]
        lines.append(tabline(n,*(fnum(r["qps_mean"]) for r in q)))
    picks=[]
    for ds,k,t in REP:
        ps=fastest([r for r in nt if r["dataset"]==ds and int(r["K"])==k and float(r["target_recall_pct"])==t])
        picks.append(ps["N_train"] if ps else "未达标")
    lines+=["",f"按列最快的训练规模为 {'、'.join(picks)}。Full 为 WebVid 24,192 / COCO 20,096。"
               "E257 的 COCO Full 包含 4,096 条与正式窗隔离的公开池行。C 只用原始残差角色的 16,000 条。",
            "K100/L200 从 2,000 条到 Full 的净救回成员数为 " + "，".join(size_effect) + "。",
            "[同 L 测点](analysis/sensitivity_Ntrain_points.csv) · [固定门槛](analysis/sensitivity_Ntrain_targets.csv)","",
            "## 3. 七集 Mixed64 系统开销","",
            *header(["数据集","底库+图 MB","插件 MB（占比）","表 KB","离线已记录秒","路由 µs","主搜 µs",
                     "查表 µs","精算 µs","完整 µs"])]
    for r in overhead:
        def pair(field):
            return "/".join(fnum(r[f"Mixed64_K{k}_{field}"],1) for k in (1,100))
        lines.append(tabline(r["dataset"],fnum(r["base_plus_NSG_MB"],1),
            f"{fnum(r['plugin_total_MB'],2)} ({fnum(r['plugin_pct_of_base_plus_NSG'],3)}%)",
            fnum(r["Mixed64_table_KB"],1),fnum(r["offline_system_recorded_subtotal_s"],1),
            *(pair(f"t_{stage}_us") for stage in ("route","main_search","res_lookup_dedup","res_score_merge")),
            pair("t_total_us")))
    shifts=[float(r["total_delta_pct_vs_formal_qps"]) for r in stages]
    lines+=["",f"时间为 L200 的 K1/K100。18 个分段点与无插桩点逐字节一致，"
               f"总墙钟相对正式 QPS 换算时间偏差 {min(shifts):+.2f}% 至 {max(shifts):+.2f}%。"
                "完整时间含分配、拷贝与释放。离线列为历史可核收据之和，组件与缺项见 CSV。",
             (f"COCO 与 Flickr30k 相邻进程复核的 6 个配置中，分段相对无插桩平均墙钟偏差 "
              f"{audit['adjacent_recheck_min_pct']:+.2f}% 至 {audit['adjacent_recheck_max_pct']:+.2f}%。"
              "主表仍展示原正式 QPS 对照。") if "adjacent_recheck_pairs" in audit else "",
             "[系统开销](analysis/overhead_7datasets.csv) · [分段与占比](analysis/stage_latency_breakdown.csv)","",
             "## 4. 离线开关与 110 个固定门槛","",
             *header(["数据集","Fit / Cal","覆盖","救回 / 查询","救回 / 百次精算","匹配 L","Δ Recall pp",
                      "开关","达标 Auto/GT10/总","更快/共同达标"])]
    for r in gates:
        m=gates_stats([g for g in gresults if g["dataset"]==r["dataset"]])
        lines.append(tabline(r["dataset"],f"{int(r['fit_queries']):,} / {int(r['cal_queries']):,}",
                 f"{100*float(r['cal_miss_coverage']):.2f}%",fnum(r["cal_rescues_per_query"],3),
                 fnum(r["cal_rescue_per_100_evals"],3),r["cal_matched_L"],
                 f"{float(r['cal_matched_cost_gain_pp']):+.3f}",r["decision"],
                 f"{m['auto_reached']}/{m['gt10_reached']}/{m['targets']}",f"{m['wins']}/{m['both']}"))
    lines+=["",f"**开启 {reached}。关闭 {closed}。** {outcome}",
              f"110 个门槛中 Auto-Gated 达标 {stats['auto_reached']} 个，GT10 达标 {stats['gt10_reached']} 个。"
              f"新达标 {stats['extra']}，丢失 {stats['lost']}。共同达标 {stats['both']} 个，其中 "
              f"{stats['wins']} 个更快、{stats['ties']} 个持平、{stats['losses']} 个更慢，"
              f"{stats['slow_wins']} 个慢遍仍快于 GT10 快遍。",
              loss_note,
              "开关在加载公开测试前冻结。匹配 L 取校准集中均值时延预算内最大的实测 GT10 L，"
              "开关由 Greedy64 净召回差的符号决定。上线评测沿用 fit 表。关闭集沿用 E255 的冻结 GT10 曲线。",
              "[校准指标及 Greedy32](analysis/offline_gate_7datasets.csv) · "
              "[校准时延网格](analysis/offline_gate_calibration_points.csv) · [110 个固定门槛](analysis/auto_gated_targets_110.csv)","",
              "[敏感性 PDF](analysis/fig_sensitivity_B_Ntrain.pdf) · [分段与开关 PDF](analysis/fig_latency_breakdown_and_gate.pdf) · "
              "[协议](protocol.md) · [核验](analysis/audit.json)"]
    assert len(lines)<=110
    (ROOT/"report.md").write_text("\n".join(lines)+"\n")
    jwrite(AN/"auto_gate_summary.json",dict(stats,enable=enabled,disable=disabled,
           expected_match=7-len(mismatches),per_dataset={name:gates_stats([r for r in gresults if r["dataset"]==name])
              for name in NAMES.values()}))


def main():
    bt=read_csv(AN/"sensitivity_B_targets.csv")
    nt=read_csv(AN/"sensitivity_Ntrain_targets.csv")
    stage=read_csv(AN/"stage_latency_breakdown.csv")
    gate=read_csv(AN/"offline_gate_7datasets.csv")
    plot_sensitivity(bt,nt)
    plot_latency_gate(stage,gate)
    report(bt,nt,stage,gate,read_csv(AN/"overhead_7datasets.csv"),read_csv(AN/"auto_gated_targets_110.csv"))


if __name__=="__main__":
    main()
