"""Seal verified E256 artifacts and record the authorized large-copy cleanup."""
from pathlib import Path
import re

import numpy as np
from PIL import Image
from inputs import DATASETS, E255, REPO, ROOT, config, convert, digest, from_seal, read, verify, vectors, write

CORE = {"coco", "flickr30k", "webvid2_5m_light_v1"}
Y = "yandex_t2i_official10M_ip_v1"


def verify_groups(dataset, scope):
    if dataset not in ("coco", "flickr30k"):
        return None
    c = config(dataset)
    base = Path(c["queries"]["path"]).parent
    record = read(scope/"build_inputs.json")
    source = Path(record["train_source"])
    if dataset == "coco":
        extra_path = "models/train/added_source_rows.i32"
        extra_role = "test"
        require_full_disjoint = False
    else:
        extra_path = "models/flickr30k/extra_rows.i32"
        extra_role = "profile"
        require_full_disjoint = True
    from_seal(source, [extra_path, *record["source_files"]])
    groups = np.fromfile(base/"source_group_ids.i64", "<i8")
    extra_rows = np.fromfile(source/extra_path, "<i4")
    assert len(extra_rows) == 4096 and len(np.unique(extra_rows)) == 4096
    test_rows = np.fromfile(base/"test.source_rows.i64", "<i8")
    profile_map = np.fromfile(base/f"{extra_role}.source_rows.i64","<i8")
    evaluation_rows = np.fromfile(c["rows"],"<i4")
    eval_groups = set(groups[test_rows if require_full_disjoint else test_rows[evaluation_rows]])
    extra_groups = set(groups[profile_map[extra_rows]])
    residual = np.fromfile(base/"residual.source_rows.i64","<i8")[:16000]
    residual_groups = set(groups[residual])
    assert not (extra_groups & eval_groups or residual_groups & eval_groups)
    dim = c["base"]["d"]
    expected_extra = vectors(dict(path=base/f"{extra_role}.f32",n=len(profile_map),d=dim,format="raw_f32"))[extra_rows]
    fit = np.memmap(source/record["source_files"][0],"<f4","r",shape=(record["train_queries"],dim))
    assert np.array_equal(expected_extra.view("<u4"), fit[16000:].view("<u4"))
    assert np.array_equal(fit[:16000].view("<u4"),
                          np.memmap(base/"residual.f32","<u4","r").reshape(-1,dim)[:16000])
    return dict(root=dataset, residual_training_groups=len(residual_groups), extra_train_groups=len(extra_groups),
                checked_eval_groups=len(eval_groups), source_group_overlap=0)


def restore_base(dataset):
    """Recreate a removed staging file and check it against the original conversion receipt."""
    scope = ROOT/"data"/dataset
    record = read(scope/"build_inputs.json")
    destination = scope/"base.fbin"
    expected = record["converted"]["base.fbin"]
    if destination.exists():
        verify(destination,expected)
    else:
        assert convert(destination, vectors(config(dataset)["base"])) == expected


def main():
    audit = read(ROOT/"analysis/audit.json")
    from_seal(E255, list(read(E255/"seal.json")["files"]))
    assert {DATASETS[ds][0] for ds in CORE} <= set(audit["datasets"])
    assert DATASETS[Y][0] in audit["datasets"]
    checks = ["analysis/roargraph_points.csv", "analysis/roargraph_vs_e255_targets.csv",
              "analysis/roargraph_overhead.csv", "analysis/audit.json", "report.md", "protocol.md"]
    assert len((ROOT/"report.md").read_text().splitlines()) <= 100
    for topk in (1,100):
        prefix = f"analysis/fig_roargraph_k{topk}"
        pdf = (ROOT/f"{prefix}.pdf").read_bytes()
        assert pdf.startswith(b"%PDF-") and len(re.findall(rb"/Type /Page\b",pdf)) == 1
        assert b"/Subtype /Image" not in pdf
        with Image.open(ROOT/f"{prefix}.png") as image:
            assert image.width >= 2500 and image.height >= 1000
            image.verify()
        checks.extend(f"{prefix}.{ext}" for ext in ("pdf","png"))

    group_checks = []
    for ds in DATASETS:
        scope = ROOT/"data"/ds
        check = verify_groups(ds,scope)
        if check:
            group_checks.append(check)
    write(ROOT/"analysis/identity_groups.json",group_checks)
    checks.append("analysis/identity_groups.json")

    cleanup_records = []
    for ds in (Y, "webvid2_5m_light_v1"):
        scope = ROOT/"data"/ds
        base = scope/"base.fbin"
        expected = read(scope/"build_inputs.json")["converted"]["base.fbin"]
        if base.exists():
            verify(base, expected)
            base.unlink()
        cleanup_records.append(dict(path=str(base.relative_to(ROOT)), original=expected,
                                    rebuild=f"{REPO / '.venv_cpu/bin/python'} src/closeout.py restore-base {ds}"))
    write(ROOT/"cleanup.json",cleanup_records)
    checks.append("cleanup.json")
    for ds in DATASETS:
        scope = ROOT/"data"/ds
        checks.extend(str(p.relative_to(ROOT)) for p in scope.iterdir() if p.is_file())
        checks.extend(str(p.relative_to(ROOT)) for p in (scope/"raw").glob("K*_L*/result.json"))
    checks.extend(str(p.relative_to(ROOT)) for p in (ROOT/"src").glob("*") if p.is_file())
    checks.extend(str(p.relative_to(ROOT)) for p in (ROOT/"logs").glob("*") if p.is_file())
    checks.extend(["bin/benchmark","bin/graph_audit","upstream_build/tests/test_build_roargraph"])
    files = {p:dict(bytes=(ROOT/p).stat().st_size, sha256=digest(ROOT/p)) for p in sorted(set(checks))}
    write(ROOT/"seal.json",dict(status="SEALED_E256", points=audit["points"], batches=audit["batches"],
                               files=files, E255_seal_sha256=audit["E255_seal_sha256"],
                               yandex=audit["datasets"][DATASETS[Y][0]]["build_status"]))


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 3 and sys.argv[1] == "restore-base":
        restore_base(sys.argv[2])
    else:
        main()
