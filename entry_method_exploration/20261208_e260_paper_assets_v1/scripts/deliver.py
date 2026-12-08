"""Validate and index the finished E260 evidence and paper deliverables."""

import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

from PIL import Image

E = Path(__file__).resolve().parents[1]
REPO = E.parents[1]
PAPER = REPO / "paper_assets_20261208"
ROOT_REL = E.relative_to(REPO)
HREF = ROOT_REL.as_posix()


def records(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def best(rows, k, threshold, method):
    eligible = [p for p in rows if int(p["K"]) == k and int(p["hits"]) >= threshold and p["method"] == method]
    return max(eligible, key=lambda p: (float(p["qps_mean"]), -int(p["L"])), default=None)


def compare(local, fixed, method):
    pairs = [(best(local, int(row["K"]), int(row["target_hits"]), "Greedy64"),
              best(local, int(row["K"]), int(row["target_hits"]), method)) for row in fixed]
    both = [(g, b) for g, b in pairs if g and b]
    faster = sum(float(g["qps_mean"]) > float(b["qps_mean"]) for g, b in both)
    stable = sum(min(float(g[f"qps_r{i}"]) for i in (1, 2)) > max(float(b[f"qps_r{i}"]) for i in (1, 2))
                 for g, b in both)
    return faster, len(both), stable


def documents(audit, assets):
    points = records(E / "analysis" / "greedy64_multimodal_all4.csv")
    banks = records(E / "analysis" / "compiler_mechanism.csv")
    targets_path = next(REPO.joinpath("entry_method_exploration").glob("*_e255_*/analysis/unified_targets.csv"))
    seal = read(targets_path.parents[1] / "seal.json")
    target_name = str(targets_path.relative_to(targets_path.parents[1]))
    assert digest(targets_path) == seal["files"][target_name]["sha256"]
    fixed = [r for r in records(targets_path) if r["method"] == "NSG"]
    controls = sum(d["e255_byte_identical_points"] for d in audit["scoring"].values())
    minutes = sum(d["formal_wall_seconds"] for d in audit["scoring"].values()) / 60
    lines = [
        "# E260_paper_assets_v1", "",
        f"Flickr30k 和 Yandex first10M 完成真 K1/K100 三臂 {audit['points']} 点、{audit['batches']} 个 CPU15 单线程完整批次。"
        f"计时墙钟合计 {minutes:.1f} 分钟。每点两遍原生包一致，{controls} 个 GT10 和 Mixed64 控制点的四个序列化字段与 E255 逐字节一致。",
        "",
        f"四集同期三臂共 {audit['all4_points']} 点，COCO 与 WebVid 2.5M 来自 E257，其余来自 E260。"
        "两套新增训练集均与正式查询向量零交集，Flickr30k 另核源组零交集，Yandex 另核完整官方公开池零交集。",
        "", "## 从空表编译", "",
        "| 数据集 | 完整训练 | 三档遗漏事件 | Freq64 覆盖 / 重复项每查询 | Greedy64 覆盖 / 重复项每查询 | Greedy64 L200 净救回 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    data_sets = ("Flickr30k", "Yandex first10M")
    for ds in data_sets:
        f, g = (next(r for r in banks if r["dataset"] == ds and r["method"] == m)
                for m in ("Freq64", "Greedy64"))
        lines.append(f"| {ds} | {int(g['training_queries']):,} | {int(g['training_events']):,} | "
                     f"{int(f['training_covered']):,} / {float(f['training_duplicate_postings_mean']):.2f} | "
                     f"{int(g['training_covered']):,} / {float(g['training_duplicate_postings_mean']):.2f} | "
                     f"{int(g['test_net_rescued_members']):+,} |")
    lines.extend([
        "",
        "三档为 L176/192/208 的真实 K100 漏点，事件按查询、L、目标 ID 计数。E260 直接调用 E257 封存编译二进制。"
        "以独立边际增益复算核验全部新贪心选择、并列顺序和停止条件。"
        "单阶段从空表选择每个 hub 至多 64 项，按分区拟阵下的最大可行边际增益贪心，满足训练覆盖目标 "
        r"\(F(T_{\mathrm{greedy}})\geq\tfrac12 F(T^*)\)。",
        "",
        "## 实测速率", "",
        "| 数据集 | K | 代表召回 | Ours L / QPS | 同期 Ours-Route QPS | 同期 Mixed64 QPS | 全场最快 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ])
    for case in assets["main_targets"]:
        ds, k, methods = (case[x] for x in ("dataset", "K", "methods"))
        target = case["target"]
        row = next(r for r in fixed if r["dataset"] == ds and int(r["K"]) == k
                   and abs(float(r["target_recall"])-target) < 1e-10)
        chosen = best([r for r in points if r["dataset"] == ds], k, int(row["target_hits"]), "Mixed64")
        method, winner = max(((m, p) for m, p in methods.items() if p), key=lambda item: item[1]["qps"])
        ours, route = methods["Ours"], methods["Ours-Route"]
        route_qps = f"{route['qps']:,.0f}" if route else "—"
        mixed_qps = f"{float(chosen['qps_mean']):,.0f}" if chosen else "—"
        lines.append(f"| {ds} | {k} | {100*target:g}% | {ours['budget']} / {ours['qps']:,.0f} | "
                     f"{route_qps} | {mixed_qps} | {method} / {winner['qps']:,.0f} |")
    lines.extend(["", "按最快的实际达标方法和 L/ef 选点，QPS 为两遍算术平均。"])
    summary_lines = []
    for ds in data_sets:
        local, targets = ([r for r in data if r["dataset"] == ds] for data in (points, fixed))
        rt = compare(local, targets, "GT10")
        mix = compare(local, targets, "Mixed64")
        summary_lines.append(f"{ds} 对纯 GT10 更快 {rt[0]}/{rt[1]}（慢遍仍快 {rt[2]}），"
                             f"对 Mixed64 更快 {mix[0]}/{mix[1]}（慢遍仍快 {mix[2]}）")
    lines.extend(["", "共同达标门槛中，" + "；".join(summary_lines) + "。"])
    max_hnsw = max(t[0] for t in assets["hnsw_peak"].values())
    win_hnsw = {m: n for m, n in assets["hnsw_wins"].items()}
    assert len(set(win_hnsw.values())) == 1
    gate = assets["auto_gate"]
    lines.extend([
        "", "## 论文交付", "",
        "主表与主图统一采用单阶段 Greedy64。七集延迟使用 E258 同配置 Mixed64，开关使用其隔离校准的 Greedy64。"
        "RoarGraph 成本表展示完整缓存更新墙钟，并单列加上历史教师搜索时间的合计。",
        "",
        f"HNSW 两个补点臂分别在 {next(iter(win_hnsw.values()))}/{assets['hnsw_targets']} 个门槛慢遍仍领先两条对照快遍，"
        f"峰值加速 {max_hnsw:.2f}×。离线开关在 {gate['total']} 个门槛中达标 {gate['reached']} 个，"
        f"对 Ours-Route 严格提速 {gate['wins']} 个。",
        "",
        "[四集逐点 CSV](analysis/greedy64_multimodal_all4.csv) · [编表覆盖](analysis/compiler_mechanism.csv) · "
        "[更新成本](analysis/greedy64_update_costs.csv) · [核验](analysis/audit.json) · [封存](seal.json) · "
        "[论文素材](../../paper_assets_20261208/MANIFEST.md)",
    ])
    text = "\n".join(lines) + "\n"
    assert len(text.splitlines()) <= 90
    (E / "report.md").write_text(text)
    history = f"""# E260 单阶段 Greedy64 与论文素材

沿 E251/E254/E255 冻结 Flickr30k 与 Yandex first10M 的底库、图、画像、查询物理行和真 K1/K100 网格。E251 合法完整训练向量与 GT 重核，三档实际主返回重建漏点与旧 token 逐字一致。仅以 E257 原编译器从空表构造 Freq64 和 Greedy64。独立复算全部新贪心动作。Freq64 用于离线覆盖和去重。

按原 CPU15 单线程完整墙钟，轮换 GT10、Mixed64、Greedy64 并逆序复测。{audit['points']} 点、{audit['batches']} 批。原生两遍一致，{controls} 个控制点四字段匹配 E255。计时结束后按公开 GT 真 K 评分。

{"；".join(summary_lines)}。四集主方法统一为单阶段 Greedy64。半近似比对应离线训练事件覆盖目标。现行生产入口沿原合同。

[协议](protocol.md) · [执行冻结](execution_freeze.json) · [核验](analysis/audit.json) · [结果](report.md) · [论文素材](../../paper_assets_20261208/MANIFEST.md)
"""
    (E / "experiment_history.md").write_text(history)
    entries = {
        "summary.md": f"[E260_paper_assets_v1]({HREF}/report.md) 补齐 Flickr30k 与 Yandex first10M 的完整训练单阶段 Greedy64。"
        f"新增 {audit['points']} 点、{audit['batches']} 批 CPU15 单线程完整计时，{controls} 个控制点与 E255 原生返回逐字节一致。"
        f"四集主方法统一为单阶段贪心，半近似比对应训练漏点覆盖。{'；'.join(summary_lines)}。"
        "[六套英文论文图与六张 LaTeX 表](paper_assets_20261208/MANIFEST.md)。",
        "s-experiment.md": f"2026-12-08 完成 [E260_paper_assets_v1]({HREF}/experiment_history.md)。"
        f"Flickr30k 与 Yandex first10M 补测 {audit['points']} 点、{audit['batches']} 批，"
        f"四多模态汇总 {audit['all4_points']} 个三臂测点。[报告]({HREF}/report.md) · "
        "[论文素材](paper_assets_20261208/MANIFEST.md)。",
    }
    for filename, entry in entries.items():
        path = REPO / filename
        before = (E / "source_before" / filename).read_text()
        head, rest = before.split("\n\n", 1)
        result = f"{head}\n\n{entry}\n\n{rest}"
        assert path.read_text() in (before, result), filename
        path.write_text(result)
    spec = REPO / "spec.md"
    before = (E / "source_before/spec.md").read_text()
    paragraph = f"""### 4.55 E260 单阶段 Greedy64 四集交付

[E260 独立 runner]({HREF}/src/benchmark.cpp) 在 Flickr30k 与 Yandex first10M 复用冻结 SPAN4、GT10 路由、E255 公开物理行及真 K1/K100 网格。由 E251 三档真实 K100 训练返回生成查询–L–目标遗漏事件，直接用 E257 冻结编译器从空表按每 hub 至多 64 项选择最大可行边际增益。原生表由有序 `B64.ids.i32` 和逐行 `B64.counts.i8` 组成。在线沿 E257 取三路行并集、排除主返回、按原始内积精算并合并。GT10 与原 Mixed64 复用同一计时边界。

[E260 四集 CSV]({HREF}/analysis/greedy64_multimodal_all4.csv) 标明 E257/E260 实测来源。[论文生成器](paper_assets_20261208/build_assets.py) 按源实验 seal 核对 CSV 后生成 PDF、PNG 和 LaTeX。计量与原生包核验见 [E260 协议]({HREF}/protocol.md) 和 [封存]({HREF}/seal.json)。

"""
    result = before.replace("文档接续于2026-11-24。", "文档接续于2026-12-08。", 1).replace(
        "E201–E254 见4.17–4.54。", "E201–E254 见4.17–4.54，E260 见4.55。", 1
    ).replace("## 5. 指标、计时与证据", paragraph + "## 5. 指标、计时与证据", 1)
    assert spec.read_text() in (before, result)
    spec.write_text(result)


def main():
    tex_log = Path(sys.argv[1])
    tex = tex_log.read_text()
    assert "Overfull" not in tex and "\n!" not in tex and "Output written on" in tex
    seal = read(E / "seal.json")
    audit = read(E / "analysis/audit.json")
    assets = read(E / "analysis/asset_generation.json")
    assert seal["status"] == "SEALED_E260" and audit["status"] == "PASS_E260_SCORED"
    assert seal["points"] == audit["points"] and seal["batches"] == audit["batches"]
    for path, signature in assets["sources"].items():
        assert digest(REPO / path) == signature, path
    figures = sorted((PAPER / "figures").glob("*.pdf"))
    raster = sorted((PAPER / "figures").glob("*.png"))
    tables = sorted((PAPER / "tables").glob("*.tex"))
    assert len(figures) == len(raster) == len(tables) == 6
    assert [p.stem for p in figures] == [p.stem for p in raster]
    for path in figures:
        payload = path.read_bytes()
        assert payload.startswith(b"%PDF-") and b"/Subtype /Image" not in payload, path
    for path in raster:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            assert image.width >= 2100 and all(abs(dpi-300) < 0.02 for dpi in image.info["dpi"]), path
    for path in tables:
        assert r"\toprule" in path.read_text() and r"\bottomrule" in path.read_text(), path
    manifest = PAPER / "MANIFEST.md"
    assert len(manifest.read_text().splitlines()) <= 90
    documents(audit, assets)
    all_files = figures + raster + tables + [manifest, PAPER / "build_assets.py", E / "report.md",
                                               E / "experiment_history.md", E / "seal.json"]
    receipt = dict(status="PASS_E260_PAPER_ASSETS", figures=len(figures), dpi=300, latex_tables=len(tables),
                   tex_compile="all six tables and six PDF figures in twocolumn article",
                   tex_log=str(tex_log.relative_to(E)), tex_log_sha256=digest(tex_log),
                   files={str(p.relative_to(REPO)): digest(p) for p in all_files})
    (E / "delivery.json").write_text(json.dumps(receipt, indent=2, sort_keys=True)+"\n")
    print(receipt["status"])


if __name__ == "__main__":
    main()
