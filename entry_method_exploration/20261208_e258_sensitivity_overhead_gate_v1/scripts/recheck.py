"""Measure adjacent normal/profile processes for the datasets with the largest wall shift."""
import fcntl
from statistics import mean

from analyze import same_packet
from run import invoke
from common import *

AN = ROOT/"analysis"


def check_timing():
    measurements={}
    for ds,order in (("coco",("normal","profile")),("flickr30k",("profile","normal"))):
        old=jread(ROOT/"configs"/f"{ds}.profile.json")
        normal_reference=jread(ROOT/"configs"/f"{ds}.formal.json")
        for mode in order:
            c=dict(old, output_dir=str(ROOT/"data"/ds/f"overhead_recheck_{mode}"))
            invoke(mode,f"{ds}.overhead_recheck_{mode}",c)
        n=old["eval_n"]
        for group in old["schedule"]:
            for job in group:
                k,l,arm,name=job["K"],job["L"],job["arm"],job["group"]
                wall={}
                for mode in order:
                    c=dict(old, output_dir=str(ROOT/"data"/ds/f"overhead_recheck_{mode}"))
                    folder=path_for(c,name,arm,l)
                    _,_,sha,receipt=point(folder,n,k,l,arm,trace=mode=="profile")
                    same_packet(folder,path_for(normal_reference,name,arm,l))
                    wall[mode]=mean(r["seconds"] for r in receipt)*1e6/n
                method="GT10+Mixed64" if arm=="Mixed64" else "GT10+Greedy64"
                measurements[ds,k,method]=dict(
                    adjacent_recheck_normal_mean_us=wall["normal"],
                    adjacent_recheck_profile_mean_us=wall["profile"],
                    adjacent_recheck_profile_vs_normal_pct=100*(wall["profile"]/wall["normal"]-1))
    assert len(measurements)==6
    rows=read_csv(AN/"stage_latency_breakdown.csv")
    for r in rows:
        r.update(measurements.get((r["dataset_key"],int(r["K"]),r["method"]),{}))
    write_csv(AN/"stage_latency_breakdown.csv",rows)
    overhead=read_csv(AN/"overhead_7datasets.csv")
    for r in overhead:
        for k in (1,100):
            for method in ("Mixed64","Greedy64"):
                check=measurements.get((r["dataset_key"],k,"GT10+"+method))
                if check:
                    r.update({f"{method}_K{k}_{f}":value for f,value in check.items()})
    write_csv(AN/"overhead_7datasets.csv",overhead)
    audit=jread(AN/"audit.json")
    jwrite(AN/"audit.json",dict(audit,adjacent_recheck_pairs=6,adjacent_recheck_batches=24,
              adjacent_recheck_packet_parity=12,
              adjacent_recheck_min_pct=min(r["adjacent_recheck_profile_vs_normal_pct"] for r in measurements.values()),
              adjacent_recheck_max_pct=max(r["adjacent_recheck_profile_vs_normal_pct"] for r in measurements.values())))


if __name__=="__main__":
    with (ROOT/"run.lock").open("a") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        check_timing()
