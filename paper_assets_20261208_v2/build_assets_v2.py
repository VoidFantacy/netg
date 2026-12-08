#!/usr/bin/env python3
"""Render the paper assets from the E255–E261 seals without invoking search."""

import csv
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
from statistics import mean
import tempfile

OUT = Path(__file__).resolve().parent
REPO = OUT.parent
EXPERIMENTS = REPO / "entry_method_exploration"
# Keep the plotting cache out of the release and experiment directories.
_MPL_CACHE = tempfile.TemporaryDirectory(prefix="acsg-paper-v2-")
os.environ["MPLCONFIGDIR"] = _MPL_CACHE.name

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np

WEB, LAION, YANDEX, COCO, FLICKR = "WebVid 2.5M", "LAION-2M", "Yandex first10M", "COCO", "Flickr30k"
MULTIMODAL = (WEB, LAION, YANDEX, COCO, FLICKR)
DATASETS = (*MULTIMODAL, "Deep10M", "BIGANN-SIFT10M", "GIST1M")
ABLATION = (WEB, COCO)
HNSW_DATASETS = (WEB, LAION, COCO)
KS = (1, 100)
ON = frozenset((WEB, COCO, FLICKR))
MAIN = ("NSG", "GATE", "HNSW", "RoarGraph", "Ours")
NO_SRC = "Ours w/o SRC"
REFIT_NOTE = ("Ours selects SRC ON/OFF via disjoint 80/20 training calibration and refits Greedy64 "
              "on the full legal training split when enabled, matching RoarGraph's training budget.")
GATE_ARMS = ("NSG", "GATE", "GATE+SRC", NO_SRC, "Ours")
HNSW_ARMS = ("HNSW", "HNSW+Route", "HNSW+Route+SRC")
HNSW_RAW = dict(zip(HNSW_ARMS, ("HNSW", "HNSW+GT10", "HNSW+GT10+Greedy64")))
PRIMARY = {
    WEB: ("84", "75.5"), LAION: ("95", "92"), YANDEX: ("92", "90"),
    COCO: ("99", "97"), FLICKR: ("99.5", "97.5"),
}
COMPILERS = {
    "Freq64": "Freq64", "SingleL176-64": "Single-L176", "Mixed64": "Two-Stage",
    "Greedy64": "Submodular (Greedy64)",
}
STAGES = (
    ("t_route_us", "Route", "#2f6895"),
    ("t_main_search_us", "Graph search", "#a9c7df"),
    ("t_res_lookup_dedup_us", "Lookup / dedup.", "#41786b"),
    ("t_res_score_merge_us", "Score / merge", "#8065a0"),
    ("t_unassigned_us", "Other", "#ccd1d8"),
)
GATE_COLORS = {"ENABLE": "#2d7959", "DISABLE": "#b95a25"}
STYLES = {
    "NSG": ("#636b76", "o", (0, (2, 2))),
    "GATE": ("#805ba2", "P", (0, (4.5, 2))),
    "HNSW": ("#16766b", "D", (0, (4, 1.7, 1, 1.7))),
    "RoarGraph": ("#91581a", "v", (0, (6, 1.7))),
    "Ours": ("#bb293e", "s", "-"),
    NO_SRC: ("#2b65a0", "^", (0, (3, 1.4))),
    "GATE+SRC": ("#91581a", "v", (0, (6, 1.7))),
    "HNSW+Route": ("#2b65a0", "^", (0, (3, 1.4))),
    "HNSW+Route+SRC": ("#bb293e", "s", "-"),
}
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8.0, "pdf.fonttype": 42,
    "axes.titlesize": 8.5, "axes.titleweight": "semibold", "axes.labelsize": 8.0,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.55,
    "axes.edgecolor": "#636b76", "axes.labelcolor": "#1b242f",
    "xtick.labelsize": 7.2, "ytick.labelsize": 7.2, "xtick.color": "#343c44",
    "ytick.color": "#343c44", "legend.fontsize": 7.7, "savefig.facecolor": "white",
    "mathtext.fontset": "dejavusans",
})


class Sources:
    def __init__(self):
        self.roots = {}
        self.seals = {}
        self.hashes = {}
        self.csvs = {}
        for exp in range(255, 262):
            root, = EXPERIMENTS.glob(f"*_e{exp}_*")
            seal = json.loads((root / "seal.json").read_bytes())
            if seal["status"] != f"SEALED_E{exp}":
                raise ValueError(f"Invalid experiment seal: {root}")
            self.roots[exp] = root
            self.seals[exp] = seal
            for rel in sorted(seal["files"]):
                if rel.startswith("analysis/") and rel.endswith(".csv"):
                    payload = self.verify(exp, rel, seal["files"][rel])
                    self.csvs[exp, Path(rel).stem] = list(csv.DictReader(io.StringIO(payload.decode("utf-8"))))

    def verify(self, exp, rel, record):
        path = self.roots[exp] / rel
        if not path.is_file() and rel.startswith("data/") and rel.endswith(".json"):
            path = self.roots[exp] / "configs/paper_sources" / rel.removeprefix("data/")
        payload = path.read_bytes()
        digest = sha256(payload).hexdigest()
        expected = record if isinstance(record, str) else record["sha256"]
        size_ok = isinstance(record, str) or len(payload) == record["bytes"]
        if digest != expected or not size_ok:
            raise ValueError(f"Seal verification failed: {path}")
        self.hashes[path.relative_to(self.roots[exp]).as_posix(), exp] = digest
        return payload

    def csv(self, exp, name):
        return self.csvs[exp, name]

    def sealed(self, exp, rel):
        return self.verify(exp, rel, self.seals[exp]["files"][rel])

    def frozen_laion(self, rel):
        freeze = json.loads(self.sealed(261, "formal_freeze.json"))
        # The freeze stores absolute paths from the original runner.
        expected, = [record for path, record in freeze["files"].items() if path.endswith(f"/{rel}")]
        return self.verify(261, rel, expected)

    def frozen_laion_payload_size(self, rel):
        if (self.roots[261] / rel).is_file():
            return len(self.frozen_laion(rel))
        sizes = self.roots[261] / "configs/paper_sources/router_payload_sizes.json"
        size = json.loads(sizes.read_bytes())[rel]
        freeze = json.loads(self.sealed(261, "formal_freeze.json"))
        expected, = [record for path, record in freeze["files"].items() if path.endswith(f"/{rel}")]
        if size["sha256"] != expected or type(size["bytes"]) is not int or size["bytes"] <= 0:
            raise ValueError(f"Invalid frozen LAION payload size: {rel}")
        self.hashes[rel, 261] = expected
        return size["bytes"]


def index(rows, *fields):
    by = {tuple(row[field] for field in fields): row for row in rows}
    if len(rows) != len(by):
        raise ValueError(f"Duplicate rows for {fields}")
    return by


@dataclass(frozen=True)
class Point:
    budget: int
    hits: int
    recall: float
    qps: float
    reps: tuple[float, float]


def read_point(row, n, budget_field, prefix=""):
    k = int(row["K"])
    budget = int(row[prefix + budget_field])
    recall = float(row[prefix + "recall"])
    hits = int(row.get(prefix + "hits") or round(recall * n * k))
    reps = tuple(float(row[prefix + f"qps_r{i}"]) for i in (1, 2))
    qps = float(row[prefix + "qps_mean"])
    assert k in KS and budget >= k and 0 <= hits <= n * k
    assert math.isclose(recall, hits / (n * k), rel_tol=0, abs_tol=1e-13)
    assert min(reps) > 0 and math.isclose(qps, mean(reps), rel_tol=1e-12)
    if "threads" in row:
        assert (row["cpu"], row["threads"]) == ("15", "1")
    return Point(budget, hits, recall, qps, reps)


def primary(dataset, k):
    return Decimal(PRIMARY[dataset][k == 100]) / 100


def threshold(row, field="target_recall"):
    # E255 writes some decimal percentages through a binary float.
    value = Decimal(row[field]).quantize(Decimal("0.000000001")).normalize()
    return value / 100 if field.endswith("_pct") else value


def as_grid(rows, arm="method", field="target_recall"):
    return index([dict(row, scene_k=int(row["K"]), target=threshold(row, field)) for row in rows],
                 "dataset", "scene_k", "target", arm)


def fastest(points, hits):
    return max((p for p in points if p.hits >= hits), key=lambda p: (p.qps, -p.budget), default=None)


def from_target(row, n, budget_field, prefix=""):
    if row[prefix + "status"] != "reached":
        return None
    point = read_point(row, n, budget_field, prefix)
    assert point.hits >= int(row["target_hits"])
    return point


def append_point(pool, dataset, k, method, point):
    pool.setdefault((dataset, k, method), []).append(point)


class Study:
    def __init__(self, source):
        self.s = source
        self.laion_cost = index(source.csv(261, "laion2m_overhead_and_gate"), "category", "component", "K")
        self.specs = index(source.csv(260, "dataset_specs"), "dataset")
        laion_meta = json.loads(source.frozen_laion("data/data_manifest.json"))
        assert laion_meta["test_train_intersection"] == laion_meta["WebVid_public_intersection"] == 0
        roles = laion_meta["roles"]
        ids = source.frozen_laion_payload_size("models/gt10/ids.i32")
        vectors = source.frozen_laion_payload_size("models/gt10/hard.W.f32")
        micro = source.frozen_laion_payload_size("models/gt10/hard.micro.hnsw")
        self.laion_router_mb = (ids + vectors + micro) / 1e6
        self.specs[LAION,] = {
            "N": laion_meta["N"], "d": laion_meta["d"], "metric": "raw-IP", "hubs": ids // 4,
            "train_queries": roles["calibration"][1],
            "test_queries": roles["test"][1] - roles["test"][0],
            # The LAION text shard is a source shard, rather than a public benchmark query pool.
            "public_queries_available": "",
        }
        assert vectors == ids * int(self.specs[LAION,]["d"])
        self.n = {d: int(self.specs[d,]["test_queries"]) for d in DATASETS}
        self.gates = index(source.csv(258, "offline_gate_7datasets"), "dataset")
        laion_gate = self.laion_cost["offline_gate", "Fit-Greedy64", "100"]
        self.gates[LAION,] = {
            "fit_queries": laion_gate["fit"], "cal_queries": laion_gate["calibration"],
            "cal_miss_coverage": laion_gate["cal_miss_coverage"],
            "cal_matched_cost_gain_pp": 100 * float(laion_gate["cal_latency_delta_recall"]),
            "decision": laion_gate["decision"],
        }
        self.check_gate(laion_gate)
        self.enabled = frozenset(ds for (ds,), row in self.gates.items() if row["decision"] == "ENABLE")
        self.check_refit_training()
        self.auto = as_grid([dict(row, method="auto") for row in source.csv(258, "auto_gated_targets_110")])
        self.e255_targets = as_grid(source.csv(255, "unified_targets"))
        self.e256_targets = as_grid(source.csv(256, "roargraph_vs_e255_targets"))
        self.e261_targets = as_grid(source.csv(261, "laion2m_main_targets"), "arm")
        self.targets = {
            (d, k): sorted(t for ds, kk, t, m in (self.e261_targets if d == LAION else self.e255_targets)
                           if (ds, kk, m) == (d, k, "NSG"))
            for d in DATASETS for k in KS
        }
        self.native = self.read_main_points()
        self.main = self.select_main()
        self.gate_points = self.read_gate_points()
        self.hnsw_points = self.read_hnsw_points()
        self.gate_tally = self.count_gate_outcomes()

    def check_gate(self, laion):
        frozen = json.loads(self.s.sealed(258, "gate_freeze.json"))
        calibration = index(self.s.csv(258, "offline_gate_calibration_points"), "dataset", "arm", "L")
        assert frozen["public_reads"] == 0
        for (ds,), row in self.gates.items():
            expected = "ENABLE" if ds in ON else "DISABLE"
            gain = float(row["cal_matched_cost_gain_pp"])
            assert row["decision"] == expected == ("ENABLE" if gain > 0 else "DISABLE")
            fit, cal = (int(row[field]) for field in ("fit_queries", "cal_queries"))
            assert fit == 4 * (fit + cal) // 5
            if ds == LAION:
                assert laion["selection_inputs"] == "training only"
                assert laion["test_selected_arm"] == "GT10"
                assert expected == self.s.seals[261]["gate_decision"]
                hits = int(laion["cal_fit64_hits"]) - int(laion["cal_control_hits"])
                assert math.isclose(gain, hits / cal)
            else:
                locked = frozen["decisions"][row["dataset_key"]]
                assert row["decision"] == locked["decision"] and int(row["public_reads"]) == 0
                good = calibration[ds, "FitGreedy64", "200"]
                feasible = [record for (d, a, _), record in calibration.items()
                            if d == ds and a == "GT10" and float(record["us"]) <= float(good["us"])]
                control = max(feasible, key=lambda record: int(record["L"]))
                assert int(control["L"]) == int(row["cal_matched_L"])
                assert int(good["hits"]) - int(control["hits"]) == int(row["cal_matched_cost_gain_hits"])
                assert math.isclose(gain, int(row["cal_matched_cost_gain_hits"]) / cal, abs_tol=1e-13)

    def check_refit_training(self):
        compiler = {
            exp: index(self.s.csv(exp, name), "dataset", "K", "method")
            for exp, name in ((257, "ablation_compiler_mechanism"), (260, "compiler_mechanism"))
        }
        for ds in self.enabled:
            spec = self.specs[ds,]
            roar = json.loads(self.s.sealed(256, f"data/{spec['dataset_key']}/build_inputs.json"))
            exp = 257 if ds in ABLATION else 260
            refit = compiler[exp][ds, "100", "Greedy64"]
            assert int(refit["training_queries"]) == int(spec["train_queries"]) == roar["train_queries"]
            assert roar["exact_eval_train_overlap"] == 0

    def read_main_points(self):
        points = {}
        for exp, file, field, arm, methods in (
            (255, "unified_points", "param_L_or_ef", "method", ("NSG", "GATE", "HNSW", "GT10")),
            (256, "roargraph_points", "param_L", "method", ("RoarGraph",)),
            (260, "greedy64_multimodal_all4", "L", "method", ("Greedy64",)),
            (261, "laion2m_main_points", "parameter", "arm", (*MAIN[:-1], "GT10", "Greedy64",
                "Freq64", "GATE+Greedy64", "HNSW+GT10", "HNSW+GT10+Greedy64")),
        ):
            for row in self.s.csv(exp, file):
                method = row[arm]
                if method not in methods or row.get("sweep", "main") != "main":
                    continue
                ds, k = row["dataset"], int(row["K"])
                if exp == 260:
                    assert (row["queries"], row["timing_source"]) == (
                        str(self.n[ds]), "E257" if ds in ABLATION else "E260")
                append_point(points, ds, k, method, read_point(row, self.n[ds], field))
        for ds in self.enabled:
            for k in KS:
                refit = [p.budget for p in points[ds, k, "Greedy64"]]
                route = [p.budget for p in points[ds, k, "GT10"]]
                assert sorted(refit) == sorted(route), (ds, k, refit, route)
        return points

    def select_main(self):
        out = {}
        for (ds, k), targets in self.targets.items():
            for t in targets:
                for method in (MAIN if ds in MULTIMODAL else ("NSG", "GATE", "HNSW", "Ours")):
                    arm = "GT10" if method == "Ours" else method
                    if ds == LAION:
                        row = self.e261_targets[ds, k, t, arm]
                        expect = from_target(row, self.n[ds], "parameter")
                    elif method == "Ours" and ds in self.enabled:
                        row = self.e255_targets[ds, k, t, arm]
                        out[ds, k, t, method] = fastest(self.native[ds, k, "Greedy64"], int(row["target_hits"]))
                        continue
                    else:
                        grid = self.e256_targets if method == "RoarGraph" else self.e255_targets
                        row = grid[ds, k, t, arm]
                        expect = from_target(row, self.n[ds], "param_L_or_ef")
                    actual = fastest(self.native[ds, k, arm], int(row["target_hits"]))
                    assert actual == expect, (ds, k, t, arm, actual, expect)
                    out[ds, k, t, method] = actual
        return out

    def read_gate_points(self):
        arms = {"NSG": "NSG", "GATE": "GATE", "GATE+Greedy64": "GATE+SRC", "GT10": NO_SRC,
                "GT10+Greedy64": "Ours"}
        grid = as_grid(self.s.csv(257, "ablation_gate_plugin_targets"), field="target_recall_pct")
        points = {}
        for row in self.s.csv(257, "ablation_gate_plugin_points"):
            if row["method"] in arms:
                ds, k = row["dataset"], int(row["K"])
                append_point(points, ds, k, row["method"], read_point(row, self.n[ds], "L"))

        chosen = {}
        for ds in ABLATION:
            for k in KS:
                for t in self.targets[ds, k]:
                    for arm, label in arms.items():
                        row = grid[ds, k, t, arm]
                        hit = int(row["target_hits"])
                        actual = fastest(points[ds, k, arm], hit)
                        assert actual == from_target(row, self.n[ds], "L")
                        chosen[ds, k, t, label] = actual
        return chosen

    def read_hnsw_points(self):
        points = {}
        grid = as_grid(self.s.csv(259, "hnsw_plugin_targets"))
        for row in self.s.csv(259, "hnsw_plugin_points"):
            if row["method"] in HNSW_RAW.values():
                ds, k = row["dataset"], int(row["K"])
                append_point(points, ds, k, row["method"], read_point(row, self.n[ds], "efSearch"))
        chosen = {}
        for ds in HNSW_DATASETS:
            for k in KS:
                for t in self.targets[ds, k]:
                    for label, arm in HNSW_RAW.items():
                        is_laion = ds == LAION
                        row = (self.e261_targets if is_laion else grid)[ds, k, t, arm]
                        traced = from_target(row, self.n[ds], "parameter" if is_laion else "efSearch")
                        actual = fastest((self.native if is_laion else points)[ds, k, arm], int(row["target_hits"]))
                        assert actual == traced
                        chosen[ds, k, t, label] = actual
        self.hnsw_curves = {
            (ds, k, label): (self.native if ds == LAION else points)[ds, k, arm]
            for ds in HNSW_DATASETS for k in KS for label, arm in HNSW_RAW.items()
        }
        return chosen

    def count_gate_outcomes(self):
        tally = {}
        for ds in DATASETS:
            counts = dict(total=0, selected=0, route=0, common=0, wins=0, ties=0, losses=0, robust=0)
            for k in KS:
                for t in self.targets[ds, k]:
                    if ds == LAION:
                        route = from_target(self.e261_targets[ds, k, t, "GT10"], self.n[ds], "parameter")
                        auto = route
                    else:
                        row = self.auto[ds, k, t, "auto"]
                        assert row["decision"] == self.gates[ds,]["decision"]
                        route = from_target(row, self.n[ds], "L", "gt10_")
                        auto = from_target(row, self.n[ds], "L", "auto_")
                        if ds in self.enabled:
                            assert row["selected_arm"] == "GT10+Greedy64 (80% fit)" and row["timing_source"] == "E258"
                    if ds not in self.enabled:
                        assert auto == route == self.main[ds, k, t, "Ours"]
                    counts["total"] += 1
                    counts["selected"] += auto is not None
                    counts["route"] += route is not None
                    if auto and route:
                        counts["common"] += 1
                        counts["wins"] += auto.qps > route.qps
                        counts["ties"] += auto.qps == route.qps
                        counts["losses"] += auto.qps < route.qps
                        counts["robust"] += min(auto.reps) > max(route.reps)
            tally[ds] = counts
        assert sum(v["total"] for ds, v in tally.items() if ds != LAION) == len(self.auto)
        return tally

    def latency(self):
        profiles = index([r for r in self.s.csv(258, "stage_latency_breakdown")
                          if r["method"] == "GT10+Mixed64"], "dataset", "K")
        timings = {}
        laion_fields = ("Route_us", "Main_Search_us", "Lookup_Dedup_us", "Score_Merge_us", "other_us")
        for ds in DATASETS:
            for k in KS:
                if ds == LAION:
                    row = self.laion_cost["L200_microseconds", "Greedy64", str(k)]
                    assert row["packet_parity"] == "True"
                    values = [float(row[key]) for key in (*laion_fields, "instrumented_total_us")]
                else:
                    row = profiles[ds, str(k)]
                    assert (row["cpu"], row["threads"]) == ("15", "1")
                    values = [float(row[key]) for key in (*(key for key, _, _ in STAGES), "t_total_us")]
                assert row["L"] == "200" and min(values) >= 0
                assert math.isclose(sum(values[:-1]), values[-1], abs_tol=1e-8)
                timings[ds, k] = values
        return timings

    def memory(self):
        routes = index([r for r in self.s.csv(255, "index_overhead") if r["method"] == "GT10"], "dataset")
        costs = index(self.s.csv(260, "greedy64_update_costs"), "dataset")
        result = {}
        for ds in DATASETS:
            if ds == LAION:
                # NSG's serialized bytes include its base and graph. Frozen profile/graph
                # payload sizes are used for the resident routing estimate.
                base = int(self.laion_cost["build", "nsg", ""]["index_bytes"]) / 1e6
                route = self.laion_router_mb
            else:
                base = float(routes[ds,]["index_ram_MB"])
                route = float(routes[ds,]["plugin_ram_MB"])
            residual = 0.0
            if ds in self.enabled:
                r = costs[ds,]
                # Fit-only and full tables share the same fixed-capacity in-memory layout.
                residual = (int(r["table_payload_bytes"]) + int(r["table_lookup_ram_bytes"])) / 1e6
                assert int(r["table_payload_bytes"]) == int(self.specs[ds,]["hubs"]) * (4 * 64 + 1)
            result[ds] = base, route, residual
        return result


def figure_save(fig, stem):
    fig.savefig(OUT / "figures" / f"{stem}.pdf",
                metadata={"Creator": "build_assets_v2.py", "CreationDate": None})
    fig.savefig(OUT / "figures" / f"{stem}.png", dpi=300)
    plt.close(fig)


def qps_tick(value, _):
    return f"{value / 1000:g}k" if value >= 1000 else f"{value:g}"


def style_line(method):
    color, marker, dash = STYLES[method]
    focus = method in ("Ours", "HNSW+Route+SRC")
    return dict(color=color, marker=marker, linestyle=dash, linewidth=1.95 if focus else 1.18,
                markersize=3.4 if focus else 3.0, markerfacecolor=color if focus else "white",
                markeredgewidth=.65, zorder=5 if focus else 3)


def legend(fig, methods):
    handles = [Line2D([], [], label=m, **style_line(m)) for m in methods]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(.5, .992),
               ncol=len(methods), frameon=False, handlelength=2.55, columnspacing=1.25)


def frontier(points):
    best, keep, fastest_qps = {}, [], 0
    for p in points:
        if p is not None:
            best[p.recall] = max(p.qps, best.get(p.recall, 0))
    for recall, qps in sorted(best.items(), reverse=True):
        if qps > fastest_qps:
            keep.append((100 * recall, qps))
            fastest_qps = qps
    return np.array(keep[::-1])


def plot_panel(ax, curves, methods, limits, title, k, ylabel, compact=False):
    lo, hi = limits
    y_extent = []
    for method, points in zip(methods, curves):
        xy = frontier(points)
        assert len(xy) > 1, (title, k, method)
        x, y = xy.T
        shown = (lo <= x) & (x <= hi)
        y_extent.extend(y[shown])
        for edge in (lo, hi):
            if x[0] <= edge <= x[-1]:
                y_extent.append(np.interp(edge, x, y))
        assert x[0] <= hi and x[-1] >= lo, (title, k, method, x)
        marks = np.flatnonzero(shown).tolist()
        ax.plot(x, y, markevery=marks[::max(1, math.ceil(len(marks) / 13))],
                **style_line(method))
    bottom, top = min(y_extent), max(y_extent)
    pad = 0.10 * (top - bottom)
    ax.set(xlim=limits, ylim=(max(0, bottom - pad), top + pad), xlabel=f"Recall@{k} (%)")
    ax.set_title(title, loc="left", pad=5, fontsize=7.4 if compact else 8.5)
    if ylabel:
        ax.set_ylabel("Queries per second")
    ax.xaxis.set_major_locator(MaxNLocator(nbins=4 if compact else 5))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
    ax.yaxis.set_major_formatter(FuncFormatter(qps_tick))
    grid(ax)


def grid(ax, axis="y"):
    ax.grid(axis=axis, color="#dbe2e9", linewidth=.55)
    ax.set_axisbelow(True)
    ax.tick_params(length=2.8, pad=2.3)


def recall_window(targets, ds):
    # Use the frozen E255 bands. LAION's wider sweep contributes its upper eight targets.
    display = targets[-8:] if ds == LAION else targets
    lo, hi = (float(t * 100) for t in (display[0], display[-1]))
    padding = (hi - lo) * .05
    return lo - padding, min(100.04, hi + padding)


def main_figures(study):
    for k in KS:
        ordinal = 1 if k == 1 else 2
        for count in (4, 5):
            wide = count == 5
            fig = plt.figure(figsize=(7.15, 4.35 if wide else 4.25))
            if wide:
                spec = fig.add_gridspec(2, 12, left=.09, right=.977, top=.867, bottom=.114,
                                       wspace=1.03, hspace=.55)
                places = [(0, 0), (0, 4), (0, 8), (1, 2), (1, 6)]
                axes = [fig.add_subplot(spec[r, c:c + 4]) for r, c in places]
            else:
                spec = fig.add_gridspec(2, 2, left=.105, right=.975, top=.867, bottom=.114,
                                       wspace=.25, hspace=.53)
                axes = [fig.add_subplot(cell) for cell in spec]
            for i, (ax, ds) in enumerate(zip(axes, MULTIMODAL)):
                targets = study.targets[ds, k]
                enabled = ds in study.enabled
                curves = [study.native[ds, k, "Greedy64"] if m == "Ours" and enabled
                          else [study.main[ds, k, t, m] for t in targets] for m in MAIN]
                title = f"{ds} (SRC: {'ON' if enabled else 'OFF'})"
                plot_panel(ax, curves, MAIN, recall_window(targets, ds), title, k,
                           ylabel=i in ((0, 3) if wide else (0, 2)), compact=wide)
            legend(fig, MAIN)
            suffix = "b" if wide else ""
            figure_save(fig, f"fig{ordinal}{suffix}_main_{count}datasets_k{k}")


def ablation_figure(study):
    fig, axes = plt.subplots(2, 2, figsize=(7.15, 4.25))
    fig.subplots_adjust(left=.105, right=.975, top=.867, bottom=.114, wspace=.25, hspace=.53)
    for row, ds in enumerate(ABLATION):
        for col, k in enumerate(KS):
            targets = study.targets[ds, k]
            curves = [[study.gate_points[ds, k, t, m] for t in targets] for m in GATE_ARMS]
            plot_panel(axes[row, col], curves, GATE_ARMS, recall_window(targets, ds), ds, k, col == 0)
    legend(fig, GATE_ARMS)
    figure_save(fig, "fig3_ablation_2x2_gate")


def sensitivity_figure(study):
    fig, axes = plt.subplots(2, 2, figsize=(7.15, 4.35), sharey="row")
    fig.subplots_adjust(left=.105, right=.975, top=.851, bottom=.115, wspace=.23, hspace=.53)
    colors = {1: "#2b65a0", 100: "#bb293e"}
    for col, (axis, field, label) in enumerate((
        ("B", "B", r"Capacity per hub $B$"),
        ("Ntrain", "train_queries", r"Training queries $N_{\mathrm{train}}$"),
    )):
        rows = study.s.csv(258, f"sensitivity_{axis}_targets")
        # Verify the plotted values against the measured grid.
        raw = study.s.csv(258, f"sensitivity_{axis}_points")
        for i, ds in enumerate(ABLATION):
            ax = axes[i, col]
            for k in KS:
                t = primary(ds, k)
                kept = sorted((r for r in rows if r["dataset"] == ds and int(r["K"]) == k
                               and threshold(r, "target_recall_pct") == t),
                              key=lambda r: int(r[field]))
                xs = [int(r[field]) for r in kept]
                ys = []
                for value, target in zip(xs, kept):
                    pool = [read_point(r, study.n[ds], "L") for r in raw if r["dataset"] == ds
                            and int(r["K"]) == k and int(r[field]) == value]
                    point = from_target(target, study.n[ds], "L")
                    assert point == fastest(pool, int(target["target_hits"]))
                    ys.append(point.qps if point else np.nan)
                assert xs == ([0, 8, 16, 32, 48, 64, 96, 128] if not col
                              else [2000, 4000, 8000, 16000, int(study.specs[ds,]["train_queries"])])
                ax.plot(xs, ys, color=colors[k], marker="o" if k == 1 else "s",
                        linewidth=1.6, markersize=4)
            if col:
                ax.set_xscale("log", base=2)
                ax.set_xticks(xs, [f"{v / 1000:g}k" for v in xs[:-1]] + ["Full"])
                ax.minorticks_off()
            else:
                ax.set_xticks(xs)
                ax.set_ylabel("Queries per second")
            ax.set_xlabel(label)
            thresholds = " / ".join(f"{float(primary(ds, k) * 100):g}%" for k in KS)
            ax.set_title(f"{ds} ({thresholds})", loc="left", pad=5)
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
            ax.yaxis.set_major_formatter(FuncFormatter(qps_tick))
            ax.margins(x=.065, y=.22)
            grid(ax)
    fig.legend(handles=[Line2D([], [], c=colors[k], marker="o" if k == 1 else "s",
                               label=f"K = {k}") for k in KS],
               loc="upper center", bbox_to_anchor=(.5, .985), ncol=2, frameon=False)
    figure_save(fig, "fig4_sensitivity_B_Ntrain")


def system_figure(study, timings):
    fig, (lat, cal) = plt.subplots(1, 2, figsize=(7.15, 3.48), sharey=True,
                                   gridspec_kw={"width_ratios": (1.13, 1)})
    fig.subplots_adjust(left=.196, right=.974, top=.79, bottom=.169, wspace=.28)
    y = np.arange(len(DATASETS))
    left = np.zeros(len(DATASETS))
    for i, (_, name, color) in enumerate(STAGES):
        width = np.array([timings[ds, 100][i] for ds in DATASETS])
        lat.barh(y, width, left=left, height=.63, color=color, label=name)
        left += width
    lat.set_yticks(y, [ds + ("*" if ds == LAION else "") for ds in DATASETS])
    lat.invert_yaxis()
    lat.set_xlabel(r"Time per query ($\mu$s)")
    lat.set_title(r"Profiled latency at $L=200$, $K=100$", loc="left", pad=7)
    gains = [float(study.gates[ds,]["cal_matched_cost_gain_pp"]) for ds in DATASETS]
    colors = [GATE_COLORS[study.gates[ds,]["decision"]] for ds in DATASETS]
    cal.barh(y, gains, height=.63, color=colors)
    cal.axvline(0, color="#58616a", lw=.65)
    cal.scatter(gains, y, c=colors, s=8, linewidths=0, zorder=3)
    cal.set_title("Offline SRC switch", loc="left", pad=7)
    cal.set_xlabel(r"Matched-cost $\Delta R_{\mathrm{cal}}$ (pp)")
    cal.set_xlim(min(gains) - .60, max(gains) + .53)
    for i, (gain, color) in enumerate(zip(gains, colors)):
        dx = 3 if gain > 0 else -3
        cal.annotate(f"{gain:+.3f}", (gain, i), xytext=(dx, 0), textcoords="offset points",
                     ha="left" if dx > 0 else "right", va="center", fontsize=7.0, color=color)
    for pane in (lat, cal):
        pane.xaxis.set_major_locator(MaxNLocator(nbins=5))
        grid(pane, "x")
        pane.tick_params(axis="y", length=0)
    fig.legend(handles=[Patch(facecolor=color, label=name) for _, name, color in STAGES] +
                        [Patch(facecolor=color, label=name) for name, color in GATE_COLORS.items()],
               loc="upper center", bbox_to_anchor=(.5, .988), ncol=4,
               frameon=False, handlelength=1.25, columnspacing=1.22)
    fig.text(.196, .025, "Profiles use Two-Stage, with Greedy64 for LAION-2M (*).",
             fontsize=7.0, color="#323d49")
    figure_save(fig, "fig5_latency_and_gate_8datasets")


def hnsw_figure(study):
    fig, axes = plt.subplots(3, 2, figsize=(7.15, 5.7))
    fig.subplots_adjust(left=.105, right=.975, top=.90, bottom=.09, wspace=.25, hspace=.56)
    for row, ds in enumerate(HNSW_DATASETS):
        for col, k in enumerate(KS):
            curves = [study.hnsw_curves[ds, k, m] for m in HNSW_ARMS]
            plot_panel(axes[row, col], curves, HNSW_ARMS, recall_window(study.targets[ds, k], ds),
                       ds, k, col == 0)
    legend(fig, HNSW_ARMS)
    figure_save(fig, "fig6_hnsw_plugin_3datasets")


def numeric(value, decimals=1):
    return f"{float(value):,.{decimals}f}"


def count(value):
    return f"{int(value):,}"


def percent(fraction):
    return f"{float(fraction * 100):g}\\%"


def multiplier(value):
    return rf"${value:.2f}\times$"


def qps(point):
    return numeric(point.qps, 0) if point else "--"


def panel(headers, rows, title=None, columns=None):
    columns = columns or "l" + "r" * (len(headers) - 1)
    assert len(columns) == len(headers) and all(len(row) == len(headers) for row in rows)
    lines = [rf"\textbf{{{title}}}\par\smallskip"] if title else []
    lines.extend([rf"\begin{{tabular}}{{@{{}}{columns}@{{}}}}", r"\toprule",
                  " & ".join(headers) + r" \\", r"\midrule"])
    lines += [" & ".join(row) + r" \\" for row in rows]
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def table(name, caption, panels, notes):
    label = name.partition("_")[2].replace("_", "-")
    lines = [
        "% Generated by build_assets_v2.py. Requires booktabs.",
        r"\begin{table*}[t]", r"\centering", rf"\caption{{{caption}}}", rf"\label{{tab:{label}}}",
        r"\footnotesize", r"\setlength{\tabcolsep}{4pt}", "\n\\par\\medskip\n".join(panels),
        r"\par\smallskip", r"\begin{minipage}{0.97\linewidth}\raggedright\footnotesize",
        notes, r"\end{minipage}", r"\end{table*}", "",
    ]
    (OUT / "tables" / f"{name}.tex").write_text("\n".join(lines), encoding="ascii")


def tab_datasets(study):
    body = []
    for ds in DATASETS:
        row = study.specs[ds,]
        metric = {"raw-IP": "Raw IP", "squared-L2": r"Squared $\ell_2$"}[row["metric"]]
        public = count(row["public_queries_available"]) if row["public_queries_available"] else "--"
        body.append([ds, count(row["N"]), count(row["d"]), metric, count(row["train_queries"]),
                     count(row["test_queries"]), public, count(row["hubs"])])
    table("tab1_datasets", "Datasets and frozen query splits.",
          [panel(["Dataset", r"$N$", r"$d$", "Metric", "Train", "Test", "Public pool", r"Hubs $H$"],
                 body, columns="lrrlrrrr")],
          "Train denotes the full residual-supervision pool. The switch uses the study-specific split in "
          r"Table~\ref{tab:overhead-and-gate}. LAION-2M uses official LAION-400M image embeddings and "
          "a separate text shard for the training and test splits.")


def tab_main(study):
    body = []
    for ds in MULTIMODAL:
        for k in KS:
            t = primary(ds, k)
            points = {m: study.main[ds, k, t, m] for m in MAIN}
            overall = max(p.qps for p in points.values() if p)
            frozen = max(p.qps for m, p in points.items() if p and m in ("NSG", "GATE", "Ours"))
            cells = []
            for method, point in points.items():
                cell = qps(point)
                if point and point.qps == frozen and method in ("NSG", "GATE", "Ours"):
                    cell = rf"\textbf{{{cell}}}"
                if point and point.qps == overall:
                    cell = rf"\underline{{{cell}}}"
                cells.append(cell)
            body.append([ds, str(k), percent(t), *cells, "ON" if ds in study.enabled else "OFF"])
    laion_rows = [[study.main[LAION, k, t, m] for m in MAIN] for k in KS for t in study.targets[LAION, k]]
    laion_wins = sum(ours is not None and all(p is None or ours.qps > p.qps for p in baselines)
                     for *baselines, ours in laion_rows)
    table("tab2_main_multimodal", "Multimodal throughput at fixed recall targets.",
          [panel(["Dataset", r"$K$", "Recall", *MAIN, "SRC"], body)],
          "Cells give mean QPS at the fastest measured budget reaching the specified recall. Bold marks "
          "the fastest method on the shared frozen NSG graph. Underlining marks the fastest across all "
          f"five methods. A dash indicates an unreached target. {REFIT_NOTE} "
          f"On LAION-2M, Ours leads the five methods at {laion_wins}/{len(laion_rows)} frozen targets.")


def tab_tradeoff(study, memory):
    rebuild = index([r for r in study.s.csv(256, "roargraph_overhead") if r["method"] == "RoarGraph"], "dataset")
    updates = index(study.s.csv(260, "greedy64_update_costs"), "dataset")
    body = []
    for ds in MULTIMODAL:
        base, route, residual = memory[ds]
        gate = study.gates[ds,]
        fit = "--"
        if ds in study.enabled:
            fit = numeric(float(gate["fit_teacher_seconds"]) + float(gate["table_compile_seconds"]), 2)
        if ds == LAION:
            rg = study.laion_cost["build", "roar", ""]
            costs = [float(rg["wall_s"]), int(rg["peak_RSS_bytes"]) / 1e6, int(rg["index_bytes"]) / 1e6]
            ref = study.laion_cost["plugin_update", "Greedy64", ""]
            cached = float(ref["events_materialization_s"]) + float(ref["wall_s"])
            full = float(ref["teacher_events_compiler_s"])
        else:
            rg, ref = rebuild[ds,], updates[ds,]
            costs = [rg["build_observed_wall_s"], rg["offline_index_peak_build_rss_MB"], rg["index_storage_MB"]]
            cached, full = float(ref["cached_update_s"]), float(ref["update_recorded_components_s"])
        ratios = []
        for k in KS:
            t = primary(ds, k)
            ours, roar = (study.main[ds, k, t, m] for m in ("Ours", "RoarGraph"))
            ratios.append(multiplier(ours.qps / roar.qps) if ours and roar else "--")
        body.append([ds, numeric(costs[0], 2), numeric(costs[1], 0), numeric(costs[2]), fit,
                     f"{cached:.2f} / {full:.2f}", numeric(route + residual, 2), *ratios])
    table("tab3_roargraph_tradeoff", "RoarGraph reconstruction and frozen-graph plugin updates.",
          [panel(["Dataset", "Rebuild (s)", "Peak MB", "Graph MB", "Switch fit (s)",
                  "Full SRC (s)", "Plugin MB", r"$K=1$", r"$K=100$"], body)],
          r"Switch fit gives teacher search and compilation time for the 80/20 diagnostic on enabled datasets. "
          r"Full SRC gives cached / teacher-inclusive costs for the deployed Greedy64 refit on ON datasets "
          r"and a full-training reference on OFF datasets. "
          r"For LAION-2M, the cached value is the sum of event preparation and compiler wall time. "
          r"Update costs assume a frozen graph and router. Plugin MB is the deployed routing and SRC "
          r"payload. The last columns give Ours/RoarGraph QPS at Table~\ref{tab:main-multimodal} targets.")


def tab_ablations(study):
    s = study.s
    old = index(s.csv(257, "ablation_compiler_mechanism"), "dataset", "K", "method")
    old_t = as_grid(s.csv(257, "ablation_compiler_targets"), field="target_recall_pct")
    laion = index([r for r in s.csv(261, "laion2m_compiler_mechanism") if r["test_L"] == "200"], "arm")
    per_query = s.csv(261, "laion2m_compiler_per_query")
    comp, cross, modules = [], [], []
    for ds in (WEB, COCO, LAION):
        for arm, label in COMPILERS.items():
            if ds == LAION:
                if arm not in ("Freq64", "Greedy64"):
                    continue
                r = laion[arm,]
                dup = [int(p["duplicate_postings"]) for p in per_query if (p["split"], p["arm"]) == ("test", arm)]
                assert len(dup) == study.n[ds] and math.isclose(mean(dup), float(r["test_duplicate_per_query"]))
                stats = (r["F_T"], float(r["train_coverage"]), mean(dup), r["test_net_rescue"])
                cells = [from_target(study.e261_targets[ds, k, primary(ds, k), arm], study.n[ds], "parameter")
                         for k in KS]
            else:
                r = old[ds, "100", arm]
                stats = (r["training_covered"], float(r["training_coverage"]), r["test_duplicate_postings_mean"],
                         r["test_net_rescued_members"])
                cells = [from_target(old_t[ds, k, primary(ds, k), arm], study.n[ds], "L") for k in KS]
            covered, coverage, duplicate, rescues = stats
            comp.append([ds, label, count(covered), numeric(coverage * 100, 2), numeric(duplicate, 2),
                         count(rescues), *map(qps, cells)])
        for k in KS:
            t = Decimal(".985") if (ds, k) == (COCO, 1) else primary(ds, k)
            if ds == LAION:
                gate, src = (from_target(study.e261_targets[ds, k, t, m], study.n[ds], "parameter")
                             for m in ("GATE", "GATE+Greedy64"))
            else:
                gate, src = (study.gate_points[ds, k, t, m] for m in ("GATE", "GATE+SRC"))
            cross.append([ds, str(k), percent(t), qps(gate), qps(src), multiplier(src.qps / gate.qps)])
    refit_routes = {}
    for row in s.csv(260, "greedy64_multimodal_all4"):
        ds, k = row["dataset"], int(row["K"])
        if ds in study.enabled and row["method"] == "GT10":
            append_point(refit_routes, ds, k, "GT10", read_point(row, study.n[ds], "L"))
    for ds in MULTIMODAL:
        if ds not in study.enabled:
            continue
        for k in KS:
            t = primary(ds, k)
            refit = study.main[ds, k, t, "Ours"]
            target = study.e255_targets[ds, k, t, "GT10"]
            route = fastest(refit_routes[ds, k, "GT10"], int(target["target_hits"]))
            modules.append([ds, str(k), percent(t), qps(route), qps(refit),
                            multiplier(refit.qps / route.qps) if refit and route else "--"])
    table("tab4_ablations", "Residual compilation, transfer across routers, and the SRC contribution.", [
        panel(["Dataset", "Compiler", r"$F(T)$", r"Cov. (\%)", "Dup./query", "Net rescues",
               r"QPS $K=1$", r"QPS $K=100$"], comp, "A. Full-training compiler ablation", "llrrrrrr"),
        panel(["Dataset", r"$K$", "Recall", "GATE", "GATE+SRC", "QPS ratio"], cross,
              "B. Completion on GATE routes"),
        panel(["Dataset", r"$K$", "Recall", NO_SRC, "Ours", "QPS ratio"], modules,
              "C. Effect of enabling SRC"),
    ], r"$F(T)$ counts covered training query--depth--target events. Duplicates and net rescues use "
       r"held-out $K=100$, $L=200$. LAION-2M has sealed Freq64 and Greedy64 compiler comparisons. "
       r"Panel B uses route-specific Greedy64. Panel C compares full-training Greedy64 with its paired "
       r"routing control. QPS ratios use the fastest measured budgets reaching each target.")


def tab_system(study, timings, memory):
    stage, gates = [], []
    total = {key: sum(v[key] for v in study.gate_tally.values()) for key in study.gate_tally[WEB]}
    for ds in DATASETS:
        base, route, residual = memory[ds]
        footprint = [numeric(base), numeric(route + residual, 2), f"{100 * (route + residual) / base:.3f}\\%"]
        times = ["/".join(numeric(timings[ds, k][i], 1) for k in KS) for i in range(len(STAGES) + 1)]
        stage.append([ds, *footprint, *times])
        r, a = study.gates[ds,], study.gate_tally[ds]
        gates.append([ds, f"{count(r['fit_queries'])}/{count(r['cal_queries'])}",
                      f"{float(r['cal_matched_cost_gain_pp']):+.3f}", r["decision"],
                      f"{a['selected']}/{a['route']}/{a['total']}",
                      f"{a['wins']}/{a['common']}", f"{a['wins']}/{a['total']}"])
    gates.append(["All datasets", "--", "--", "--",
                  f"{total['selected']}/{total['route']}/{total['total']}",
                  f"{total['wins']}/{total['common']}", f"{total['wins']}/{total['total']}"])
    table("tab5_overhead_and_gate", "System footprint, profiled latency, and offline SRC activation.", [
        panel(["Dataset", "Base+NSG", "Plugin", "Share", "Route", "Search", "Lookup", "Score", "Other", "Total"],
              stage, "A. Deployment payload (MB) and reference latency"),
        panel(["Dataset", "Fit / cal.", r"$\Delta R_{\mathrm{cal}}$ (pp)", "Decision",
               "Reached", "Wins / joint", "Wins / all"], gates, "B. Offline switch and fixed-target outcomes"),
    ], rf"Latencies are $K=1/100$ pairs in $\mu$s/query at $L=200$. Profiling uses Two-Stage for "
       rf"the E258 datasets and Greedy64 for LAION-2M. The switch fits on training rows and enables SRC "
       rf"when its complete-latency-matched calibration gain is positive. Reached gives selected / "
       rf"routing control / all targets. The switch wins {100 * total['wins'] / total['total']:.1f}\% "
       rf"of all targets. Of the joint targets, {total['wins']} are faster, "
       rf"{total['ties']} tie, and {total['losses']} are slower. At {total['robust']} targets the "
       rf"slower selected repetition beats the faster routing repetition.")
    return total


def tab_hnsw(study):
    body, counts = [], []
    for ds in HNSW_DATASETS:
        targets = [(k, t) for k in KS for t in study.targets[ds, k]]
        observed = [[study.hnsw_points[ds, k, t, m] for m in HNSW_ARMS] for k, t in targets]
        assert all(all(triple) for triple in observed)
        for k in KS:
            t = Decimal(".98") if (ds, k) == (COCO, 1) else primary(ds, k)
            ps = [study.hnsw_points[ds, k, t, m] for m in HNSW_ARMS]
            body.append([ds, str(k), percent(t), *(f"{count(p.budget)} / {qps(p)}" for p in ps)])
        native = sum(s.qps > n.qps for n, _, s in observed)
        route = sum(s.qps > r.qps for _, r, s in observed)
        robust = sum(min(s.reps) > max(*n.reps, *r.reps) for n, r, s in observed)
        counts.append([ds, count(len(observed)), count(native), count(route), count(robust)])
    table("tab6_hnsw_plugin", "Routing and residual completion on frozen HNSW graphs.", [
        panel(["Dataset", r"$K$", "Recall", *HNSW_ARMS], body, "A. Representative budgets and throughput"),
        panel(["Dataset", "Targets", "Wins vs. HNSW", "Wins vs. +Route", "Robust vs. both"],
              counts, "B. HNSW+Route+SRC across all fixed targets"),
    ], r"Panel A reports efSearch / mean QPS. SRC uses a Greedy64 table compiled from HNSW teacher "
       r"omissions. Panel B counts strict mean QPS wins. A robust win requires the slower plugin "
       r"repetition to exceed the faster repetitions of both controls. The HNSW extension applies "
       r"SRC on all three datasets to test transfer.")


def manifest(study, total):
    s = study.s
    csv_count = len(s.csvs)
    enabled = ", ".join(d for d in DATASETS if d in study.enabled)
    disabled = ", ".join(d for d in DATASETS if d not in study.enabled)
    inputs = []
    for (rel, exp), digest in sorted(s.hashes.items(), key=lambda item: (item[0][1], item[0][0])):
        source_path = s.roots[exp] / rel
        if not source_path.is_file() and rel.startswith("data/"):
            source_path = s.roots[exp] / "configs/paper_sources" / rel.removeprefix("data/")
        if source_path.is_file():
            path = source_path.relative_to(REPO).as_posix()
            inputs.append(f"- E{exp} [{rel}](../{path}) {digest}")
        else:
            sizes = (s.roots[exp] / "configs/paper_sources/router_payload_sizes.json").relative_to(REPO).as_posix()
            inputs.append(f"- E{exp} `{rel}` {digest} ([recorded size](../{sizes}))")
    figures = (
        ("fig1_main_4datasets_k1", "Four cross-modal datasets at Recall@1."),
        ("fig2_main_4datasets_k100", "Four cross-modal datasets at Recall@100."),
        ("fig1b_main_5datasets_k1", "Five cross-modal datasets at Recall@1."),
        ("fig2b_main_5datasets_k100", "Five cross-modal datasets at Recall@100."),
        ("fig3_ablation_2x2_gate", "Full-training completion on GATE and GT10 routes for WebVid 2.5M and COCO."),
        ("fig4_sensitivity_B_Ntrain", "Capacity and training-size sensitivity at fixed recall."),
        ("fig5_latency_and_gate_8datasets", "Independent latency profiling and SRC decisions on eight datasets."),
        ("fig6_hnsw_plugin_3datasets", "Routing and SRC extensions on three frozen HNSW graphs."),
    )
    tables = (
        ("tab1_datasets", "Dataset specifications"),
        ("tab2_main_multimodal", "Main multimodal comparisons"),
        ("tab3_roargraph_tradeoff", "RoarGraph update and throughput tradeoffs"),
        ("tab4_ablations", "Compilation, cross-router, and module ablations"),
        ("tab5_overhead_and_gate", "Overhead and switch outcomes"),
        ("tab6_hnsw_plugin", "Frozen HNSW transfer"),
    )
    rows = [
        "# ACSG paper assets v2",
        "",
        "Eight figures in vector PDF and 300 dpi PNG, plus six English LaTeX tables. "
        "Use the vector figures at double-column width. Load `booktabs` before including the tables.",
        "",
        "## Regeneration",
        "",
        "```bash",
        "python -B paper_assets_20261208_v2/build_assets_v2.py",
        "```",
        "",
        f"The builder reads all {csv_count} analysis CSVs sealed by E255–E261 and verifies SHA-256 "
        "and recorded file sizes where present. RoarGraph and LAION JSON metadata copies are verified "
        "against their original seals. LAION routing storage is computed from the published byte counts, "
        "whose file identities are checked against the sealed formal freeze. "
        "Generation performs no retrieval, training, or benchmark runs.",
        "",
        "## Figures",
        "",
        "| Caption | Files |",
        "| --- | --- |",
        *(f"| {caption} | [PDF](figures/{name}.pdf) / [PNG](figures/{name}.png) |"
          for name, caption in figures),
        "",
        "## Tables",
        "",
        *(f"- [{caption}](tables/{name}.tex)" for name, caption in tables),
        "",
        "## Comparison protocol",
        "",
        REFIT_NOTE,
        f"The training-only E258/E261 rule enables SRC on {enabled} and disables it on {disabled}. "
        "The enabled refits use 24,192 queries for WebVid 2.5M and 20,096 each for COCO and Flickr30k. "
        "COCO's switch was calibrated within the original 16,000-query training cohort. Its full refit "
        "includes 4,096 additional training queries held apart from the formal test window by source "
        "group and exact query identity, as in RoarGraph. The held-out test rows are used for evaluation only.",
        "",
        "Figures 1, 1b, 2, and 2b draw the enabled Ours frontier from the full measured L grid in "
        "E260 `greedy64_multimodal_all4.csv` (E257 measurements for WebVid 2.5M and COCO, E260 for Flickr30k). "
        "The other curves project the fastest measured configurations at all sealed recall targets. "
        "Disabled Ours uses Ours-Route (GT10) from E255/E261. Baselines use E255/E256/E261. "
        "Axes show the E255 target bands and the upper eight frozen targets for LAION-2M. "
        "Figure 3 uses the contemporaneous full-training E257 GATE and GT10 route ablation. "
        "Figure 6 uses the full E259/E261 native grids. Markers show achieved recall, and lines guide "
        "the eye between measured points.",
        "",
        "Table 2 retains the E255 representative targets and uses the first reported E261 target "
        "for each K on LAION-2M. Enabled Ours uses the fastest measured point from the full Greedy64 grid "
        "at each target. Table 3 uses the same targets and reports full-training refit costs for enabled "
        "Ours alongside the fit cost of the switch diagnostic. Table 4 compares the enabled refit with its "
        "paired routing control in panel C.",
        "",
        f"Table 5 retains the fit-only switch diagnostic. It reaches {total['selected']}/{total['total']} "
        f"fixed targets and improves QPS over routing alone at {total['wins']}/{total['total']} "
        f"({100 * total['wins'] / total['total']:.1f}%). "
        "Figure 5 and Table 5 use the independent E258 Two-Stage profiles and E261 Greedy64 profiles "
        "for the stage breakdown. Reported QPS uses two complete single-thread query repetitions.",
        "",
        "## Verified sources",
        "",
        "<details>",
        "<summary>SHA-256 of each input</summary>",
        "",
        *inputs,
        "",
        "</details>",
        "",
    ]
    (OUT / "MANIFEST.md").write_text("\n".join(rows), encoding="utf-8")


def build():
    study = Study(Sources())
    timings = study.latency()
    memory = study.memory()
    for dirname in ("figures", "tables"):
        (OUT / dirname).mkdir(exist_ok=True)

    main_figures(study)
    ablation_figure(study)
    sensitivity_figure(study)
    system_figure(study, timings)
    hnsw_figure(study)
    tab_datasets(study)
    tab_main(study)
    tab_tradeoff(study, memory)
    tab_ablations(study)
    total = tab_system(study, timings, memory)
    tab_hnsw(study)
    manifest(study, total)
    print(f"Built 8 PDF/PNG figure pairs and 6 LaTeX tables from {len(study.s.csvs)} SHA-256 verified CSVs.")


if __name__ == "__main__":
    build()
