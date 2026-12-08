"""Add the sealed result to the root research views and history."""
import csv
from datetime import date
from pathlib import Path

from inputs import REPO, ROOT, read

EXPERIMENT = "E256_roargraph_baseline_v1"


def insert(path, paragraph):
    original = path.read_text()
    rel = path.relative_to(REPO)
    backup = ROOT/"source_before"/rel
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(original)
    first, blank, rest = original.partition("\n\n")
    assert blank and first.startswith("# ")
    if f"[{EXPERIMENT}]" in rest.partition("\n\n")[0]:
        _, _, rest = rest.partition("\n\n")
    value = first + blank + paragraph + blank + rest
    staged = path.with_suffix(path.suffix+".e256.tmp")
    staged.write_text(value)
    staged.replace(path)


def main():
    seal = read(ROOT/"seal.json")
    audit = read(ROOT/"analysis/audit.json")
    assert seal["status"] == "SEALED_E256"
    with (ROOT/"analysis/roargraph_vs_e255_targets.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    compare = [r for r in rows if r["method"]=="GT10+Mixed64" and r["speedup_vs_RoarGraph"]]
    mixed_wins = sum(float(r["speedup_vs_RoarGraph"]) > 1 for r in compare)
    num = sum(d["build_status"] == "built" for d in audit["datasets"].values())
    path = ROOT.relative_to(REPO) / "report.md"
    covered = f"{num} 集" if seal["yandex"] == "aborted" else f"{num} 集（含 Yandex first10M）"
    result = (f"{covered} 真 K1/K100、{seal['points']} 点、{seal['batches']} 个 CPU15 单线程完整批次。"
              f"Mixed64 在与 RoarGraph 共同达标的 {len(compare)} 个 E255 门槛中快 {mixed_wins} 个。")
    if seal["yandex"] == "aborted":
        yandex = read(ROOT/"data/yandex_t2i_official10M_ip_v1/build.json")
        result += f"Yandex first10M 按建图成本门在 {yandex['wall_seconds']:.1f} 秒中止。"

    card = REPO/"experiment_history/256_roargraph_baseline_v1.md"
    if not card.exists():
        relative = Path("..") / ROOT.relative_to(REPO)
        card.write_text(
            "# E256 RoarGraph 外部跨模态基线\n\n"
            f"{result} 对照采用 E255 封存的同物理查询窗、原 raw-IP GT 与固定召回门槛。"
            "官方 RoarGraph 用 E245、E243、E251 的同一批合法训练向量与 GT100 重建整图，"
            "M_sq=100、M_pjbp=35、L_pjpq=500，16 线程；查询使用官方搜索核和独立完整墙钟计量包装器。\n\n"
            "建图整流程与 RSS 实测，冻结图插件成本沿 E255 的原记录。"
            "COCO/WebVid 教师正文耗时从 E245/E243 封存日志补入，新旧成本口径逐列保存。"
            "两遍原生 ID 和分数逐字节核验，训练与正式向量精确交集为 0。\n\n"
            f"[结果]({relative}/report.md) · [协议]({relative}/protocol.md) · [验收]({relative}/analysis/audit.json)"
            f" · [封存]({relative}/seal.json)\n"
        )
    insert(REPO/"s-experiment.md",
           f"{date.today().isoformat()} 完成 [{EXPERIMENT}]({path})。{result}"
           "七方法固定门槛、离线成本和英文图见报告。")
    insert(REPO/"summary.md",
           f"[{EXPERIMENT}]({path}) 对齐 E255 的公开物理查询窗、raw-IP 与固定召回门槛。"
           f"{result}整图重建与冻结图更新成本见并列表。")


if __name__ == "__main__":
    main()
