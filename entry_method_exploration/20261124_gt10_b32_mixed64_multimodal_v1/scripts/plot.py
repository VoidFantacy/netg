"""Render the complete comparison and the two curves selected for the paper."""
import csv

from matplotlib import pyplot as plt, ticker
from matplotlib.lines import Line2D

from drive import DATASETS, NAMES, ROOT

plt.rcParams["svg.fonttype"] = "none"
plt.rcParams["font.family"] = "DejaVu Sans"
ink, muted = "#162736", "#4f6374"
styles = {
    "GT10": dict(label="GT10", color="#203749", marker="o", linestyle="--", linewidth=1.8),
    "B32": dict(label="GT10+B32", color="#226da6", marker="s", linestyle="-.", linewidth=1.7),
    "Mixed64": dict(label="GT10+Mixed64", color="#b34e24", marker="^", linestyle="-", linewidth=1.8),
}

with (ROOT / "analysis/points.csv").open() as f:
    rows = list(csv.DictReader(f))

def figure(k, filename, selected):
    fig, axs = plt.subplots(2, 2, figsize=(12.4, 8.5), facecolor="#f7f9fa")
    fig.subplots_adjust(left=.083, right=.969, top=.824, bottom=.093, hspace=.47, wspace=.255)
    fig.text(.083, .944, f"Multimodal Recall@{k}–QPS comparison", fontsize=22, fontweight="bold", color=ink)
    fig.text(.083, .895, f"True K={k} · 3,072 queries per dataset · single thread · two full-query runs per point",
             fontsize=10, color=muted)
    handles = [Line2D([], [], **options, markersize=5.1) for options in selected.values()]
    fig.legend(handles=handles, loc="lower right", bbox_to_anchor=(.974, .882), ncol=3,
               frameon=False, fontsize=10, handlelength=2.55, columnspacing=1.0)
    for ax, ds in zip(axs.flat, DATASETS):
        ax.set_title(NAMES[ds], loc="left", fontsize=13.5, fontweight="bold", color=ink, pad=8)
        for i, (arm, opts) in enumerate(selected.items()):
            data = sorted((r for r in rows if r["dataset"] == ds and int(r["K"]) == k and r["method"] == arm),
                          key=lambda r: int(r["L"]))
            ax.plot([float(p["qps"]) for p in data], [float(p["recall_pct"]) for p in data], **opts,
                    markevery=(i, 3 if len(data) < 24 else 4), markersize=4.9,
                    markeredgecolor="white", markeredgewidth=.58, zorder=5-i)
        ax.set_xscale("log")
        ax.xaxis.set_major_locator(ticker.LogLocator(base=10, subs=(1, 2, 3, 4, 5, 6, 8)))
        ax.xaxis.set_major_formatter(ticker.StrMethodFormatter("{x:,.0f}"))
        ax.xaxis.set_minor_formatter(ticker.NullFormatter())
        ax.yaxis.set_major_locator(ticker.MaxNLocator(5))
        ax.set_axisbelow(True)
        ax.grid(color="#dce5ec", linewidth=.8)
        ax.tick_params(colors=muted, labelsize=9, length=0, pad=6)
        for spine in ax.spines.values():
            spine.set_color("#cbd8e0")
        ax.set_xlabel("Query throughput (QPS, log scale)", color=ink, fontsize=10, labelpad=6)
        ax.set_ylabel(f"Recall@{k} (%)", color=ink, fontsize=10, labelpad=6)
        ax.margins(x=.075, y=.09)
        ax.set_ylim(top=min(100, ax.get_ylim()[1]))
    for suffix in ("png", "svg"):
        fig.savefig(ROOT / "analysis" / f"{filename}_k{k}.{suffix}", dpi=185, facecolor=fig.get_facecolor())
    plt.close(fig)


for k in (1, 100):
    figure(k, "recall_qps", styles)
    figure(k, "recall_qps_paper", {arm: styles[arm] for arm in ("GT10", "Mixed64")})
