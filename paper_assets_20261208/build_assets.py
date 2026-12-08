"""Build the E260 paper figures and LaTeX tables from verified experiment CSVs."""

import csv
from decimal import Decimal
from hashlib import sha256
import json
import math
import os
from pathlib import Path

OUT = Path(__file__).resolve().parent
REPO = OUT.parent
EXPERIMENTS = REPO / "entry_method_exploration"
ROOTS = {
    255: "20261207_e255_paper_main_baselines_v1",
    256: "20261207_e256_roargraph_baseline_v1",
    257: "20261208_e257_core_ablations_v1",
    258: "20261208_e258_sensitivity_overhead_gate_v1",
    259: "20261208_e259_hnsw_plugin_generality_v1",
    260: "20261208_e260_paper_assets_v1",
}
E260 = EXPERIMENTS / ROOTS[260]
os.environ.setdefault("MPLCONFIGDIR", str(E260 / "tmp/matplotlib"))
os.environ.setdefault("XDG_CACHE_HOME", str(E260 / "tmp"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.patches import Patch
import numpy as np

MULTIMODAL = ("COCO", "Flickr30k", "WebVid 2.5M", "Yandex first10M")
ABLATION_DATASETS = ("WebVid 2.5M", "COCO")
DATASETS = (*MULTIMODAL, "Deep10M", "BIGANN-SIFT10M", "GIST1M")
PRIMARY = dict(zip(MULTIMODAL, (("99", "97"), ("99.5", "97.5"), ("84", "75.5"), ("92", "90"))))
O_ROUTE, O_B32, OURS = "Ours-Route", "Ours-B32", "Ours"
FREQ, SINGLE, MIXED, GREEDY = "Freq64", "Single-L176", "Two-Stage (Mixed64)", "Submodular (Greedy64)"
G32, G64 = "GATE+SRC-32", "GATE+SRC-64"
H_ROUTE, H32, H64 = "HNSW+Route", "HNSW+Route+SRC-32", "HNSW+Route+SRC-64"
MAIN = ("NSG", "GATE", "HNSW", "RoarGraph", O_ROUTE, O_B32, OURS)
FROZEN_NSG = ("NSG", "GATE", O_ROUTE, O_B32, OURS)
GATE = ("NSG", "GATE", G32, G64, O_ROUTE, OURS)
HNSW = ("HNSW", H_ROUTE, H32, H64)
MAIN_NAMES = {"GT10": O_ROUTE, "GT10+B32": O_B32, "Greedy64": OURS, "GT10+Greedy64": OURS}
GATE_NAMES = MAIN_NAMES | {"GATE+Greedy32": G32, "GATE+Greedy64": G64}
HNSW_NAMES = {"HNSW+GT10": H_ROUTE, "HNSW+GT10+Greedy32": H32, "HNSW+GT10+Greedy64": H64}
COMPILER_NAMES = {"Freq64": FREQ, "SingleL176-64": SINGLE, "Mixed64": MIXED, "Greedy64": GREEDY}

STYLES = {
    "NSG": ("#606872", "o", (0, (2, 2))),
    "GATE": ("#825da4", "P", (0, (5, 2))),
    "HNSW": ("#217a73", "D", (0, (5, 2, 1, 2))),
    "RoarGraph": ("#9e610c", "v", (0, (6, 2))),
    O_ROUTE: ("#286aab", "^", (0, (3, 1.4))),
    O_B32: ("#946b12", ">", (0, (3, 1.4))),
    OURS: ("#bd3046", "s", "-"),
    G32: ("#1c837e", "D", (0, (5, 2, 1, 2))),
    G64: ("#9e610c", "v", (0, (6, 2))),
    H_ROUTE: ("#286aab", "^", (0, (3, 1.4))),
    H32: ("#825da4", "P", (0, (5, 2))),
    H64: ("#bd3046", "s", "-"),
}
STAGES = {
    "t_route_us": ("Routing", "#326fa6"),
    "t_main_search_us": ("Graph search", "#a8c5df"),
    "t_res_lookup_dedup_us": ("Lookup and dedup.", "#437e73"),
    "t_res_score_merge_us": ("Scoring and merge", "#c9854d"),
    "t_unassigned_us": ("Other batch work", "#c4c6ca"),
}
GATE_COLORS = {"ENABLE": "#2d7f5e", "DISABLE": "#bd642b"}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8.2, "pdf.fonttype": 42,
    "axes.titlesize": 9.0, "axes.titleweight": "semibold", "axes.labelsize": 8.4,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": .6,
    "axes.edgecolor": "#646c76", "axes.labelcolor": "#1f2730",
    "xtick.labelsize": 7.6, "ytick.labelsize": 7.6, "xtick.color": "#343c44",
    "ytick.color": "#343c44", "legend.fontsize": 8.0, "savefig.facecolor": "white",
})


class Sources:
    def __init__(self):
        self.hashes = {}
        self.cache = {}

    def csv(self, experiment, name):
        root = EXPERIMENTS / ROOTS[experiment]
        rel = f"analysis/{name}.csv"
        path = root / rel
        if path not in self.cache:
            seal = root / "seal.json"
            manifest = json.loads(seal.read_text())
            assert manifest["status"] == f"SEALED_E{experiment}", seal
            record = manifest["files"][rel]
            payload = path.read_bytes()
            digest = sha256(payload).hexdigest()
            assert digest == record["sha256"] and len(payload) == record["bytes"], path
            self.hashes[str(path.relative_to(REPO))] = digest
            self.cache[path] = list(csv.DictReader(payload.decode().splitlines()))
        return self.cache[path]


SRC = Sources()


def by_key(rows, keys):
    result = {tuple(r[k] for k in keys): r for r in rows}
    assert len(result) == len(rows), keys
    return result


def budget(row):
    for field in ("param_L_or_ef", "param_L", "efSearch", "L"):
        if field in row:
            return int(row[field])
    raise KeyError(row)


def study_points(rows, experiment, names, methods):
    test_sizes = {r["dataset"]: int(r["test_queries"]) for r in SRC.csv(260, "dataset_specs")}
    points = []
    for r in rows:
        dataset, method = r["dataset"], names.get(r["method"], r["method"])
        if dataset not in MULTIMODAL or method not in methods:
            continue
        k, recall = int(r["K"]), float(r["recall"])
        denominator = test_sizes[dataset]*k
        hits = int(r["hits"]) if r.get("hits") else round(recall*denominator)
        assert math.isclose(recall, hits/denominator, abs_tol=1e-13)
        points.append(dict(dataset=dataset, K=k, method=method, budget=budget(r), recall=recall,
                           qps=float(r["qps_mean"]), qps_r1=float(r["qps_r1"]),
                           qps_r2=float(r["qps_r2"]), experiment=experiment, hits=hits))
    return points


def primary(dataset, k):
    return Decimal(PRIMARY[dataset][k == 100]) / 100


def at_recall(rows, dataset, k, method, target, field="target_recall"):
    scale = 100 if field.endswith("_pct") else 1
    hits = [r for r in rows if r["dataset"] == dataset and int(r["K"]) == k and r["method"] == method
            and math.isclose(float(r[field]), float(target*scale), rel_tol=0, abs_tol=1e-10)]
    assert len(hits) == 1, (dataset, k, method, target)
    return hits[0]


def measured_frontier(rows):
    best = {}
    for r in rows:
        x, y = r["recall"]*100, r["qps"]
        best[x] = max(y, best.get(x, 0))
    frontier, fastest = [], 0
    for x, y in sorted(best.items(), reverse=True):
        if y > fastest:
            frontier.append((x, y))
            fastest = y
    return np.asarray(frontier[::-1])


def figure_save(fig, stem):
    for ext in ("pdf", "png"):
        meta = {"Creator": "E260_paper_assets_v1", "CreationDate": None} if ext == "pdf" else None
        fig.savefig(OUT / "figures" / f"{stem}.{ext}", dpi=300, metadata=meta)
    plt.close(fig)


def qps_tick(value, _):
    return f"{value/1000:g}k" if value >= 1000 else f"{value:g}"


def limits_for(series, declared, dataset, k):
    # The plot interval intersects all methods' measured recall spans and the fixed target band.
    low = max(max(x[:, 0].min() for x in series), min(declared)*100)
    high = min(min(x[:, 0].max() for x in series), max(declared)*100)
    assert low < high and any(low <= v*100 <= high for v in declared), (dataset, k, low, high)
    return low, high


def curve_panels(stem, points, panels, methods, fixed_targets, step=False):
    fig, axes = plt.subplots(2, 2, figsize=(7.15, 4.75))
    fig.subplots_adjust(left=.098, right=.974, top=.855, bottom=.102, wspace=.26, hspace=.42)
    handles, ranges = [], []
    for i, (ax, (dataset, k)) in enumerate(zip(axes.flat, panels)):
        pool = [p for p in points if (p["dataset"], p["K"]) == (dataset, k)]
        series = [measured_frontier([p for p in pool if p["method"] == m]) for m in methods]
        declared = fixed_targets[dataset, k]
        # Use measured recall spans before Pareto filtering, which can drop slow ties at the low end.
        spans = [np.asarray([(p["recall"]*100, p["qps"]) for p in pool if p["method"] == m])
                 for m in methods]
        lo, hi = limits_for(spans, declared, dataset, k)
        ranges.append([dataset, k, lo, hi])
        y_extent = []
        for method, data in zip(methods, series):
            color, marker, line = STYLES[method]
            x, y = data.T
            shown = (lo <= x) & (x <= hi)
            # Include boundary-crossing segments when setting the QPS limits.
            y_extent.extend(y[shown])
            if step:
                y_extent.extend(y[np.clip(np.searchsorted(x, [lo, hi]), 0, len(x)-1)])
            else:
                y_extent.extend(np.interp([lo, hi], x, y))
            emphasized = method in (OURS, H64)
            draw = ax.step if step else ax.plot
            opts = {"where": "pre"} if step else {}
            handle, = draw(x, y, label=method, c=color, ls=line, marker=marker,
                           markevery=max(1, int(shown.sum()) // 12), ms=3.0 if emphasized else 2.65,
                           mfc=color if emphasized else "white", mew=.61,
                           lw=1.9 if emphasized else 1.12, zorder=4 if emphasized else 3, **opts)
            if i == 0:
                handles.append(handle)
        low_qps, high_qps = min(y_extent), max(y_extent)
        pad = .10 * (high_qps - low_qps)
        ax.set(xlim=(lo, hi), ylim=(max(0, low_qps-pad), high_qps+pad), xlabel=f"Recall@{k} (%)")
        ax.set_title(dataset, loc="left", pad=4)
        if i % 2 == 0:
            ax.set_ylabel("Queries per second")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, min_n_ticks=3))
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, min_n_ticks=3))
        ax.yaxis.set_major_formatter(FuncFormatter(qps_tick))
        ax.grid(axis="y", color="#dbe0e6", linewidth=.55)
        ax.set_axisbelow(True)
        ax.tick_params(length=3, pad=2)
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(.5, .982),
               ncol=3 if len(methods) == 6 else 2, frameon=False,
               handlelength=2.35, columnspacing=1.2, labelspacing=.55)
    figure_save(fig, stem)
    return ranges


def fixed_key(targets):
    lookup = {}
    for r in targets:
        if r["dataset"] in MULTIMODAL and r["method"] == "NSG":
            lookup.setdefault((r["dataset"], int(r["K"])), set()).add(float(r["target_recall"]))
    return lookup


def main_rows(points, targets):
    output = []
    n_by_dataset = {r["dataset"]: int(r["test_queries"]) for r in SRC.csv(260, "dataset_specs")}
    for dataset in MULTIMODAL:
        for k in (1, 100):
            baseline = at_recall(targets, dataset, k, "NSG", primary(dataset, k))
            minimum = int(baseline["target_hits"])
            assert minimum == math.ceil(primary(dataset, k)*n_by_dataset[dataset]*k)
            selected = {}
            for method in MAIN:
                eligible = [p for p in points if (p["dataset"], p["K"], p["method"]) == (dataset, k, method)
                            and p["hits"] >= minimum]
                selected[method] = max(eligible, key=lambda p: (p["qps"], -p["budget"]), default=None)
            for name in ("NSG", "GATE", "HNSW", "RoarGraph", "GT10+B32"):
                expected = at_recall(targets, dataset, k, name, primary(dataset, k))
                actual = selected[MAIN_NAMES.get(name, name)]
                if expected["status"] == "reached":
                    assert actual["budget"] == int(expected["param_L_or_ef"]) and actual["qps"] == float(expected["qps_mean"])
                else:
                    assert actual is None
            output.append((dataset, k, selected))
    return output


def fig_sensitivity():
    fig, grid = plt.subplots(2, 2, figsize=(7.15, 4.45), sharey="row")
    fig.subplots_adjust(left=.105, right=.972, top=.871, bottom=.113, wspace=.20, hspace=.49)
    studies = (("B", r"Capacity per hub $B$"), ("Ntrain", r"Training queries $N_{\mathrm{train}}$"))
    colors = {1: "#286aab", 100: "#bd3046"}
    handles = {}
    for j, (study, x_label) in enumerate(studies):
        rows = SRC.csv(258, f"sensitivity_{study}_targets")
        for i, dataset in enumerate(ABLATION_DATASETS):
            ax = grid[i, j]
            for k in (1, 100):
                target = float(primary(dataset, k)*100)
                pts = [r for r in rows if r["dataset"] == dataset and int(r["K"]) == k
                       and math.isclose(float(r["target_recall_pct"]), target)]
                if j == 0:
                    xs = [int(r["B"]) for r in pts]
                else:
                    xs = [int(r["train_queries"]) for r in pts]
                assert xs == sorted(set(xs)) and len(xs) > 1
                ys = [float(r["qps_mean"]) if r["status"] == "reached" else np.nan for r in pts]
                handle, = ax.plot(xs, ys, c=colors[k], marker="o" if k == 1 else "s",
                                  ms=4, lw=1.65, label=f"Recall@{k}")
                handles[k] = handle
                final = next((index for index in range(len(ys)-1, -1, -1) if math.isfinite(ys[index])))
                offset = 6 if k == 1 else -9
                ax.annotate(f"{target:g}%", (xs[final], ys[final]), xytext=(-2, offset),
                            textcoords="offset points", ha="right", va="center", fontsize=7.7, color=colors[k])
            if j == 1:
                ax.set_xscale("log", base=2)
                ax.set_xticks(xs, [f"{x/1000:g}k" if x != max(xs) else "Full" for x in xs])
                ax.minorticks_off()
            else:
                ax.set_xticks(xs)
            ax.set_title(dataset, loc="left", pad=4)
            ax.set_xlabel(x_label)
            if j == 0:
                ax.set_ylabel("Queries per second")
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5, min_n_ticks=3))
            ax.yaxis.set_major_formatter(FuncFormatter(qps_tick))
            ax.grid(axis="y", color="#dbe0e6", linewidth=.55)
            ax.set_axisbelow(True)
            ax.margins(x=.06, y=.19)
    fig.legend(handles=list(handles.values()), loc="upper center", bbox_to_anchor=(.5,.984),
               ncol=2, frameon=False, handlelength=2.2, columnspacing=1.6)
    figure_save(fig, "fig4_sensitivity_B_Ntrain")


def fig_latency(latency, gates):
    fig, (ax, br) = plt.subplots(1, 2, figsize=(7.15, 3.65), sharey=True,
                                gridspec_kw={"width_ratios": (1.29, 1)})
    fig.subplots_adjust(left=.207, right=.974, top=.785, bottom=.165, wspace=.265)
    positions = np.arange(len(DATASETS))
    left = np.zeros_like(positions, dtype=float)
    for key, (name, color) in STAGES.items():
        width = np.array([float(latency[d, "100"][key]) for d in DATASETS])
        ax.barh(positions, width, left=left, color=color, height=.64, label=name)
        left += width
    assert np.allclose(left, [float(latency[d, "100"]["t_total_us"]) for d in DATASETS])
    ax.set_yticks(positions, DATASETS)
    ax.invert_yaxis()
    ax.set_xlabel(r"Time per query ($\mu$s)")
    ax.set_title("Two-Stage (Mixed64) at $L=200$, $K=100$", loc="left", pad=7)
    d_gain = [float(gates[d,]["cal_matched_cost_gain_pp"]) for d in DATASETS]
    decisions = [gates[d,]["decision"] for d in DATASETS]
    colors = [GATE_COLORS[decision] for decision in decisions]
    br.barh(positions, d_gain, color=colors, height=.64)
    br.axvline(0, color="#58616a", lw=.65, zorder=3)
    br.set_title("Offline calibration", loc="left", pad=7)
    br.set_xlabel(r"Matched-cost $\Delta R_{\mathrm{cal}}$ (pp)")
    br.set_xlim(min(d_gain)-.48, max(d_gain)+.46)
    for y, gain, color in zip(positions, d_gain, colors):
        positive = gain >= 0
        br.annotate(f"{gain:+.2f}", (gain, y), xytext=(3 if positive else -3, 0),
                    textcoords="offset points", va="center", ha="left" if positive else "right",
                    color=color, fontsize=7.0)
    for pane in (ax, br):
        pane.grid(axis="x", color="#dbe0e6", linewidth=.52)
        pane.set_axisbelow(True)
        pane.xaxis.set_major_locator(MaxNLocator(nbins=5))
        pane.tick_params(axis="y", length=0)
    fig.legend(handles=[Patch(color=color, label=name) for name, color in
                        (*STAGES.values(), *GATE_COLORS.items())], loc="upper center",
               bbox_to_anchor=(.5, .987), ncol=4, frameon=False, handlelength=1.15,
               columnspacing=1.12, fontsize=7.5)
    figure_save(fig, "fig5_latency_and_gate")


def integer(value):
    return f"{int(value):,}"


def numeric(value, decimals=1):
    return f"{float(value):,.{decimals}f}"


def percent(value):
    return rf"{float(value):g}\%"


def multiplier(value, decimals=2):
    return rf"${value:.{decimals}f}\times$"


def panel(columns, headers, body, title=None):
    assert len(columns) == len(headers)
    assert all(len(r) == len(headers) for r in body)
    lines = []
    if title is not None:
        lines.append(rf"\textbf{{{title}}}\par\smallskip")
    lines.extend([rf"\begin{{tabular}}{{@{{}}{columns}@{{}}}}", r"\toprule",
                  " & ".join(headers) + r" \\", r"\midrule"])
    lines.extend(" & ".join(row) + r" \\" for row in body)
    lines.extend([r"\bottomrule", r"\end{tabular}"])
    return "\n".join(lines)


def table(name, caption, panels, notes):
    content = [
        "% Generated by build_assets.py from verified CSVs. Requires booktabs.",
        r"\begin{table*}[t]", r"\centering", rf"\caption{{{caption}}}",
        rf"\label{{tab:{name.partition('_')[2].replace('_', '-')}}}",
        r"\footnotesize", r"\setlength{\tabcolsep}{3pt}",
        "\n\par\medskip\n".join(panels),
        r"\par\smallskip", r"\begin{minipage}{0.97\linewidth}\raggedright\footnotesize",
        notes, r"\end{minipage}", r"\end{table*}", "",
    ]
    (OUT / "tables" / f"{name}.tex").write_text("\n".join(content), encoding="ascii")


def tab_datasets():
    source = SRC.csv(260, "dataset_specs")
    lookup = by_key(source, ("dataset",))
    body = []
    for ds in DATASETS:
        row = lookup[ds,]
        body.append([ds, integer(row["N"]), integer(row["d"]),
                     {"raw-IP": "Raw IP", "squared-L2": r"Squared $\ell_2$"}[row["metric"]],
                     integer(row["train_queries"]), integer(row["test_queries"]),
                     integer(row["public_queries_available"]), integer(row["hubs"])])
    table("tab1_datasets", "Datasets and frozen evaluation splits.",
          [panel("lrrlrrrr", ["Dataset", r"$N$", r"$d$", "Metric", "Train", "Test", "Public pool", r"Hubs $H$"], body)],
          r"Training counts refer to the full residual-supervision pool. Test counts refer to the fixed "
          r"physical holdout used for scoring. Public pool denotes the frozen query container. "
          r"The COCO training pool includes additional source groups selected "
          r"outside that holdout. The classical datasets use squared Euclidean distance.")


def tab_main(main):
    body = []
    for ds, k, chosen in main:
        top = max(p["qps"] for p in chosen.values() if p)
        frozen_top = max(p["qps"] for m, p in chosen.items() if p and m in FROZEN_NSG)
        cells = []
        for method in MAIN:
            point = chosen[method]
            if not point:
                cells.append("--")
                continue
            qps = point["qps"]
            result = numeric(qps, 0)
            if method in FROZEN_NSG and qps == frozen_top:
                result = rf"\textbf{{{result}}}"
            if qps == top:
                result = rf"\underline{{{result}}}"
            cells.append(result)
        body.append([ds, str(k), percent(primary(ds, k)*100), *cells])
    table("tab2_main_multimodal", "Throughput at representative multimodal recall targets.",
          [panel("lrr" + "r"*len(MAIN), ["Dataset", r"$K$", "Recall", *MAIN], body)],
          r"Cells report mean QPS at the fastest measured budget reaching the target. "
          r"Bold marks the fastest method on the shared frozen NSG graph. Underlining marks the fastest "
          r"across all methods. Dashes indicate an unreached target. Ours uses single-stage Greedy64. "
          r"Ours and Ours-Route use E257 or E260 timings. The remaining arms use E255 or E256 timings.")


def tab_roargraph(main, overhead):
    source = by_key(SRC.csv(256, "roargraph_overhead"), ("dataset", "method"))
    costs = by_key(SRC.csv(260, "greedy64_update_costs"), ("dataset",))
    qps = {(ds, k): chosen for ds, k, chosen in main}
    body = []
    for ds in MULTIMODAL:
        roar, route = (source[ds, method] for method in ("RoarGraph", "GT10"))
        cost = costs[ds,]
        memory = float(route["plugin_ram_MB"]) + (int(cost["table_payload_bytes"]) + int(cost["table_lookup_ram_bytes"]))/1e6
        pct = memory / float(overhead[ds,]["base_plus_NSG_MB"]) * 100
        qps_ratio = [qps[ds, k][OURS]["qps"]/qps[ds, k]["RoarGraph"]["qps"] for k in (1, 100)]
        body.append([ds, numeric(roar["build_observed_wall_s"], 2),
                     numeric(roar["offline_index_peak_build_rss_MB"]),
                     numeric(roar["index_storage_MB"]), numeric(cost["cached_update_s"], 2),
                     numeric(cost["update_recorded_components_s"], 2), numeric(memory, 2),
                     rf"{pct:.3f}\%", *map(multiplier, qps_ratio)])
    headings = ["Dataset", "Rebuild (s)", "Peak MB", "Graph MB", "Cached (s)", "+Teacher (s)",
                "Plugin MB", "Share", r"$K=1$", r"$K=100$"]
    table("tab3_roargraph_tradeoff", "Full graph reconstruction and frozen-graph plugin update.",
          [panel("lrrrrrrrrr", headings, body)],
          r"Rebuild time, peak build RSS and graph file size are from RoarGraph. Cached update time includes "
          r"event extraction and Greedy64 compilation from frozen teacher packets. The next column adds "
          r"the three recorded teacher search stages. Update stages exclude index loading, ground-truth "
          r"preparation and the original router and graph builds. Plugin RAM includes routing, "
          r"postings and the lookup table. Share uses the frozen base plus NSG payload. "
          r"Last columns report Ours/RoarGraph QPS at Table~\ref{tab:main-multimodal} targets.")


def tab_ablations():
    compiler = by_key(SRC.csv(257, "ablation_compiler_mechanism"), ("dataset", "K", "method"))
    ct = SRC.csv(257, "ablation_compiler_targets")
    record = []
    for ds in ABLATION_DATASETS:
        for method, name in COMPILER_NAMES.items():
            ref = compiler[ds, "100", method]
            qps = [at_recall(ct, ds, k, method, primary(ds, k), "target_recall_pct") for k in (1, 100)]
            record.append([ds, name, integer(ref["training_covered"]), f"{float(ref['training_coverage'])*100:.2f}",
                           numeric(ref["test_duplicate_postings_mean"], 2),
                           integer(ref["test_net_rescued_members"]),
                           *(numeric(row["qps_mean"], 0) if row["status"] == "reached" else "--" for row in qps)])
    gt = SRC.csv(257, "ablation_gate_plugin_targets")
    gate_record = []
    for ds in ABLATION_DATASETS:
        for k in (1, 100):
            target = primary(ds, k)
            # Pure GATE cannot reach the COCO K1 primary threshold on the frozen grid.
            gate = at_recall(gt, ds, k, "GATE", target, "target_recall_pct")
            if gate["status"] != "reached":
                alternatives = [r for r in gt if (r["dataset"], int(r["K"]), r["method"], r["status"]) ==
                                (ds, k, "GATE", "reached") and float(r["target_recall_pct"]) < 100*float(target)]
                gate = max(alternatives, key=lambda r: float(r["target_recall_pct"]))
                target = Decimal(gate["target_recall_pct"]) / 100
            plugins = [at_recall(gt, ds, k, m, target, "target_recall_pct") for m in ("GATE+Greedy32", "GATE+Greedy64")]
            base = float(gate["qps_mean"])
            gate_record.append([ds, str(k), percent(target*100), numeric(base, 0),
                                *(multiplier(float(r["qps_mean"])/base) for r in plugins)])
    panels = [
        panel("llrrrrrr", ["Dataset", "Compiler", r"$F(T)$", r"Cov. (\%)", "Dup./query", "Net rescues",
                           r"QPS ($K=1$)", r"QPS ($K=100$)"], record, "A. Residual compilation"),
        panel("lrrrrr", ["Dataset", r"$K$", "Recall", "GATE QPS", G32, G64], gate_record,
              "B. Completion on GATE routes"),
    ]
    table("tab4_ablations", "Compilation ablations and transfer to GATE routing.", panels,
          r"$F(T)$ counts covered training query--depth--target events. Duplicate postings count the surplus "
          r"over the union of the three routed lists. Duplicates and net rescues refer to held-out $K=100$, "
          r"$L=200$. Panel A uses Table~\ref{tab:main-multimodal} recall targets. Panel B gives speedup "
          r"over GATE at the displayed targets.")


def gate_wins(auto):
    rows = []
    for ds in DATASETS:
        r = [r for r in auto if r["dataset"] == ds]
        assert r
        both = [x for x in r if x["auto_status"] == x["gt10_status"] == "reached"]
        reached = sum(x["auto_status"] == "reached" for x in r)
        gt_reached = sum(x["gt10_status"] == "reached" for x in r)
        wins = sum(float(x["qps_delta_pct_vs_GT10"]) > 0 for x in both)
        stable = sum(float(x["qps_slow_vs_GT10_fast_pct"]) > 0 for x in both)
        rows.append(dict(dataset=ds, wins=wins, stable=stable, both=len(both), total=len(r),
                         reached=reached, gt_reached=gt_reached))
    totals = {k: sum(r[k] for r in rows) for k in rows[0] if k != "dataset"}
    assert totals["total"] == len(auto)
    return {r["dataset"]: r for r in rows}, totals


def tab_overheads(overhead, latency, gates):
    auto = SRC.csv(258, "auto_gated_targets_110")
    tallies, total = gate_wins(auto)
    body, decisions = [], []
    for ds in DATASETS:
        row = overhead[ds,]
        costs = [latency[ds, k] for k in ("1", "100")]
        fields = (*STAGES, "t_total_us")
        latency_cells = ["/".join(numeric(r[col], 1) for r in costs) for col in fields]
        body.append([ds, numeric(row["base_plus_NSG_MB"]), numeric(row["plugin_total_MB"], 2),
                     rf"{float(row['plugin_pct_of_base_plus_NSG']):.3f}\%", *latency_cells])
        g = gates[ds,]
        count = tallies[ds]
        assert int(g["public_reads"]) == 0
        decisions.append([ds, f"{integer(g['fit_queries'])}/{integer(g['cal_queries'])}",
                          rf"{100*float(g['cal_miss_coverage']):.2f}\%",
                          f"{float(g['cal_matched_cost_gain_pp']):+.3f}", g["decision"],
                          f"{count['reached']}/{count['gt_reached']}/{count['total']}",
                          f"{count['wins']}/{count['both']}"])
    panels = [
        panel("lrrrrrrrrr", ["Dataset", "Base+graph", "Plugin", "Share", "Route", "Search", "Lookup",
                             "Score", "Other", "Total"], body, "A. Footprint (MB) and online stages (microseconds per query)"),
        panel("lrrrrrr", ["Dataset", "Fit/calibration", "Cal. coverage", r"$\Delta R_{\mathrm{cal}}$ (pp)",
                          "Decision", "Reached", "Faster"], decisions, "B. Offline activation"),
    ]
    wins, both, all_targets, stable = (total[key] for key in ("wins", "both", "total", "stable"))
    table("tab5_overhead_and_gate", "Online overhead and offline activation across seven datasets.", panels,
          rf"Panel A profiles Mixed64 at $L=200$. Pairs are $K=1/K=100$. "
          rf"Panel B fits Greedy64 on fit rows and decides on disjoint calibration rows before public scoring. "
          rf"Reached gives Auto-Gated/Ours-Route/total. Faster gives QPS wins among common targets. "
          rf"Auto-Gated wins {wins}/{all_targets} of all targets ({100*wins/all_targets:.1f}\%) and "
          rf"{wins}/{both} jointly reached targets. The slower repetition wins against the faster control "
          rf"repetition at {stable} targets.")
    return total


def tab_hnsw():
    source = SRC.csv(259, "hnsw_plugin_targets")
    targets = {}
    for row in source:
        key = (row["dataset"], int(row["K"]), int(row["target_hits"]))
        targets.setdefault(key, {})[HNSW_NAMES.get(row["method"], row["method"])] = row
    total = len(targets)
    wins = {method: 0 for method in (H32, H64)}
    peak = {method: (0, "") for method in (H32, H64)}
    for (ds, k, _), arms in targets.items():
        assert set(arms) == set(HNSW)
        for method in wins:
            r = arms[method]
            assert all(v["status"] == "reached" for v in arms.values())
            wins[method] += (min(float(r[f"qps_r{i}"]) for i in (1, 2)) >
                             max(float(arms[b][f"qps_r{i}"]) for b in ("HNSW", H_ROUTE) for i in (1, 2)))
            ratio = float(r["speedup_vs_HNSW"])
            if ratio > peak[method][0]:
                peak[method] = ratio, f"{ds}, Recall@{k} {percent(100*float(r['target_recall']))}"
    body = []
    for ds in ABLATION_DATASETS:
        for k in (1, 100):
            # E259's representative COCO K1 target is 98%; the other three match E255.
            target = Decimal(".98") if (ds, k) == ("COCO", 1) else primary(ds, k)
            raw_names = ("HNSW", *HNSW_NAMES)
            cells = [at_recall(source, ds, k, m, target) for m in raw_names]
            body.append([ds, str(k), percent(target*100),
                         *[f"{integer(r['efSearch'])} / {numeric(r['qps_mean'], 0)}" for r in cells]])
    panels = [
        panel("lrrrrrr", ["Dataset", r"$K$", "Recall", *HNSW], body, "A. Representative budgets and throughput"),
        panel("lrrl", ["Method", "Robust wins", "Peak speedup", "Peak target"],
              [[name, f"{wins[name]}/{total}", multiplier(peak[name][0]), peak[name][1]] for name in wins],
              "B. All fixed targets"),
    ]
    table("tab6_hnsw_plugin", "Transfer to a frozen HNSW graph.", panels,
          r"Representative cells show efSearch / mean QPS. A robust win requires the slower plugin "
          r"repetition to exceed the faster repetition of both HNSW and HNSW+Route at the same target. "
          r"Peak speedups use the mean QPS of the qualifying native HNSW point.")
    return wins, total, peak


def build():
    (OUT / "figures").mkdir(exist_ok=True)
    (OUT / "tables").mkdir(exist_ok=True)
    pairs = SRC.csv(256, "roargraph_vs_e255_targets")
    fixed = fixed_key(pairs)
    base = study_points(SRC.csv(255, "unified_points"), "E255", MAIN_NAMES, ("NSG", "GATE", "HNSW", O_B32))
    roar = study_points(SRC.csv(256, "roargraph_points"), "E256", {}, ("RoarGraph",))
    source = SRC.csv(260, "greedy64_multimodal_all4")
    ours = [p for exp in ("E257", "E260") for p in study_points(
        [r for r in source if r["timing_source"] == exp], exp, MAIN_NAMES, (O_ROUTE, OURS)
    )]
    merged = base + roar + ours
    main = main_rows(merged, pairs)
    ranges = {}
    for k in (1, 100):
        name = f"fig{1 if k == 1 else 2}_main_multimodal_k{k}"
        ranges[name] = curve_panels(name, merged, [(ds, k) for ds in MULTIMODAL],
                                    tuple(m for m in MAIN if m != O_B32), fixed)
    panels = [(ds, k) for ds in ABLATION_DATASETS for k in (1, 100)]
    gate = study_points(SRC.csv(257, "ablation_gate_plugin_points"), "E257", GATE_NAMES, GATE)
    ranges["fig3_ablation_2x2_gate"] = curve_panels("fig3_ablation_2x2_gate", gate, panels, GATE, fixed, step=True)
    fig_sensitivity()
    latency = by_key([r for r in SRC.csv(258, "stage_latency_breakdown") if r["method"] == "GT10+Mixed64"],
                     ("dataset", "K"))
    gates = by_key(SRC.csv(258, "offline_gate_7datasets"), ("dataset",))
    fig_latency(latency, gates)
    hnsw = study_points(SRC.csv(259, "hnsw_plugin_points"), "E259", HNSW_NAMES, HNSW)
    ranges["fig6_hnsw_plugin"] = curve_panels("fig6_hnsw_plugin", hnsw, panels, HNSW, fixed)
    overhead = by_key(SRC.csv(258, "overhead_7datasets"), ("dataset",))
    tab_datasets()
    tab_main(main)
    tab_roargraph(main, overhead)
    tab_ablations()
    tally = tab_overheads(overhead, latency, gates)
    hnsw_wins, hnsw_n, hnsw_peak = tab_hnsw()
    source_hashes = {str(p.relative_to(REPO)): sha256(p.read_bytes()).hexdigest() for p in SRC.cache}
    assert source_hashes == SRC.hashes
    main_results = [dict(dataset=ds, K=k, target=float(primary(ds, k)), methods=chosen) for ds, k, chosen in main]
    audit = dict(sources=SRC.hashes, recall_windows_percent=ranges, main_targets=main_results,
                 auto_gate=tally, hnsw_wins=hnsw_wins, hnsw_targets=hnsw_n, hnsw_peak=hnsw_peak)
    (E260 / "analysis" / "asset_generation.json").write_text(json.dumps(audit, indent=2, sort_keys=True)+"\n")
    print(f"Generated 6 figures (PDF and 300-dpi PNG) and 6 LaTeX tables from {len(SRC.hashes)} CSVs.")


if __name__ == "__main__":
    build()
