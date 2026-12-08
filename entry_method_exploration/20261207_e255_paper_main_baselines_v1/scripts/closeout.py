"""Check all requested deliverables, then update the two experiment indexes."""
import os
from pathlib import Path

from score import METHODS, POINT_FIELDS, read_csv
from setup import DATASETS, REPO, ROOT, digest, read, write

NAME = "E255_paper_main_baselines_v1"

def insert_index(path, expected_title, entry):
    content = path.read_text()
    if f"[{NAME}]" in content:
        return
    title, rest = content.split("\n\n", 1)
    assert title == expected_title, path
    staged = ROOT / "tmp" / path.name
    staged.write_text(f"{title}\n\n{entry}\n\n{rest}")
    staged.chmod(path.stat().st_mode & 0o777)
    assert path.read_text() == content, f"{path} changed during closeout"
    os.replace(staged, path)

def closeout():
    analysis = ROOT / "analysis"
    report = ROOT / "report.md"
    timing = read(ROOT / "timing_complete.json")
    audit = read(analysis / "audit.json")
    assert audit["status"] == "PASS_E255_SCORING"
    points = read_csv(analysis / "unified_points.csv")
    targets = read_csv(analysis / "unified_targets.csv")
    overhead = read_csv(analysis / "index_overhead.csv")
    assert tuple(points[0]) == POINT_FIELDS and len(points) == 1584
    assert len(targets) == 110*len(METHODS) and len(overhead) == len(DATASETS)*len(METHODS)
    assert timing["points"] == 1296 and timing["batches"] == 2592
    assert 0 < len(report.read_text().splitlines()) <= 120
    files = [analysis / name for name in ("unified_points.csv", "unified_targets.csv", "index_overhead.csv", "audit.json")]
    for k in (1, 100):
        for suffix, signature in (("pdf", b"%PDF-"), ("png", b"\x89PNG")):
            path = analysis / f"fig_main_multimodal_k{k}.{suffix}"
            with path.open("rb") as stream:
                assert stream.read(len(signature)) == signature, path
            assert path.stat().st_size > 10000, path
            files.append(path)
    for ds in DATASETS:
        files.extend((ROOT / "indices" / f"{ds}.faiss.json", ROOT / "data" / ds / "complete.json"))
    files.extend((report, ROOT / "protocol.md", ROOT / "execution_freeze.json", ROOT / "timing_complete.json"))
    write(ROOT / "seal.json", dict(status="SEALED_E255", points=timing["points"], batches=timing["batches"],
                                   files={str(p.relative_to(ROOT)): dict(bytes=p.stat().st_size, sha256=digest(p))
                                          for p in files}))
    report_link = f"[{NAME}]({report.relative_to(REPO)})"
    insert_index(REPO / "summary.md", "# ACSG 当前结论",
                 f"{report_link} 已汇总七集六方法的 1,584 个测点和 110 个固定召回门槛。"
                 "四套多模态的五条 NSG 族曲线同期重跑，经典 L2 复用 E253 的 GT10 三臂。")
    insert_index(REPO / "s-experiment.md", "# ACSG 实验与研究索引",
                 f"2026-12-07 完成 {report_link}。新测 1,296 点、2,592 批，并入 E253 同网格的 288 点。"
                 "总表、离线成本和英文论文图见实验报告。")
