"""Validate the deliverables, write the detailed experiment index, and seal E258."""
from collections import Counter
from math import isclose

from common import *

AN=ROOT/"analysis"
REPO=X.parent
NAME="E258_sensitivity_overhead_gate_v1"
REL=ROOT.relative_to(REPO)


def validate():
    timing=jread(ROOT/"timing_complete.json")
    audit=jread(AN/"audit.json")
    assert audit["status"]=="PASS_E258_SCORING" and timing["formal_points"]==audit["public_packet_sha_checks"]
    assert (ROOT/"source_before"/"offline_gate_7datasets.prepublic.csv").stat().st_mtime_ns <= jread_info_gate_first_formal()
    for suffix,axis,values in (("B","B",len(B_VALUES)),("Ntrain","N_train",len(PREFIXES)+1)):
        rows=read_csv(AN/f"sensitivity_{suffix}_points.csv")
        targets=read_csv(AN/f"sensitivity_{suffix}_targets.csv")
        seen=set()
        for r in rows:
            key=(r["dataset_key"],int(r["K"]),int(r["L"]),r[axis])
            assert key not in seen and key[2] in A[key[0]][key[1]] and r["queries"]=="3072"
            assert (r["cpu"],r["threads"])==("15","1")
            if key[2]==200:
                assert int(r["net_rescued_hits"])==int(r["added_hits"])-int(r["lost_hits"])
                assert 0<=int(r["exact_evals"])<=3072*3*int(r["B"])
            assert isclose(float(r["qps_mean"]),.5*(float(r["qps_r1"])+float(r["qps_r2"])))
            seen.add(key)
        assert len(seen)==values*sum(len(g) for grid in A.values() for g in grid.values())
        for t in targets:
            subset=[r for r in rows if (r["dataset_key"],r["K"],r[axis])==(t["dataset_key"],t["K"],t[axis])]
            qualified=[r for r in subset if int(r["hits"])>=int(t["target_hits"])]
            if qualified:
                best=max(qualified,key=lambda p:(float(p["qps_mean"]),-int(p["L"])))
                assert t["status"]=="reached" and best["L"]==t["L"] and best["qps_mean"]==t["qps_mean"]
            else:
                assert t["status"]=="unreached" and not t["qps_mean"]
    stage=read_csv(AN/"stage_latency_breakdown.csv")
    assert len(stage)==18 and audit["profile_packet_parity"]==18
    for r in stage:
        names=("route","main_search","res_lookup_dedup","res_score_merge","unassigned")
        assert isclose(sum(float(r[f"t_{name}_us"]) for name in names),float(r["t_total_us"]))
        assert isclose(sum(float(r[f"t_{name}_pct"]) for name in names),100.)
        assert isclose(float(r["formal_total_us_from_qps"]),1e6/float(r["formal_qps_mean"]))
    assert len(read_csv(AN/"overhead_7datasets.csv"))==7
    gate=read_csv(AN/"offline_gate_7datasets.csv")
    assert len(gate)==7 and set(r["dataset_key"] for r in gate)==set(NAMES)
    freeze=jread(ROOT/"gate_freeze.json")
    assert freeze["public_reads"]==0
    for r in gate:
        ds=r["dataset_key"]
        assert int(r["fit_queries"])==4*int(r["train_queries"])//5
        assert int(r["cal_queries"])+int(r["fit_queries"])==int(r["train_queries"])
        assert float(r["cal_matched_gt10_us"])<=float(r["cal_greedy_total_us"])
        locked=freeze["decisions"][ds]
        assert locked["decision"]==r["decision"]
        sweep=jread(ROOT/"models"/ds/"cal_sweep.json")
        q64=next(row for row in sweep if row["arm"]=="FitGreedy64")
        base=[row for row in sweep if row["arm"]=="GT10" and row["us"]<=q64["us"]]
        match=max(base,key=lambda p:p["L"])
        assert match["L"]==int(r["cal_matched_L"])
        assert q64["hits"]-match["hits"]==int(r["cal_matched_cost_gain_hits"])
        assert ("ENABLE" if q64["hits"]>match["hits"] else "DISABLE")==r["decision"]
        split=ROOT/"models"/ds/"split"
        fit=np.fromfile(split/"fit.rows.i32","<i4")
        cal=np.fromfile(split/"cal.rows.i32","<i4")
        assert np.array_equal(np.sort(np.concatenate((fit,cal))),np.arange(len(fit)+len(cal)))
        assert digest(split/"fit.rows.i32")==locked["sha256_fit_rows"]
        assert digest(split/"cal.rows.i32")==locked["sha256_cal_rows"]
        for suffix in ("ids.i32","counts.i8"):
            prefix=suffix.split(".")[0]
            bank=ROOT/"models"/ds/"FitGreedy64"/f"B64.{suffix}"
            assert digest(bank)==locked[f"sha256_fit_model_{prefix}"]
    agg=read_csv(AN/"auto_gated_targets_110.csv")
    key=lambda r:(r["dataset"],int(r["K"]),int(r["target_hits"]),float(r["target_recall"]))
    fixed=read_csv(sealed(E255,"analysis/unified_targets.csv"))
    assert len(agg)==110 and {key(r) for r in agg}=={key(r) for r in fixed}
    for r in agg:
        assert r["decision"]==freeze["decisions"][r["dataset_key"]]["decision"]
        if r["decision"]=="DISABLE":
            assert r["auto_qps_mean"]==r["gt10_qps_mean"] and r["auto_L"]==r["gt10_L"]
        for method in ("gt10","auto"):
            if r[f"{method}_status"]=="reached":
                assert int(r[f"{method}_hits"])>=int(r["target_hits"])
    report=read(ROOT/"report.md").splitlines()
    assert len(report)<=110 and sum(row.startswith("| --- |") for row in report)==4
    return timing,jread(AN/"auto_gate_summary.json")


def jread_info_gate_first_formal():
    gate=ROOT/"gate_freeze.json"
    public_configs=list((ROOT/"configs").glob("*.formal.json"))
    earliest=min(p.stat().st_mtime_ns for p in public_configs)
    assert gate.stat().st_mtime_ns < earliest
    return earliest


def sync_and_seal(timing,agg):
    if (ROOT/"seal.json").exists():
        raise RuntimeError("E258 seal already exists")
    n=timing["formal_points"]
    gates=jread(ROOT/"gate_freeze.json")["decisions"]
    enable="、".join(agg["enable"]) or "无"
    disable="、".join(agg["disable"]) or "无"
    details=[
        "# E258 论文第三批收官实验",
        "",
        "A 沿用 E257 两集 raw-IP、冻结图和 GT10/SPAN4、两集各 3,072 条公开测试窗及原 L176/192/208 K100 漏点。"
        "单阶段 GreedyB 从空表按同一边际覆盖与打平规则编译。Full/B64 两条敏感性轴共享实测，重编结果与 E257 逐字一致。"
        "表容量和训练查询规模的同 L、真实达标点、实际救损、精算数和编译成本见逐点 CSV。",
        "",
        "B 七集固定 L200 真 K1/K100，Mixed64 源表沿用 E255，COCO/WebVid 另测 Greedy64。"
        "经独立 CPU15 分段进程采集，每次仍保留输出全墙钟，四阶段和余项分别保留。"
        "raw-IP 主核为 SPAN4，经典平方 L2 复用 E253 原生标量精算和严格合并。",
        "",
        "C 用确定性 80/20 训练角色切分，只用实际 L200/K100 fit 漏点编 Greedy32/64。"
        "匹配校准端到端均值时延内最大的已测纯 GT10 L，Greedy64 校准 Recall 差为正则开。"
        "COCO 用原始残差角色的 16K 文件。首个准备尝试由打包校验读到 COCO 公开池扩展行，已留原日志，"
        "整套 COCO fit/cal 自原始独立文件重跑。正式使用重跑结果。C 的最终全部决策、表文件和分割散列早于公开评分和查询加载。",
        "",
        f"开启 {enable}，关闭 {disable}，预期符合 {agg['expected_match']}/7。"
        f"110 个固定门槛 Auto-Gated 和 GT10 分别达标 {agg['auto_reached']}、{agg['gt10_reached']} 个。"
        f"共同达标 {agg['both']} 个，均值更快 {agg['wins']} 个、慢遍仍快 {agg['slow_wins']} 个。"
        "开集使用 fit-only 实表及同期 GT10，关集曲线等于 E255 封存 GT10。",
        "",
        f"正常 {n} 点、{2*n} 批，独立分段 {timing['stage_points']} 点。"
        "每正式点两轮返回 SHA 一致，另核适用 E253/E255/E257 四字段及分段/正常逐字等价。"
        "本轮是独立论文实验，无生产合并。",
        "",
        "[精简报告](report.md) · [协议](protocol.md) · [输入](inputs.json) · [开关冻结](gate_freeze.json) · "
        "[计时记录](timing_complete.json) · [评分核验](analysis/audit.json)",
    ]
    (ROOT/"experiment_history.md").write_text("\n".join(details)+"\n")
    snippets={
        "s-experiment.md":(
            f"2026-12-08 完成 [{NAME}]({REL}/experiment_history.md)。WebVid 2.5M/COCO 容量与训练规模敏感性，"
            f"七集 L200 分段及训练集离线启用判据。正常 {n} 点、{2*n} 批，独立分段 {timing['stage_points']} 点。"
            f"Auto-Gated 评估全部 110 个 E255 门槛。[报告与 CSV]({REL}/report.md)。"),
        "summary.md":(
            f"[{NAME}]({REL}/report.md) 完成两集敏感性、七集独立分段及离线启用验证。"
            f"校准开 {enable}，关 {disable}（预期 {agg['expected_match']}/7）。"
            f"110 个 E255 门槛中 Auto-Gated 达标 {agg['auto_reached']} 个，纯 GT10 {agg['gt10_reached']} 个。"
            f"共同达标中 {agg['wins']}/{agg['both']} 个均值更快，{agg['slow_wins']} 个慢遍仍快。"
            f"真 K1/K100 共 {n} 个正常测点及 {timing['stage_points']} 个独立分段点。"),
    }
    docs={}
    for name,note in snippets.items():
        p=REPO/name
        before=ROOT/"source_before"/name
        original=p.read_bytes()
        before.write_bytes(original)
        heading,body=original.decode().split("\n",1)
        updated=heading+"\n\n"+note+"\n"+body
        tmp=ROOT/"tmp"/(name+".closeout")
        tmp.write_text(updated)
        tmp.replace(p)
        docs[name]={"before":digest(before),"after":digest(p)}
    candidates = [ROOT/"inputs.json",ROOT/"gate_freeze.json",ROOT/"timing_complete.json",
        ROOT/"protocol.md",ROOT/"report.md",ROOT/"experiment_history.md",ROOT/"first_attempt"/"README.md"]
    for dirname in ("analysis","bin","src","scripts","configs","models","source_before"):
        candidates.extend(p for p in (ROOT/dirname).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    # Check receipt hashes as well as the output hashes already stored in every native round.
    candidates.extend((ROOT/"data").rglob("*.json"))
    candidates.extend((ROOT/"data").rglob("stages*.f64"))
    files={str(p.relative_to(ROOT)):dict(bytes=p.stat().st_size,sha256=digest(p)) for p in sorted(set(candidates))}
    lock(ROOT/"seal.json",dict(status="SEALED_E258",formal_points=n,formal_batches=2*n,
          stages=timing["stage_points"],fixed_targets=110,decisions={d:r["decision"] for d,r in gates.items()},
          root_docs=docs,files=files))
    print(f"SEALED_E258  {n} public points, {timing['stage_points']} profiled points, 110 fixed targets",flush=True)


if __name__=="__main__":
    sync_and_seal(*validate())
