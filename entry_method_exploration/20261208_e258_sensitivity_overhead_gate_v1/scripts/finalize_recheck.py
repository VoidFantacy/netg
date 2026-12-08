from closeout import validate
from deliver import plot_latency_gate, report
from common import *

AN=ROOT/"analysis"
archive=ROOT/"source_before"/"overhead_recheck"

source=jread(archive/"seal.json")
current=jread(ROOT/"seal.json")
assert current==source and source["status"]=="SEALED_E258"

s=read_csv(AN/"stage_latency_breakdown.csv")
o=read_csv(AN/"overhead_7datasets.csv")
g=read_csv(AN/"offline_gate_7datasets.csv")
a=jread(AN/"audit.json")
assert a["adjacent_recheck_pairs"]==6 and a["adjacent_recheck_batches"]==24
assert sum(bool(r.get("adjacent_recheck_profile_vs_normal_pct")) for r in s)==6
plot_latency_gate(s,g)
report(read_csv(AN/"sensitivity_B_targets.csv"),read_csv(AN/"sensitivity_Ntrain_targets.csv"),s,g,o,
       read_csv(AN/"auto_gated_targets_110.csv"))
validate()
hist=ROOT/"experiment_history.md"
hist.write_text(read(hist)+"\nCOCO 与 Flickr30k 的 6 个配置另做相邻进程正常/分段复核，共 24 批。"
                "12 个诊断点与正式原生包逐字一致。原正式 QPS 与原分段值保留，另列相邻进程时延差。\n")
new_or_revised=["protocol.md","report.md","experiment_history.md","scripts/deliver.py","scripts/recheck.py",
                "scripts/finalize_recheck.py","analysis/audit.json","analysis/stage_latency_breakdown.csv",
                "analysis/overhead_7datasets.csv","analysis/fig_latency_breakdown_and_gate.pdf",
                "analysis/fig_latency_breakdown_and_gate.png","logs/recheck.log"]
add=[ROOT/p for p in new_or_revised]
add.extend((ROOT/"configs").glob("*overhead_recheck*"))
add.extend(archive.iterdir())
for dir in (ROOT/"data/coco",ROOT/"data/flickr30k"):
    for folder in dir.glob("overhead_recheck_*"):
        add.extend(folder.rglob("*.json"))
        add.extend(folder.rglob("stages*.f64"))
files=current["files"]
for p in add:
    files[str(p.relative_to(ROOT))]={"bytes":p.stat().st_size,"sha256":digest(p)}
for path,expected in files.items():
    p=ROOT/path
    assert p.stat().st_size==expected["bytes"] and digest(p)==expected["sha256"],path
current.update(delivery_revision=2,adjacent_recheck_pairs=6,adjacent_recheck_batches=24,
               earlier_seal=str((archive/"seal.json").relative_to(ROOT)))
jwrite(ROOT/"seal.json",current)
print("PASS_E258_FINAL_DELIVERY",flush=True)
