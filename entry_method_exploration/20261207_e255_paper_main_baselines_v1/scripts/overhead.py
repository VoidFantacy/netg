"""Collect offline receipts and measured index memory for the six methods."""
from pathlib import Path

from score import METHODS, write_csv
from setup import DATASETS, E97, E254, REPO, X, config, read

E200 = X / "20261110_multimodal_four_method_retest_v1"
E197 = X / "20261017_gt10_residual_comprehensive_v1"
MB = 1_000_000

def cost_rows():
    rows = []
    for ds, (label, prior) in DATASETS.items():
        c = read(config(ds))
        memory = read(Path(c["output_dir"]) / "complete.json")["memory"]
        index = Path(c["index"])
        hnsw = Path(c["hnsw"])
        hbuild = read(str(hnsw) + ".json")
        profiles = Path(c["router"]["W"]).parent / "receipts/profiles.json"
        profile_s = None
        gt10_graph_s = None
        nsg_threads = None
        if profiles.is_file():
            nsg_receipt = profiles.parent / "build_nsg.native.json"
            prep = read(profiles)
            profile_s = prep["stage_wall_seconds"]
            gt10_graph_s = prep["detail"]["router"]["build_seconds"]
            nsg_s = read(nsg_receipt)["build_add_seconds"]
            nsg_threads = read(nsg_receipt)["offline_threads_requested"]
        elif prior != E254:
            nsg_receipt = index.parent / "complete.json"
            nsg_s = read(nsg_receipt)["build_seconds"]
            nsg_threads = read(nsg_receipt)["threads"]
        else:
            nsg_receipt = Path(str(index) + ".info")
            nsg_s = read(nsg_receipt)["construction_time"]
        if not profiles.is_file():
            profiles = E97 / "reviews" / f"stage_profiles_{ds}.json"
            if profiles.is_file():
                profile_s = read(profiles)["seconds"]
        gate_model = Path(c["gate_router"]["W"]).parent / "complete.json"
        gate_train_s = read(gate_model)["training_seconds"]
        if ds in ("coco", "flickr30k"):
            gate_receipt = E200 / "reviews/gate_preparation_costs.json"
            gate_stages = [r for r in read(gate_receipt) if r["dataset"] == ds and r["stage"] in ("features", "labels")]
        else:
            gate_receipt = E97 / "results/offline_and_evaluation_costs.json"
            gate_stages = [r for r in read(gate_receipt) if r["stage"] in (f"features_{ds}", f"labels_{ds}")]
        gate_prep = sum(r["seconds"] for r in gate_stages) if gate_stages else None
        b32 = Path(c["table"])
        b32_compile = b32.parent.parent / "compile_manifest.json"
        b32_manifest = read(b32_compile)
        b32_teacher = E197 / "models" / ds / "teacher/complete.json"
        b32_s = next(r["teacher_body_seconds"] for r in read(b32_teacher)["results"] if r["name"] == c["router"]["name"])
        b32_ram = b32_manifest["models"]["JOINT32"]["runtime_plus_stack_bytes"] - 4096
        mixed = Path(c["mixed_pool"])
        mixed_files = sum((mixed / f).stat().st_size for f in ("B64.ids.i32", "B64.counts.i8"))
        mixed_compile = mixed / "complete.json"
        mixed_train_receipt = mixed.parent / "roles.json"
        mixed_train = read(mixed_train_receipt).get("offline_seconds") if mixed_train_receipt.is_file() else None
        for method in METHODS:
            is_hnsw = method == "HNSW"
            gt10 = method.startswith("GT10")
            gate = method == "GATE"
            prefix = "hnsw" if is_hnsw else "nsg"
            base_bytes = memory[f"{prefix}_base_bytes"]
            graph_bytes = memory[f"{prefix}_graph_bytes"]
            profile_bytes = memory["gt10_profile_bytes"] if gt10 else memory["gate_profile_bytes"] if gate else 0
            micro_bytes = memory["gt10_micro_hnsw_bytes"] if gt10 else memory["gate_micro_hnsw_bytes"] if gate else 0
            has_b32 = method in ("GT10+B32", "GT10+Mixed64")
            has_mixed = method == "GT10+Mixed64"
            sources = [Path(str(hnsw) + ".json") if is_hnsw else nsg_receipt]
            if gt10 and profiles.is_file():
                sources.append(profiles)
            if gate:
                sources.extend((gate_model, gate_receipt))
            if has_b32:
                sources.extend((b32_teacher, b32_compile))
            if has_mixed:
                sources.append(mixed_compile)
                if mixed_train is not None:
                    sources.append(mixed_train_receipt)
            rows.append(dict(
                dataset=label, metric="raw-IP" if prior == E254 else "squared-L2", method=method,
                index_storage_MB=(hnsw if is_hnsw else index).stat().st_size/MB,
                index_ram_MB=(base_bytes+graph_bytes)/MB, index_load_rss_MB=memory[f"{prefix}_load_rss_bytes"]/MB,
                base_vector_ram_MB=base_bytes/MB, graph_ram_MB=graph_bytes/MB,
                plugin_ram_MB=(profile_bytes+micro_bytes+(b32_ram if has_b32 else 0)+(mixed_files if has_mixed else 0))/MB,
                profile_ram_MB=profile_bytes/MB, micro_hnsw_ram_MB=micro_bytes/MB,
                B32_table_bytes=b32.stat().st_size if has_b32 else 0,
                Mixed64_table_bytes=mixed_files if has_mixed else 0,
                offline_index_build_s=hbuild["build_seconds"] if is_hnsw else nsg_s,
                offline_index_threads=hbuild["threads"] if is_hnsw else nsg_threads,
                offline_index_base_load_s=hbuild["base_load_seconds"] if is_hnsw else None,
                offline_index_write_s=hbuild["save_seconds"] if is_hnsw else None,
                offline_index_end_to_end_s=hbuild["total_seconds"] if is_hnsw else None,
                offline_index_peak_build_rss_MB=hbuild["build_peak_rss_kib"]*1024/MB if is_hnsw else None,
                offline_gt10_profile_stage_s=profile_s if gt10 else None,
                offline_micro_hnsw_build_s=gt10_graph_s if gt10 else None,
                offline_gate_features_and_labels_recorded_s=gate_prep if gate else None,
                offline_gate_train_s=gate_train_s if gate else None,
                offline_B32_teacher_s=b32_s if has_b32 else None,
                offline_B32_compile_s=b32_manifest["seconds"] if has_b32 else None,
                offline_Mixed64_train_stage_s=mixed_train if has_mixed else None,
                offline_Mixed64_compile_s=read(mixed_compile)["seconds"] if has_mixed else None,
                receipts=" | ".join(str(p.relative_to(REPO)) for p in sources),
            ))
    assert len(rows) == 42
    write_csv("index_overhead.csv", rows)
    return rows
