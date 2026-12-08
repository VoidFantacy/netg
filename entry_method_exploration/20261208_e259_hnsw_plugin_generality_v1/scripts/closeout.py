"""Check deliverables and update the two project index documents once."""

import re

from PIL import Image

from analyze import ANALYSIS, POINT_FIELDS, TARGET_FIELDS, read_csv
from run import ROOT, REPO, DATASETS, METHODS, GRIDS, freeze, identity, read


def write_once(path, content):
    if path.exists():
        assert path.read_text() == content, path
    else:
        path.write_text(content, encoding="utf-8")


def prepend(name, entry):
    path = REPO/name
    archive = ROOT/"source_before"/name
    current = path.read_bytes()
    if archive.exists():
        before = archive.read_bytes()
    else:
        archive.write_bytes(current)
        before = current
    header, rest = before.split(b"\n\n", 1)
    after = header+b"\n\n"+entry.encode("utf-8")+b"\n\n"+rest
    assert current in (before, after), f"Unexpected subsequent edit of {path}"
    if current != after:
        temp = ROOT/"tmp"/name
        temp.write_bytes(after)
        temp.replace(path)
    assert path.read_bytes() == after
    return {"before": identity(archive), "after": identity(path)}


def main():
    timing = read(ROOT/"timing_complete.json")
    audit = read(ANALYSIS/"audit.json")
    outcome = audit["outcome"]
    assert audit["status"] == "PASS_E259_SCORING" and audit["public_GT_after_timing"]
    points = read_csv(ANALYSIS/"hnsw_plugin_points.csv")
    targets = read_csv(ANALYSIS/"hnsw_plugin_targets.csv")
    overhead = read_csv(ANALYSIS/"hnsw_plugin_overhead.csv")
    assert tuple(points[0]) == POINT_FIELDS and tuple(targets[0]) == TARGET_FIELDS
    assert len(points) == timing["points"] == len({
        (p["dataset"],p["K"],p["efSearch"],p["method"]) for p in points})
    assert {(p["dataset"], int(p["K"]), int(p["efSearch"]), p["method"]) for p in points} == {
        (label, int(k), ef, method) for ds, (label, _, _) in DATASETS.items()
        for k, grid in GRIDS[ds].items() for ef in grid for method in METHODS}
    assert len(targets) == 4*outcome["targets"] and len(overhead) == 8
    for r in targets:
        assert r["status"] == "unreached" or float(r["recall"])*3072*int(r["K"]) >= int(r["target_hits"])-1e-8
    pdf = (ANALYSIS/"fig_hnsw_plugin.pdf").read_bytes()
    assert pdf.startswith(b"%PDF-") and len(re.findall(rb"/Type /Page\b", pdf)) == 1
    assert b"/Subtype /Image" not in pdf and b"/FontFile2" in pdf
    with Image.open(ANALYSIS/"fig_hnsw_plugin.png") as png:
        assert png.format == "PNG" and png.width > 2400 and png.height > 1600
        png.verify()
    assert len((ROOT/"report.md").read_text().splitlines()) <= 90
    assert read(ROOT/"inputs_verified_after.json")["index_whole_file_sha256_before_after_equal"]

    best = outcome["best"]
    win = outcome["residual_win_targets"]
    total = outcome["targets"]
    coco = outcome["by_dataset"]["COCO"]
    webvid = outcome["by_dataset"]["WebVid 2.5M"]
    against_route = outcome["residual_win_vs_GT10_targets"]
    wins_by_method = {}
    for method in METHODS[2:]:
        subset = [r for r in targets if r["method"] == method and r["status"] == "reached"]
        wins_by_method[method] = (
            sum(float(r["slow_rep_vs_HNSW_fast_rep"]) > 1 for r in subset),
            sum(float(r["slow_rep_vs_HNSW_GT10_fast_rep"] or 0) > 1 for r in subset),
        )
    if all(counts == (total, total) for counts in wins_by_method.values()):
        finding = f"Greedy32 和 Greedy64 各自在 {total}/{total} 个固定门槛慢遍快于原生 HNSW 及纯 HNSW+GT10 的快遍（WebVid {webvid}、COCO {coco}）。"
    else:
        finding = f"{total} 个固定门槛中，带补点插件至少一个容量的慢遍在 {win} 个快于原生快遍（WebVid {webvid}、COCO {coco}），相对纯 HNSW+GT10 为 {against_route} 个。"
    history = f"""# E259 冻结 HNSW 泛化

COCO 与 WebVid 2.5M 沿用 E255 的 raw-IP IndexHNSWFlat（M32、efConstruction200）、GT10 画像、Micro-HNSW 与每集 3,072 个公开物理评测行。原生臂保留顶层下降。其余三臂调用 Faiss 原 layer-0 多入口函数，三个去重验界后的真实 base ID 共用一个候选队列和原 VisitedTable。图文件全量 SHA-256 前后一致。

训练沿用 E257 的 20,096 和 24,192 条合法训练行与冻结 GT100。真实 routed HNSW K100 用 ef176/192/208 收集漏点。复用 E257 原二进制依分区容量分别从空表编译 B32 和 B64。线上三路查表、去重、排除主返回、原 raw-IP 精算和严格合并计入完整墙钟。训练与评测物理窗向量身份互斥，COCO 另核源组互斥。

真 K1/K100、CPU15 单线程、{timing['points']} 点、{timing['batches']} 批。两遍完整返回逐字一致，{outcome['native_E255_byte_parity']} 个原生交叠点与 E255 四字段逐字一致，ef200 独立标量全排序核验 {outcome['scalar_merge_queries']:,} 次。正式计时结束后统一使用冻结公开 GT 评分。

{finding}完整插件的最高均值比为 {best['speedup_vs_HNSW']:.3f}×，在 {best['dataset']} Recall@{best['K']} ≥ {best['target_recall']:.2%}。实际达标 ef、收益边界和额外内存见报告与原表。

评分脚本补齐缺失导入后，从保存的正式返回重算。[首次日志](logs/driver.log) · [评分日志](logs/analysis.log)

[报告](report.md) · [协议](protocol.md) · [输入锁](inputs.json) · [执行冻结](execution_freeze.json) · [计时收据](timing_complete.json) · [评分及核验](analysis/audit.json)
"""
    write_once(ROOT/"experiment_history.md", history)
    relative = ROOT.relative_to(REPO).as_posix()
    summary = (
        f"[E259_hnsw_plugin_generality_v1]({relative}/report.md) 完成 COCO、WebVid 2.5M 的冻结 HNSW 四臂对照。"
        f"真 K1/K100 共 {timing['points']} 点、{timing['batches']} 批 CPU15 单线程。"
        f"原生返回与 E255 的 {outcome['native_E255_byte_parity']} 个交叠点逐字一致，索引全文件 SHA-256 保持一致。"
        f"{finding}最高均值达标比 {best['speedup_vs_HNSW']:.3f}×。"
        f"[逐门槛 CSV]({relative}/analysis/hnsw_plugin_targets.csv)"
    )
    index = (
        f"2026-12-08 完成 [E259_hnsw_plugin_generality_v1]({relative}/experiment_history.md)。"
        f"COCO 与 WebVid 2.5M 冻结 HNSW layer-0 插件，真 K1/K100 四臂 {timing['points']} 点、"
        f"{timing['batches']} 批。零改边，按 E255 的 {total} 个召回门槛比较同期完整 QPS。"
        f"[报告与 CSV]({relative}/report.md)。"
    )
    source = {"s-experiment.md": prepend("s-experiment.md", index), "summary.md": prepend("summary.md", summary)}
    files = [
        ROOT/"report.md", ROOT/"experiment_history.md", ROOT/"protocol.md", ROOT/"inputs.json",
        ROOT/"execution_freeze.json", ROOT/"timing_complete.json", ROOT/"inputs_verified_after.json",
        *ANALYSIS.glob("*"), *ROOT.glob("scripts/*"), *ROOT.glob("data/**/complete.json"),
        *ROOT.glob("data/**/round*.json"), *ROOT.glob("data/**/scalar_merge.json"), *ROOT.glob("source_before/*"),
    ]
    freeze(ROOT/"seal.json", {"status":"SEALED_E259", "timing":timing, "outcome":outcome,
           "files":{p.relative_to(ROOT).as_posix(): identity(p) for p in sorted(files) if p.is_file()},
           "document_updates": source})
    print(f"SEALED_E259 {len(points)} points, {len(targets)} target rows, {len(overhead)} overhead rows.")


if __name__ == "__main__":
    main()
