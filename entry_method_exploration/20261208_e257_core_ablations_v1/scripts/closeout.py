"""Validate requested artifacts, preserve the document snapshots, and seal E257."""
import re

from PIL import Image

from analyze import csv_rows
from deliver import GATE_METHODS, wins
from run import A, DATASETS, E255, E256, ROOT, digest, read, verify, write

REL = str(ROOT.relative_to(ROOT.parent.parent))
ID = "E257_core_ablations_v1"
REPO = ROOT.parent.parent


def verify_charts():
    for stem in ("fig_ablation_compiler","fig_ablation_gate_plugin"):
        base = ROOT/"analysis"/stem
        pdf = base.with_suffix(".pdf").read_bytes()
        assert pdf.startswith(b"%PDF-") and pdf.strip().endswith(b"%%EOF")
        assert len(re.findall(rb"/Type\s*/Page\b",pdf)) == 1
        assert b"/Subtype /Image" not in pdf and b"/FontDescriptor" in pdf
        with Image.open(base.with_suffix(".png")) as png:
            assert png.format=="PNG" and png.width>=2400 and png.height>=1800
            png.verify()


def verify_csvs(audit):
    folder = ROOT/"analysis"
    specs = (("compiler",A),("gate_plugin",GATE_METHODS))
    for name,methods in specs:
        points = csv_rows(folder/f"ablation_{name}_points.csv")
        targets = csv_rows(folder/f"ablation_{name}_targets.csv")
        assert len(points)==audit["points"]*len(methods)//9
        keys = {(r["dataset_key"],r["K"],r["L"],r["method"]) for r in points}
        assert len(keys)==len(points)
        assert {r["dataset_key"] for r in points}==set(DATASETS)
        assert {r["method"] for r in points}==set(methods)
        assert {r["K"] for r in points}=={"1","100"}
        assert all(r["cpu"]=="15" and r["threads"]=="1" and r["queries"]=="3072" for r in points)
        assert len(targets)==len({(r["dataset_key"],r["K"],r["target_hits"],r["method"]) for r in targets})
        assert {r["method"] for r in targets}==set(methods)
        for r in targets:
            if r["status"]=="reached":
                assert int(r["hits"])>=int(r["target_hits"])
                assert (r["dataset_key"],r["K"],r["L"],r["method"]) in keys
            else:
                assert r["status"]=="not_reached" and r["L"]==""
    mechanism = csv_rows(folder/"ablation_compiler_mechanism.csv")
    assert len(mechanism)==len(DATASETS)*2*(len(A)-1)
    assert all(r["L"]=="200" and r["nominal_B"]=="64" for r in mechanism)
    for ds in DATASETS:
        merge = read(folder/f"{ds}.scalar_merge.json")
        assert merge["status"]=="PASS_E257_SCALAR_MERGE"
        assert merge["verified_queries"]==3072*2*6 and not merge["used_GT"]


def notes(audit):
    a = ROOT/"analysis"
    ct = csv_rows(a/"ablation_compiler_targets.csv")
    gt = csv_rows(a/"ablation_gate_plugin_targets.csv")
    cm = csv_rows(a/"ablation_compiler_mechanism.csv")
    m = {(r["dataset"],r["method"]):r for r in cm if r["K"]=="100"}
    web,coco = "WebVid 2.5M","COCO"
    improved = [int(m[d,"Greedy64"]["training_covered"])-int(m[d,"Freq64"]["training_covered"])
                for d in (web,coco)]
    dup = [float(m[d,"Greedy64"]["duplicate_reduction_vs_freq_per_query"]) for d in (web,coco)]
    fa,ba,sa = wins(ct,"Greedy64","Freq64")
    fg,bg,sg = wins(gt,"GATE+Greedy64","GATE")
    fm,bm,sm = wins(ct,"Greedy64","Mixed64")
    fs,bs,ss = wins(ct,"Greedy64","SingleL176-64")
    parity = sum(r["e255_byte_identical_points"] for r in audit["scoring"].values())
    history = [
        "# E257 核心机制消融",
        "",
        "WebVid 2.5M 与 COCO 冻结 raw-IP 底库、NSG 图、GT10 和 GATE、发布 SPAN4，和 E251/E254/E255 "
        "使用同一 3,072 条公开测试窗和真 K1/K100 网格。GT10 三档训练实包及训练 GT 分别继承 E243/E245。"
        "GATE 在相同合法训练查询独立生成 L176/192/208 的 K100 实包。身份和字节核对见训练角色收据及输入锁。",
        "",
        "Freq64 每 hub 按事件频次独立取表，Greedy64 从空表优化三档联合覆盖，SingleL176-64 从空表仅用 L176。"
        "Mixed64 从原 B32 前缀续填，重编逐字节匹配 E255 封存表，线上加载原表。GATE 两种容量独立使用同一贪心。"
        "各补点臂先取三路候选并集并排除主返回，再作原生 raw-IP 精算与严格合并。",
        "",
        f"正式 {audit['points']} 点、{audit['batches']} 批，每点两遍 CPU15 单线程完整墙钟并核返回一致。"
        f"{parity} 个控制点四字段与 E255 一致。计时结束后读取冻结 GT 并统一评分。",
        "",
        f"两集 Greedy64 比 Freq64 分别多覆盖 {improved[0]:,}/{improved[1]:,} 个三档训练漏点，"
        f"每查询重复项分别少 {dup[0]:.2f}/{dup[1]:.2f} 个。共同固定召回门槛，Greedy64 对 Freq64、"
        f"单档及 Mixed64 分别在 {fa}/{ba}、{fs}/{bs}、{fm}/{bm} 个均值更快，慢遍仍领先 {sa}、{ss}、{sm} 个。"
        f"GATE+Greedy64 对纯 GATE 在 {fg}/{bg} 个共同门槛均值更快，{sg} 个慢遍仍领先。",
        "",
        "结果适用于本轮两集、原公开窗与固定 L 网格。固定召回取各臂最快实际达标点。"
        "编表单阶段与续填的对照包含 B32 原前缀影响，单档与多档的监督深度由两个空表贪心臂对照。",
        "",
        "[精简报告](report.md) · [协议](protocol.md) · [输入锁](inputs.json) · [执行冻结](execution_freeze.json) · "
        "[训练及评分核验](analysis/audit.json) · [计时完成](timing_complete.json)",
    ]
    (ROOT/"experiment_history.md").write_text("\n".join(history)+"\n")
    summary = (
        f"[{ID}]({REL}/report.md) 完成 WebVid 2.5M、COCO 真 K1/K100 两项消融，"
        f"{audit['points']} 点、{audit['batches']} 批 CPU15 单线程完整计时。Greedy64 对 Freq64 "
        f"多覆盖 {improved[0]:,}/{improved[1]:,} 个三档训练漏点，达标 QPS 更快 {fa}/{ba} 个共同门槛。"
        f"相对封存 Mixed64 更快 {fm}/{bm} 个。GATE+Greedy64 对纯 GATE 更快 {fg}/{bg} 个，"
        f"{sg} 个慢遍仍领先。训练覆盖、两阶段与单档对照、路由交互及实际达标 L 见报告。")
    index = (
        f"2026-12-08 完成 [{ID}]({REL}/experiment_history.md)。"
        f"WebVid 2.5M、COCO 真 K1/K100，{audit['points']} 点、{audit['batches']} 批。"
        f"编表目标、监督档位、B32 前缀与 GATE 插件均有同期对照。"
        f"[报告与 CSV]({REL}/report.md)。")
    return {"summary.md":summary,"s-experiment.md":index}


def update_docs(updates):
    records = {}
    for name,entry in updates.items():
        p = REPO/name
        original = p.read_bytes()
        snapshot = ROOT/"source_before"/name
        if ID.encode() not in original:
            if snapshot.exists():
                assert snapshot.read_bytes()==original
            else:
                snapshot.write_bytes(original)
            heading,remainder = original.split(b"\n\n",1)
            new = heading+b"\n\n"+entry.encode()+b"\n\n"+remainder
            temporary = ROOT/"tmp"/name
            temporary.write_bytes(new)
            temporary.chmod(p.stat().st_mode & 0o777)
            temporary.replace(p)
        else:
            assert entry.encode() in original and snapshot.exists(), name
        records[name] = dict(before_sha256=digest(snapshot),after_sha256=digest(p))
    return records


def main():
    audit = read(ROOT/"analysis"/"audit.json")
    assert audit["scoring_status"]=="PASS_E257_SCORING"
    assert audit["points"]==sum(audit["datasets"].values()) and audit["batches"]==2*audit["points"]
    assert sum(r["e255_byte_identical_points"] for r in audit["scoring"].values())==audit["points"]//9*4
    assert len((ROOT/"report.md").read_text().splitlines())<=100
    verify_charts()
    verify_csvs(audit)
    inputs = read(ROOT/"inputs.json")
    for old in (E255,E256):
        p = old/"seal.json"
        verify(p,inputs[str(p)])
    documents = update_docs(notes(audit))
    files = [*ROOT.glob("analysis/*"), *ROOT.glob("scripts/*"), ROOT/"report.md",ROOT/"experiment_history.md",
             ROOT/"protocol.md",ROOT/"inputs.json",ROOT/"execution_freeze.json",ROOT/"timing_complete.json",
             ROOT/"bin/audit_merge",
             *[ROOT/"data"/ds/"complete.json" for ds in DATASETS]]
    write(ROOT/"seal.json",dict(status="SEALED_E257",points=audit["points"],batches=audit["batches"],
                               frozen_documents=documents,files={str(f.relative_to(ROOT)):
                               dict(bytes=f.stat().st_size,sha256=digest(f)) for f in sorted(files)}))
    print("SEALED_E257",audit["points"],"points",audit["batches"],"batches",flush=True)


if __name__=="__main__":
    main()
