"""Serial driver. The offline gate receives no test inputs."""
import fcntl
import subprocess
import sys
import time

from common import *


def invoke(mode, name, c):
    config = ROOT/"configs"/f"{name}.json"
    lock(config, c)
    if (Path(c["output_dir"])/"complete.json").exists():
        return
    log = ROOT/"logs"/f"{name}.{time.time_ns()}.log"
    print(name, flush=True)
    with log.open("w") as f:
        subprocess.run(["taskset","-c","15",str(ROOT/"bin/benchmark"),mode,str(config)],
                       env=ENV, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=True)


def config(ds):
    frozen = jread(E255/"configs"/f"{ds}.json")
    allowed = ("base","index","metric_id","router","table","cpu","threads")
    return {k:frozen[k] for k in allowed}


def jobs(k, ls_arms, group):
    return [dict(K=k,L=l,arm=arm,group=group) for l,arm in ls_arms]


def train_origin(ds):
    if ds=="coco":
        e183 = X/"20261017_gt10_residual_comprehensive_v1"
        t=jread(e183/"configs/coco.teacher.json")
        g=jread(e183/"configs/coco.compile.json")["train_gt"]
        assert t["queries"]["n"]==g["n"]==16000 and g["format"]=="raw_i64"
        return Path(t["queries"]["path"]),Path(g["path"]),e183/"configs/coco.compile.json",16000
    if ds==WEB:
        origin = X/"20261123_b64_multibudget_training_v1"
        return (sealed(origin,"models/train/queries.f32"),sealed(origin,"models/train/gt.i32"),
                sealed(origin,"models/train/roles.json"),24192)
    origin = E251 if ds in ("flickr30k",YDX) else E252
    return (sealed(origin,f"models/{ds}/train.f32"),sealed(origin,f"models/{ds}/train.gt.i32"),
            sealed(origin,f"models/{ds}/roles.json"),None)


def split(ds,c):
    folder = ROOT/"models"/ds/"split"
    folder.mkdir(parents=True,exist_ok=True)
    q_path, gt_path, roles, n = train_origin(ds)
    d = c["base"]["d"]
    n = n or q_path.stat().st_size//(d*4)
    q = np.memmap(q_path,"<f4","r",shape=(n,d))
    gt = np.memmap(gt_path,"<i8" if ds=="coco" else "<i4","r",shape=(n,100))
    # Restrict splits by exact query identity and otherwise preserve the fixed row permutation.
    perm = np.random.Generator(np.random.PCG64(258)).permutation(n)
    fit, cal = [np.sort(v) for v in np.split(perm,[4*n//5])]
    overlap = {q[i].tobytes() for i in fit}.intersection(q[i].tobytes() for i in cal)
    assert not overlap, (ds,len(overlap))
    if ds in ("coco","flickr30k"):
        p = c["base"]["path"]
        prepared = Path(p).parent
        groups = np.fromfile(prepared/"source_group_ids.i64","<i8")
        ids = np.fromfile(prepared/"residual.source_rows.i64","<i8")[:16000]
        if ds=="flickr30k":
            extra = np.fromfile(E251/"models/flickr30k/extra_rows.i32","<i4")
            profile = np.fromfile(prepared/"profile.source_rows.i64","<i8")
            ids = np.concatenate((ids,profile[extra]))
        assert ids.size==n and not set(groups[ids[fit]]) & set(groups[ids[cal]]), ds
    for label, rows in (("fit",fit),("cal",cal)):
        for name,data in (("queries.f32",q[rows]),("gt.i32",gt[rows].astype("<i4")),("rows.i32",rows.astype("<i4"))):
            path = folder/f"{label}.{name}"
            if path.exists():
                assert path.read_bytes()==data.tobytes()
            else:
                data.tofile(path)
    lock(folder/"roles.json",dict(train_queries=str(q_path),train_gt=str(gt_path),role_receipt=str(roles),train_queries_sha256=digest(q_path),train_gt_sha256=digest(gt_path),
             train_n=n,fit_n=len(fit),cal_n=len(cal),seed=258,fit_cal_byte_overlap=0,public_input_reads=0))
    return folder,len(fit),len(cal)


def training_config(c, folder, label, n):
    return dict(c,queries=dict(path=str(folder/f"{label}.queries.f32"),format="raw_f32",
                               n=n,d=c["base"]["d"]),eval_n=n)


def events(folder, q, targets, routes, info):
    folder.mkdir(parents=True,exist_ok=True)
    for name,values in (("token_queries.i32",q),("token_targets.i32",targets),("routes.i32",routes)):
        path=folder/name
        values=np.asarray(values,dtype="<i4")
        if path.exists():
            assert path.read_bytes()==values.tobytes(), path
        else:
            values.tofile(path)
    lock(folder/"complete.json",info)


def compile_bank(ds,c,arm,b,event_dir,hubs_path):
    bank = ROOT/"models"/ds/arm
    invoke("compile",f"{ds}.{arm}.compile",dict(base_n=c["base"]["n"],capacity=b,
            events=str(event_dir),hubs=str(hubs_path),method=arm,objective="greedy",output_dir=str(bank)))
    return dict(B=b,path=str(bank))


def save_hubs(ds,c):
    path=ROOT/"models"/ds/"hubs.i32"
    path.parent.mkdir(parents=True,exist_ok=True)
    values=hubs_for(c)
    if path.exists():
        assert path.read_bytes()==values.tobytes()
    else:
        values.tofile(path)
    return path


def gate_metrics(c, nfit, ncal, truth, fit_wall):
    nb = c["base"]["n"]
    values = {}
    for row in c["schedule"][0]:
        k,l,arm = row["K"],row["L"],row["arm"]
        ret,routes,sha,receipts = point(path_for(c,"K100",arm,l),ncal,k,l,arm)
        masks = hits(ret,truth,nb)
        values[(arm,l)] = (ret,routes,int(masks.sum()),[r["seconds"]/ncal*1e6 for r in receipts])
    main,route,base_hits,_ = values[("GT10",200)]
    miss_mask = ~membership(truth,member_keys(main,nb),nb)
    misses = int(miss_mask.sum())
    n = ncal*100
    res = dict(fit_queries=nfit,cal_queries=ncal,cal_misses=misses,fit_teacher_seconds=fit_wall)
    sweep = {}
    for (arm,l),(_,_,found,times) in values.items():
        sweep[(arm,l)] = dict(arm=arm,L=l,recall=found/n,hits=found,us=np.mean(times),us_r1=times[0],us_r2=times[1])
    for cap in (32,64):
        arm=f"FitGreedy{cap}"
        ret,routes,found,lat = values[(arm,200)]
        assert np.array_equal(routes,route)
        rows=table_rows(c["tables"][arm]["path"],cap,hubs_for(c))
        covered=evals=0
        for i,(a,b,h) in enumerate(routes):
            candidates=set(rows[a]) | set(rows[b]) | set(rows[h])
            candidates.difference_update(main[i])
            evals+=len(candidates)
            covered+=len(candidates.intersection(truth[i,miss_mask[i]]))
            assert set(ret[i]).issubset(candidates.union(main[i]))
        budget = float(np.mean(lat))
        affordable = [l for l in CAL_GRID if sweep["GT10",l]["us"]<=budget]
        assert affordable, (arm,budget,sweep["GT10",192])
        matched = max(affordable)
        baseline = sweep["GT10",matched]
        above = next((sweep["GT10",l] for l in CAL_GRID if l>matched),None)
        assert matched < max(CAL_GRID), (arm,budget)
        gain = found-baseline["hits"]
        record=dict(cal_miss_coverage=covered/misses if misses else 0,
             cal_covered_missing_members=covered,cal_rescues_per_query=covered/ncal,
             cal_net_rescues_per_query=(found-base_hits)/ncal,
             cal_rescue_per_100_evals=100*covered/evals if evals else 0,
             cal_exact_evals=evals,cal_exact_evals_per_query=evals/ncal,
             cal_greedy_recall=found/n,cal_gt10_l200_recall=base_hits/n,
             cal_greedy_total_us=budget,cal_matched_L=matched,cal_matched_gt10_us=baseline["us"],
             cal_matched_budget_slack_us=budget-baseline["us"],cal_matched_gt10_recall=baseline["recall"],
             cal_matched_cost_gain=gain/n,cal_matched_cost_gain_pp=100*gain/n,
             cal_matched_cost_gain_hits=gain,cal_next_L=above["L"],cal_next_gt10_us=above["us"],
             cal_gain_vs_next_L_pp=100*(found-above["hits"])/n,
             table_compile_seconds=jread(Path(c["tables"][arm]["path"])/"complete.json")["seconds"],
             decision="ENABLE" if gain>0 else "DISABLE")
        if cap==64:
            res.update(record)
        else:
            res.update({f"greedy32_{k}":v for k,v in record.items()})
    return res,list(sweep.values())


def offline_gate():
    all_gates={}
    for phase,ds in enumerate(NAMES):
        done=ROOT/"models"/ds/"gate.json"
        if done.exists():
            all_gates[ds]=jread(done)
            continue
        c=config(ds)
        folder,nfit,ncal=split(ds,c)
        root=ROOT/"models"/ds
        label_path=save_hubs(ds,c)
        teacher=dict(training_config(c,folder,"fit",nfit),tables={},rounds=1,
                       output_dir=str(ROOT/"data"/ds/"fit"),schedule=[jobs(100,[(200,"GT10")],"K100")])
        invoke("normal",f"{ds}.fit",teacher)
        main,route,_,rep=point(path_for(teacher,"K100","GT10",200),nfit,100,200,"GT10",1)
        truth=np.fromfile(folder/"fit.gt.i32","<i4").reshape(nfit,100)
        assert truth.min()>=0 and truth.max()<c["base"]["n"]
        assert (np.diff(np.sort(truth,axis=1),axis=1)>0).all()
        miss=~membership(truth,member_keys(main,c["base"]["n"]),c["base"]["n"])
        qi,ri=np.nonzero(miss)
        event_root=root/"fit_events"
        events(event_root,qi,truth[qi,ri],route,dict(K=100,L=200,fit_n=nfit,miss_events=len(qi)))
        tables={f"FitGreedy{b}":compile_bank(ds,c,f"FitGreedy{b}",b,event_root,label_path) for b in (32,64)}
        order=[(l,"GT10") for l in CAL_GRID[:2]]+[(200,"FitGreedy32"),(200,"FitGreedy64")]
        order += [(l,"GT10") for l in CAL_GRID[2:]]
        order=order[phase:]+order[:phase]
        cal=dict(training_config(c,folder,"cal",ncal),tables=tables,output_dir=str(ROOT/"data"/ds/"cal"),
                 schedule=[jobs(100,order,"K100")])
        invoke("normal",f"{ds}.cal",cal)
        truth=np.fromfile(folder/"cal.gt.i32","<i4").reshape(ncal,100)
        assert (np.diff(np.sort(truth,axis=1),axis=1)>0).all()
        result,sweep=gate_metrics(cal,nfit,ncal,truth,rep[0]["seconds"])
        result.update(dataset=NAMES[ds],dataset_key=ds,train_queries=nfit+ncal,
                 fit_miss_events=len(qi),sha256_fit_rows=digest(folder/"fit.rows.i32"),
                 sha256_cal_rows=digest(folder/"cal.rows.i32"),sha256_fit_labels=digest(folder/"fit.gt.i32"),
                 sha256_cal_labels=digest(folder/"cal.gt.i32"),
                 sha256_fit_model_ids=digest(Path(tables["FitGreedy64"]["path"])/"B64.ids.i32"),
                 sha256_fit_model_counts=digest(Path(tables["FitGreedy64"]["path"])/"B64.counts.i8"),
                 public_reads=0)
        lock(root/"cal_sweep.json",sweep)
        lock(done,result)
        all_gates[ds]=result
        print(ds,result["decision"],result["cal_matched_L"],result["cal_matched_cost_gain_pp"],flush=True)
    lock(ROOT/"gate_freeze.json",dict(rule="largest strictly budget-feasible measured L; gain > 0",
                 public_reads=0,decisions=all_gates))
    write_csv(ROOT/"analysis"/"offline_gate_7datasets.csv",list(all_gates.values()))


def sensitivity_tables(ds,c):
    source=E257/"models"/ds/"gt10_events"
    freeze=jread(sealed(E257,"execution_freeze.json"))
    def frozen(path):
        assert digest(path)==freeze[str(path.relative_to(E257))]["sha256"],path
        return path
    for name in ("token_queries.i32","token_targets.i32","routes.i32"):
        frozen(source/name)
    frozen(source.parent/"gt10_hubs.i32")
    full={"coco":20096,WEB:24192}[ds]
    q,target,route = [np.fromfile(source/name,"<i4") for name in
                     ("token_queries.i32","token_targets.i32","routes.i32")]
    assert len(route)==3*full*3 and len(q)==len(target)
    routes=route.reshape(3,full,3)
    assert np.array_equal(routes[0],routes[1]) and np.array_equal(routes[0],routes[2])
    root=ROOT/"models"/ds
    label=save_hubs(ds,c)
    assert label.read_bytes()==(source.parent/"gt10_hubs.i32").read_bytes()
    tables={}
    for n in [*PREFIXES,full]:
        source_n=root/f"events_N{n}"
        take=q%full<n
        events(source_n,q[take]//full*n+q[take]%full,target[take],routes[:,:n,:],
               dict(train_n=n,depths=[176,192,208],events=int(take.sum()),
                    parent_hashes={name:digest(source/name) for name in
                                   ("token_queries.i32","token_targets.i32","routes.i32")}))
        values=B_VALUES[1:] if n==full else [64]
        for b in values:
            arm=f"B{b}" if n==full else f"N{n}"
            tables[arm]=compile_bank(ds,c,arm,b,source_n,label)
    for name in ("B64.ids.i32","B64.counts.i8"):
        assert (root/"B64"/name).read_bytes()==frozen(E257/f"models/{ds}/Greedy64/{name}").read_bytes()
    return tables


def formal():
    gate=jread(ROOT/"gate_freeze.json")["decisions"]
    counts={}
    for ds in NAMES:
        existing=jread(E255/"configs"/f"{ds}.json")
        c={k:existing[k] for k in ("base","index","metric_id","router","table","cpu","threads",
                                    "queries","rows","eval_n")}
        enabled=gate[ds]["decision"]=="ENABLE"
        source=Path(existing["mixed_pool"])
        tables=dict(Mixed64=dict(B=64,path=str(source)))
        if ds in A:
            tables.update(sensitivity_tables(ds,c))
        if enabled:
            bank=ROOT/"models"/ds/"FitGreedy64"
            assert digest(bank/"B64.ids.i32")==gate[ds]["sha256_fit_model_ids"]
            assert digest(bank/"B64.counts.i8")==gate[ds]["sha256_fit_model_counts"]
            tables["FitGreedy64"]=dict(B=64,path=str(bank))
        schedule=[]
        for k in (1,100):
            grid=A.get(ds,{}).get(k,[])
            gate_ls=existing["grids"][str(k)] if enabled else []
            for l in sorted(set(grid)|set(gate_ls)|{200}):
                arms=["GT10"]
                if l in grid:
                    arms += [f"B{b}" for b in B_VALUES[1:]]+[f"N{n}" for n in PREFIXES]
                if l in gate_ls:
                    arms.append("FitGreedy64")
                if l==200:
                    arms.append("Mixed64")
                offset=len(schedule)%len(arms)
                arms=arms[offset:]+arms[:offset]
                schedule.append(jobs(k,[(l,arm) for arm in arms],f"K{k}_L{l}"))
        native=dict(c,tables=tables,output_dir=str(ROOT/"data"/ds/"formal"),schedule=schedule)
        invoke("normal",f"{ds}.formal",native)
        counts[ds]=sum(map(len,schedule))
    stages={}
    for ds in NAMES:
        c=jread(ROOT/"configs"/f"{ds}.formal.json")
        arms=["Mixed64"]+(["B64"] if ds in A else [])
        c["tables"]={k:c["tables"][k] for k in arms}
        c["output_dir"]=str(ROOT/"data"/ds/"profile")
        c["schedule"]=[jobs(k,[(200,arm) for arm in arms],f"K{k}_L200") for k in (1,100)]
        invoke("profile",f"{ds}.profile",c)
        stages[ds]=sum(map(len,c["schedule"]))
    lock(ROOT/"timing_complete.json",dict(normal=counts,profile=stages,formal_points=sum(counts.values()),
               stage_points=sum(stages.values()),formal_batches=2*sum(counts.values()),public_gt_reads=0))


if __name__=="__main__":
    with (ROOT/"run.lock").open("a") as file:
        fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if sys.argv[1] in ("gate","all"):
            offline_gate()
        if sys.argv[1] in ("formal","all"):
            formal()
