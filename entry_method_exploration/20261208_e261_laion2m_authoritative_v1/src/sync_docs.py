"""Add E261's sealed results to the current ACSG documents."""
import csv
from pathlib import Path

from analyze import comparisons
from data import RUN, ROOT, write_json, sha
from run import read

TITLE = "E261_laion2m_authoritative_v1"
REL = RUN.relative_to(ROOT)
HISTORY = Path("experiment_history/261_laion2m_authoritative_v1.md")


def prepend(path, paragraph, snapshots):
    text = path.read_text()
    assert text.startswith("# ") and "\n\n" in text
    header, body = text.split("\n\n",1)
    if paragraph in body:
        return
    assert TITLE not in body, f"inspect existing E261 reference in {path}"
    backup = snapshots/path.name
    if not backup.exists():
        backup.write_text(text)
    partial = RUN/"tmp"/(path.name+".sync")
    partial.write_text(f"{header}\n\n{paragraph}\n\n{body}")
    partial.replace(path)


def main():
    seal = read(RUN/"seal.json")
    assert seal["status"] == "SEALED_E261"
    for local, digest in seal["files"].items():
        assert sha(RUN/local) == digest, local
    with (RUN/"analysis/laion2m_main_targets.csv").open() as f:
        targets = list(csv.DictReader(f))
    for row in targets:
        for key in row:
            if key.startswith("speedup_vs_"):
                row[key] = float(row[key]) if row[key] else None
            elif key.startswith("slow_beats_fast_"):
                row[key] = row[key] == "True"
    n,s,slow,best = comparisons(targets,"Greedy64","GT10")
    gn,gs,gslow,_ = comparisons(targets,"GATE+Greedy64","GATE")
    hn,hs,hslow,_ = comparisons(targets,"HNSW+GT10+Greedy64","HNSW+GT10")
    points,batches = seal["formal_main_points"],seal["formal_main_batches"]
    gate,family = seal["gate_decision"],seal["gt10_family"]
    history = ROOT/HISTORY
    contents = f"""# E261 官方 LAION-400M 的 LAION-2M 跨模态基准

从官方图像分片 0/1 按物理行取首批 2,000,000 条有限非零底库向量。从独立文本分片 2 确定性打乱、排除无效/重复向量及与 WebVid 公共查询相同的向量，得到 24,192 条训练与 3,072 条测试。与 WebVid、COCO、Flickr30k 公共查询的精确字节交集为零。基于 raw IP 生成 train/test GT100。记录来源、物理身份、源/衍生 SHA-256 和范数分布，转换校验后移除源大分片。

NSG 沿 WebVid 参数重建并冻结，查询复用 E211 SPAN4。GATE 沿 E255/E97 生成真实 hub、拓扑特征及隔离标签。以 19,353 条 fit 拟合 H815 的 QGT、hard/soft GT10 和 Micro-HNSW，由 4,839 条 calibration 的实际 K100/L200 选择 {family}。RoarGraph 用全部合法训练 query/GT 建整图。全训练 GT10、GATE 和 HNSW+GT10 的真 K100 三深度遗漏由 E257 编译。自动开关使用独立 fit-only L200 表，冻结为 {gate}。

E261 主矩阵真 K1/K100 共 {points} 点、{batches} 批。每点两遍 CPU15 单线程完整计时，正式结束后评分，返回逐字节一致。E258 独立分段 {seal['profile_points']} 点，开关对照 {seal['gate_check_points']} 点。HNSW 文件的全量 SHA-256 前后一致。完整 Greedy64 对纯 GT10 在 {s}/{n} 个共同固定召回门槛均值更快，慢遍仍快 {slow} 个。GATE 补点为 {gs}/{gn}（慢遍仍快 {gslow}），HNSW 补点对 HNSW+GT10 为 {hs}/{hn}（慢遍仍快 {hslow}）。

[报告](../{REL}/report.md) · [原协议](../{REL}/protocol.md) · [数据身份](../{REL}/data/data_manifest.json) · [固定门槛](../{REL}/analysis/laion2m_main_targets.csv) · [计时收据](../{REL}/timing_complete.json) · [封存](../{REL}/seal.json)
"""
    if history.exists():
        assert history.read_text() == contents
    else:
        history.write_text(contents)
    snapshots = RUN/"source_before"
    snapshots.mkdir(exist_ok=True)
    prepend(ROOT/"s-experiment.md", f"2026-12-08 完成 [{TITLE}]({HISTORY})。"
           f"官方 LAION-400M 的 2M×512 图像库与 3,072 条独立文本查询，真 K1/K100 共 {points} 点、{batches} 批。"
           f"[报告与 CSV]({REL}/report.md)。", snapshots)
    prepend(ROOT/"summary.md", f"[{TITLE}]({REL}/report.md) 完成 LAION-2M raw-IP 的七臂主比较及编表、跨路由、"
           f"跨索引消融。真 K1/K100 共 {points} 点、{batches} 个 CPU15 单线程完整批次。"
           f"校准选择 {family}，fit-only 自动开关 {gate}。完整 Greedy64 对纯 GT10 在 {s}/{n} 个共同门槛均值更快，"
           f"慢遍仍快 {slow} 个。GATE 与 HNSW 插件分别在 {gs}/{gn}、{hs}/{hn} 个共同门槛领先各自纯路由。"
           f"[门槛 CSV]({REL}/analysis/laion2m_main_targets.csv)。", snapshots)
    spec_path = ROOT/"spec.md"
    spec = spec_path.read_text()
    if "### 4.56 E261" not in spec:
        backup = snapshots/spec_path.name
        if not backup.exists():
            backup.write_text(spec)
        spec = spec.replace("LAION是历史迁移控制", "旧 LAION10M 是历史迁移控制", 1)
        spec = spec.replace("E260 见4.55。", "E260–E261 见4.55–4.56。", 1)
        section = f"""### 4.56 E261 LAION-2M 独立跨模态评测

[E261]({REL}/protocol.md) 使用官方 LAION-400M 图像分片 0/1 的 2,000,000×512 原值转 float32 底库，文本分片 2 独立构造训练和测试。GT100 为分块 Faiss IndexFlatIP，输入、物理行和哈希见[数据清单]({REL}/data/data_manifest.json)。图和各路由、表与该底库绑定。

[NSG runner]({REL}/src/nsg.cpp) 使用 WebVid 参数重建的冻结 NSG 与 E211 SPAN4。GATE 用 E97 训练和路由接口，线上将归一化查询送入小图，原值送主图。GT10 H815 仅用 fit 拟合、校准选择画像；GT10、GATE 和 [HNSW layer-0]({REL}/src/hnsw.cpp) 各自收集 L/ef 176/192/208 真实 K100 漏点，复用 E257 单阶段编译器。RoarGraph 复用 E256 官方构建/搜索程序。正式真 K1/K100 的完整 CPU15 单线程计量及 fit-only 开关见[封存]({REL}/seal.json)。

"""
        anchor = "## 5. 指标、计时与证据"
        assert spec.count(anchor) == 1
        partial = RUN/"tmp"/"spec.md.sync"
        partial.write_text(spec.replace(anchor, section+anchor))
        partial.replace(spec_path)
    write_json(RUN/"document_sync.json", {"spec.md": sha(spec_path), "summary.md": sha(ROOT/"summary.md"),
               "s-experiment.md": sha(ROOT/"s-experiment.md"), str(HISTORY): sha(history)})


if __name__ == "__main__":
    main()
