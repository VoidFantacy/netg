"""Score timed packets after the offline gate and both public suites are sealed."""
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING
from statistics import mean

from common import *

AN = ROOT/"analysis"
E183 = X/"20261017_gt10_residual_comprehensive_v1"
REPRESENTATIVE = {
    "coco": [(1,"98.5"),(1,"99"),(100,"97")],
    WEB: [(1,"84"),(100,"75.5")],
}
STAGES = ("route","main_search","res_lookup_dedup","res_score_merge")
PARITY = defaultdict(int)


def query_gt(c, spec):
    p=Path(spec["path"])
    assert digest(p)==spec["expected_sha256"]
    if spec["format"]=="ivecs":
        fmt=np.memmap(p,"<i4","r",shape=(spec["n"],101))
        assert (fmt[:,0]==100).all()
        gt=fmt[:,1:]
    else:
        gt=np.memmap(p,"<i8" if spec["format"]=="raw_i64" else "<i4","r",shape=(spec["n"],100))
    rows=np.fromfile(c["rows"],"<i4")
    assert len(rows)==c["eval_n"] and (np.diff(rows)>0).all() and 0<=rows[0]<=rows[-1]<len(gt)
    gt=np.asarray(gt[rows],dtype=np.int32)
    assert gt.min()>=0 and gt.max()<c["base"]["n"] and (np.diff(np.sort(gt,axis=1),axis=1)>0).all()
    return gt


def same_packet(new,old):
    for f in PACKET_FIELDS:
        assert (new/"raw"/f).read_bytes()==(old/"raw"/f).read_bytes(), (new,old,f)


def history_parity(ds,k,l,arm,d):
    if arm=="B64":
        old=E257/"data"/ds/f"K{k}_P{l}"/"Greedy64"
    elif arm in ("GT10","Mixed64"):
        classic=jread(E255/"configs"/f"{ds}.json")["metric_id"]==1
        base=E253 if classic else E255
        param=f"K{k}_L{l}" if classic else f"K{k}_P{l}"
        old=base/"data"/ds/param/arm
    else:
        return
    if (old/"raw"/PACKET_FIELDS[0]).is_file():
        same_packet(d,old)
        PARITY[f"{ds}:{arm}"]+=1


def actual_work(ids, main, routes, lookup, gt, nb):
    base_mask=hits(main,gt,nb)
    final_mask=hits(ids,gt,nb)
    added=lost=covered=evals=0
    miss=~membership(gt,member_keys(main,nb),nb)
    for i,(a,b,c) in enumerate(routes):
        start=set(main[i])
        candidate=set(lookup[a]) | set(lookup[b]) | set(lookup[c])
        candidate.difference_update(start)
        finish=set(ids[i])
        assert finish.issubset(start|candidate)
        added+=len(set(ids[i,final_mask[i]])-set(main[i,base_mask[i]]))
        lost+=len(set(main[i,base_mask[i]])-set(ids[i,final_mask[i]]))
        covered+=len(candidate.intersection(gt[i,miss[i]]))
        evals+=len(candidate)
    assert added-lost==int(final_mask.sum())-int(base_mask.sum())
    return dict(added_hits=added,lost_hits=lost,net_rescued_hits=added-lost,covered_misses=covered,
                main_misses=int(miss.sum()),exact_evals=evals,exact_evals_per_query=evals/len(main))


def score(ds,c,gt):
    nb,n=c["base"]["n"],c["eval_n"]
    bank = {arm:table_rows(t["path"],t["B"],hubs_for(c)) for arm,t in c["tables"].items()}
    points={}
    for group in c["schedule"]:
        k,l,name=group[0]["K"],group[0]["L"],group[0]["group"]
        main,main_r,_,_=point(path_for(c,name,"GT10",l),n,k,l,"GT10")
        data=[]
        for job in group:
            assert (job["K"],job["L"],job["group"])==(k,l,name)
            arm=job["arm"]
            d=path_for(c,name,arm,l)
            ret,route,sha,t=point(d,n,k,l,arm)
            assert np.array_equal(route,main_r),d
            history_parity(ds,k,l,arm,d)
            found=int(hits(ret,gt[:,:k],nb).sum())
            p=dict(dataset=NAMES[ds],dataset_key=ds,metric="raw-IP" if c["metric_id"]==0 else "squared-L2",
                   K=k,L=l,arm=arm,queries=n,hits=found,recall=found/(n*k),
                   qps_mean=mean(r["qps"] for r in t),qps_r1=t[0]["qps"],qps_r2=t[1]["qps"],
                   seconds_r1=t[0]["seconds"],seconds_r2=t[1]["seconds"],cpu=15,threads=1,sha256=sha)
            if l==200:
                if arm=="GT10":
                    p.update(added_hits=0,lost_hits=0,net_rescued_hits=0,covered_misses=0,
                             main_misses=n*k-found,exact_evals=0,exact_evals_per_query=0)
                else:
                    p.update(actual_work(ret,main,route,bank[arm],gt[:,:k],nb))
            points[k,l,arm]=p
            data.append(p)
        base=points[k,l,"GT10"]
        for p in data:
            p.update(recall_delta_pp_vs_GT10=100*(p["hits"]-base["hits"])/(n*k),
                     qps_delta_pct_vs_GT10=100*(p["qps_mean"]/base["qps_mean"]-1))
    return points


def compiler_cost(ds,arm):
    if arm=="GT10":
        return dict(table_bytes=0,compile_seconds=0,fit_events=0,fit_covered=0,table_postings=0)
    c=jread(ROOT/"models"/ds/arm/"complete.json")
    return dict(table_bytes=c["table_payload_bytes"],compile_seconds=c["seconds"],
                fit_events=c["fit_events"],fit_covered=c["fit_covered"],table_postings=c["postings"])


def qualifying(points,hit):
    return max((r for r in points if r["hits"]>=hit),key=lambda r:(r["qps_mean"],-r["L"]),default=None)


def targets(points, params, axis):
    groups=defaultdict(list)
    for p in points:
        groups[(p["dataset_key"],p["K"],p[axis])].append(p)
    result=[]
    for ds in A:
        for k,t in REPRESENTATIVE[ds]:
            n=groups[ds,k,params[0]][0]["queries"]
            cut=int((Decimal(t)*n*k/100).to_integral_value(rounding=ROUND_CEILING))
            base=qualifying(groups.get((ds,k,0),[]),cut)
            for value in params:
                pts=groups[ds,k,value]
                selected=qualifying(pts,cut)
                at200=next(r for r in pts if r["L"]==200)
                result.append(dict(dataset=NAMES[ds],dataset_key=ds,K=k,target_recall_pct=t,
                    target_hits=cut,**{axis:value},train_queries=at200["train_queries"],
                    status="reached" if selected else "unreached",L=selected["L"] if selected else "",
                    recall=selected["recall"] if selected else "",hits=selected["hits"] if selected else "",
                    qps_mean=selected["qps_mean"] if selected else "",
                    qps_r1=selected["qps_r1"] if selected else "",qps_r2=selected["qps_r2"] if selected else "",
                    qps_delta_pct_vs_GT10=100*(selected["qps_mean"]/base["qps_mean"]-1) if selected and base else "",
                    table_bytes=at200["table_bytes"],compile_seconds=at200["compile_seconds"],
                    L200_net_rescued_hits=at200["net_rescued_hits"],
                    L200_exact_evals_per_query=at200["exact_evals_per_query"]))
    return result


def sensitivity(p_by_ds):
    bp,np_ = [],[]
    for ds,grids in A.items():
        full=20096 if ds=="coco" else 24192
        for k,ls in grids.items():
            for l in ls:
                points=p_by_ds[ds]
                for b in B_VALUES:
                    arm="GT10" if b==0 else f"B{b}"
                    bp.append(dict(points[k,l,arm],B=b,train_queries=full if b else 0,**compiler_cost(ds,arm)))
                for n in [*PREFIXES,"Full"]:
                    arm="B64" if n=="Full" else f"N{n}"
                    np_.append(dict(points[k,l,arm],B=64,N_train=n,train_queries=full if n=="Full" else n,
                                    **compiler_cost(ds,arm)))
    bt=targets(bp,B_VALUES,"B")
    nt=targets(np_,[*PREFIXES,"Full"],"N_train")
    gt10={(r["dataset_key"],r["K"],r["target_hits"]):r for r in bt if r["B"]==0}
    for r in nt:
        control=gt10[r["dataset_key"],r["K"],r["target_hits"]]
        if r["qps_mean"] and control["qps_mean"]:
            r["qps_delta_pct_vs_GT10"]=100*(r["qps_mean"]/control["qps_mean"]-1)
    for label,p,t in (("B",bp,bt),("Ntrain",np_,nt)):
        write_csv(AN/f"sensitivity_{label}_points.csv",p)
        write_csv(AN/f"sensitivity_{label}_targets.csv",t)
    return bp,np_,bt,nt


def stages_for(ds,normal):
    c=jread(ROOT/"configs"/f"{ds}.profile.json")
    n=c["eval_n"]
    formal=jread(ROOT/"configs"/f"{ds}.formal.json")
    result=[]
    for group in c["schedule"]:
        for job in group:
            arm,k,l,name=job["arm"],job["K"],job["L"],job["group"]
            folder=path_for(c,name,arm,l)
            _,_,sha,reps=point(folder,n,k,l,arm,trace=True)
            same_packet(folder,path_for(formal,name,arm,l))
            ctrl=normal[k,l,arm]
            assert sha==ctrl["sha256"]
            meas=[np.fromfile(folder/f"stages{r}.f64","<f8").reshape(n,len(STAGES)) for r in range(2)]
            stages=np.concatenate(meas,axis=0)
            total=mean(r["seconds"] for r in reps)*1e6/n
            ref=1e6/ctrl["qps_mean"]
            mean_wall=mean(ctrl[f"seconds_r{rep}"] for rep in (1,2))*1e6/n
            sums=np.mean(stages,axis=0)
            assert total>=sum(sums)>0
            row=dict(dataset=NAMES[ds],dataset_key=ds,metric=ctrl["metric"],K=k,L=l,
                     method="GT10+Mixed64" if arm=="Mixed64" else "GT10+Greedy64",
                     queries=n,t_total_us=total,formal_total_us_from_qps=ref,formal_mean_wall_us=mean_wall,
                     formal_qps_mean=ctrl["qps_mean"],formal_qps_r1=ctrl["qps_r1"],formal_qps_r2=ctrl["qps_r2"],
                     total_delta_us_vs_formal_mean_wall=total-mean_wall,
                     total_delta_pct_vs_formal_qps=100*(total/ref-1),
                     net_rescued_hits=ctrl["net_rescued_hits"],exact_evals_per_query=ctrl["exact_evals_per_query"],
                     t_unassigned_us=total-float(sum(sums)),t_unassigned_pct=100*(total-sum(sums))/total,
                     t_total_us_r1=reps[0]["seconds"]*1e6/n,t_total_us_r2=reps[1]["seconds"]*1e6/n,
                     sha256=sha,threads=1,cpu=15)
            for idx,name in enumerate(STAGES):
                row.update({f"t_{name}_us":float(sums[idx]),f"t_{name}_pct":100*sums[idx]/total,
                            f"t_{name}_us_r1":float(meas[0][:,idx].mean()),
                            f"t_{name}_us_r2":float(meas[1][:,idx].mean()),
                            f"t_{name}_p95_us":float(np.percentile(stages[:,idx],95))})
            result.append(row)
    return result


def overhead(stages):
    costs={r["dataset"]:r for r in read_csv(sealed(E255,"analysis/index_overhead.csv")) if r["method"]=="GT10+Mixed64"}
    sections={(r["dataset_key"],r["method"],r["K"]):r for r in stages}
    result=[]
    for ds,name in NAMES.items():
        c=costs[name]
        build={k:float(v) if v else None for k,v in c.items() if k.startswith("offline_")}
        gt10=build["offline_gt10_profile_stage_s"]
        mixed_train=build["offline_Mixed64_train_stage_s"]
        sources=c["receipts"]
        if ds in A:
            origin=X/("20261123_coco_b64_multibudget_training_v1" if ds=="coco" else
                      "20261123_b64_multibudget_training_v1")
            # These native stage receipts contain all four historical teacher depths.
            teacher_log=origin/"logs"/"teacher.log"
            logs=[json.loads(line) for line in read(teacher_log).splitlines() if line.startswith('{"L":')]
            multi=sum(r["seconds"] for r in logs if r["L"] in (176,192,208))
            assert len(logs)==4 and multi>0
            sources+=" | "+str(teacher_log.relative_to(X.parent))
        else:
            multi=None
        legacy_teacher=build["offline_B32_teacher_s"]
        legacy_compile=build["offline_B32_compile_s"]
        mixed_compile=build["offline_Mixed64_compile_s"]
        # For E251/E252, roles.offline_seconds includes table compile and teacher runs.
        # For E243/E245 use recorded three-depth search sum plus separate compile.
        mixed_effective=mixed_train if mixed_train is not None else multi+mixed_compile
        plugin=sum(x for x in (gt10,legacy_teacher,legacy_compile,mixed_effective) if x is not None)
        row=dict(dataset=name,dataset_key=ds,metric=c["metric"],base_plus_NSG_MB=float(c["index_ram_MB"]),
                 base_MB=float(c["base_vector_ram_MB"]),NSG_graph_MB=float(c["graph_ram_MB"]),
                 plugin_total_MB=float(c["plugin_ram_MB"]),
                 plugin_pct_of_base_plus_NSG=100*float(c["plugin_ram_MB"])/float(c["index_ram_MB"]),
                 Mixed64_table_KB=int(c["Mixed64_table_bytes"])/1000,
                 B32_prefix_table_file_KB=int(c["B32_table_bytes"])/1000,
                 GT10_profile_MB=float(c["profile_ram_MB"]),GT10_micro_HNSW_MB=float(c["micro_hnsw_ram_MB"]),
                 offline_base_graph_build_s=build["offline_index_build_s"],offline_GT10_profile_stage_s=gt10,
                 offline_micro_HNSW_build_s=build["offline_micro_hnsw_build_s"],
                 offline_B32_teacher_s=legacy_teacher,offline_B32_compile_s=legacy_compile,
                 offline_Mixed64_compiler_s=mixed_compile,offline_Mixed64_three_depth_search_s=multi,
                 offline_Mixed64_full_stage_recorded_s=mixed_train,
                 offline_plugin_recorded_subtotal_s=plugin,
                 offline_system_recorded_subtotal_s=build["offline_index_build_s"]+plugin,
                 offline_subtotal_basis=("three-depth search + compile; additional training preparation unrecorded"
                     if mixed_train is None else "historical Mixed64 offline stage includes compilation"),
                 offline_profile_receipt_present=gt10 is not None,receipts=sources)
        for method,label in (("GT10+Mixed64","Mixed64"),("GT10+Greedy64","Greedy64")):
            if (ds,method,1) not in sections:
                continue
            if label=="Greedy64":
                build_receipt=E257/"models"/ds/"Greedy64"/"complete.json"
                row.update(Greedy64_table_KB=jread(build_receipt)["table_payload_bytes"]/1000,
                           offline_E257_Greedy64_compile_s=jread(build_receipt)["seconds"],
                           offline_E258_Greedy64_compile_s=compiler_cost(ds,"B64")["compile_seconds"],
                           Greedy64_receipt=str(build_receipt.relative_to(X.parent)))
            for k in (1,100):
                record=sections[ds,method,k]
                fields=[f"t_{stage}_{unit}" for stage in (*STAGES,"unassigned") for unit in ("us","pct")]
                fields += ["t_total_us","formal_total_us_from_qps","total_delta_pct_vs_formal_qps"]
                row.update({f"{label}_K{k}_{f}":record[f] for f in fields})
        result.append(row)
    write_csv(AN/"overhead_7datasets.csv",result)
    return result


def public_gate(p_by_ds):
    raw_fixed = read_csv(sealed(E255,"analysis/unified_targets.csv"))
    fixed=defaultdict(dict)
    for row in raw_fixed:
        fixed[(row["dataset"],int(row["K"]),int(row["target_hits"]),row["target_recall"])][row["method"]]=row
    assert len(fixed)==110 and all(len(arms)==6 for arms in fixed.values())
    decisions=jread(ROOT/"gate_freeze.json")["decisions"]
    ordered_fields=("dataset","dataset_key","decision","fit_queries","cal_queries",
                    "cal_miss_coverage","cal_rescues_per_query","cal_rescue_per_100_evals",
                    "cal_matched_cost_gain","cal_matched_cost_gain_pp","cal_matched_L",
                    "cal_greedy_total_us","cal_matched_gt10_us","cal_matched_budget_slack_us")
    ordered=[{key:r[key] for key in ordered_fields} | r for r in decisions.values()]
    write_csv(AN/"offline_gate_7datasets.csv",ordered)
    gate_rows=[]
    for ds,name in NAMES.items():
        decision=decisions[ds]["decision"]
        enabled=decision=="ENABLE"
        c=jread(E255/"configs"/f"{ds}.json")
        for (label,k,cut,target),baseline in fixed.items():
            if label!=name:
                continue
            selected={}
            for how in ("auto","gt10"):
                if enabled:
                    arm="FitGreedy64" if how=="auto" else "GT10"
                    pool=[p_by_ds[ds][k,l,arm] for l in c["grids"][str(k)]]
                    p=qualifying(pool,cut)
                    selected[how]=(dict(L=p["L"],recall=p["recall"],hits=p["hits"],
                                        qps_mean=p["qps_mean"],qps_r1=p["qps_r1"],qps_r2=p["qps_r2"])
                                   if p else {})
                else:
                    p=baseline["GT10"]
                    selected[how]=(dict(L=int(p["param_L_or_ef"]),recall=float(p["recall"]),
                         hits=round(float(p["recall"])*c["eval_n"]*k),qps_mean=float(p["qps_mean"]),
                         qps_r1=float(p["qps_r1"]),qps_r2=float(p["qps_r2"])) if p["status"]=="reached" else {})
            row=dict(dataset=name,dataset_key=ds,metric="raw-IP" if c["metric_id"]==0 else "squared-L2",
                 K=k,target_recall=target,target_hits=cut,decision=decision,
                 selected_arm="GT10+Greedy64 (80% fit)" if enabled else "GT10",
                 timing_source="E258" if enabled else baseline["GT10"]["timing_source"])
            for how,p in selected.items():
                row[f"{how}_status"]="reached" if p else "unreached"
                for key in ("L","recall","hits","qps_mean","qps_r1","qps_r2"):
                    row[f"{how}_{key}"]=p.get(key,"")
            a,g=selected["auto"],selected["gt10"]
            if a and g:
                row["qps_delta_pct_vs_GT10"]=100*(a["qps_mean"]/g["qps_mean"]-1)
                row["qps_slow_vs_GT10_fast_pct"]=100*(min(a["qps_r1"],a["qps_r2"])/max(g["qps_r1"],g["qps_r2"])-1)
            for method in ("NSG","GATE","HNSW","GT10+B32","GT10+Mixed64"):
                label=method.replace("GT10+","")
                r=baseline[method]
                row[f"E255_{label}_qps"]=r["qps_mean"]
                row[f"E255_{label}_L_or_ef"]=r["param_L_or_ef"]
                row[f"E255_{label}_status"]=r["status"]
                if a and r["qps_mean"]:
                    row[f"qps_delta_pct_vs_E255_{label}"]=100*(a["qps_mean"]/float(r["qps_mean"])-1)
            gate_rows.append(row)
    assert len(gate_rows)==110
    write_csv(AN/"auto_gated_targets_110.csv",gate_rows)
    sweep=[dict(dataset=NAMES[ds],dataset_key=ds,**r) for ds in NAMES
           for r in jread(ROOT/"models"/ds/"cal_sweep.json")]
    write_csv(AN/"offline_gate_calibration_points.csv",sweep)
    return gate_rows


def main():
    receipt=jread(ROOT/"timing_complete.json")
    assert not receipt["public_gt_reads"] and receipt["stage_points"]==18
    specs=jread(E213/"gt_eval.json")|jread(E252/"configs/score.json")["truth"]
    points={}
    stages=[]
    for ds in NAMES:
        c=jread(ROOT/"configs"/f"{ds}.formal.json")
        gt=query_gt(c,specs[ds])
        points[ds]=score(ds,c,gt)
        assert len(points[ds])==receipt["normal"][ds]
        stages.extend(stages_for(ds,points[ds]))
        print(ds,len(points[ds]),flush=True)
    assert len(stages)==18 and len({(r["dataset_key"],r["K"],r["method"]) for r in stages})==18
    write_csv(AN/"stage_latency_breakdown.csv",stages)
    overhead(stages)
    bp,np_,bt,nt=sensitivity(points)
    g=public_gate(points)
    assert (len(bp),len(np_),len(bt),len(nt),len(g))==(392,245,40,25,110)
    jwrite(AN/"audit.json",dict(receipt,public_packet_sha_checks=receipt["formal_points"],
               E255_E253_E257_byte_parity=dict(PARITY),profile_packet_parity=len(stages),
               sensitivity_B_points=len(bp),sensitivity_N_points=len(np_),fixed_targets=len(g),
               status="PASS_E258_SCORING"))

if __name__=="__main__":
    main()
