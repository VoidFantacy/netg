"""Check the inherited E255 identities, including immutable legal training sources."""
from common import *

src=jread(sealed(E255,"execution_freeze.json"))
assets_path=E255/"inputs.json"
assert digest(assets_path)==src[str(assets_path)]["sha256"]
assets=jread(assets_path)
e245=X/"20261123_coco_b64_multibudget_training_v1"
co=jread(sealed(e245,"teacher_inputs.json"))
result={}


def check(path,expected,hash_now=True):
    p=Path(path)
    stat=p.stat()
    assert stat.st_size==expected.get("bytes",expected.get("size")),p
    if "mtime_ns" in expected:
        assert stat.st_mtime_ns==expected["mtime_ns"],p
    if "resolved" in expected:
        assert str(p.resolve())==expected["resolved"],p
    if hash_now:
        assert digest(p)==expected["sha256"],p
    result[str(p)]={"bytes":stat.st_size,"mtime_ns":stat.st_mtime_ns,"resolved":str(p.resolve()),
                    "sha256":expected["sha256"],"sha256_verified_here":hash_now}


for ds in NAMES:
    path=E255/"configs"/f"{ds}.json"
    check(path,src[str(path)])
    c=jread(path)
    # Record test file metadata without opening its contents. Formal mode later verifies
    # selected public IDs through frozen configs, packet parity and GT identities.
    files=[c["base"]["path"],c["index"],c["queries"]["path"],c["rows"],c["table"]]
    files += [c["router"][k] for k in ("W","ids","graph")]
    files += [str(Path(c["mixed_pool"])/f) for f in ("B64.ids.i32","B64.counts.i8")]
    for file in files:
        check(file,assets[file],hash_now=file not in (c["base"]["path"],c["index"],c["queries"]["path"]))
    if ds in A:
        e257_formal=jread(E257/"configs"/f"{ds}.formal.json")
        assert all(c[k]==e257_formal[k] for k in ("base","index","queries","rows","router","table"))
for path,expected in src.items():
    if path.endswith(".a"):
        check(path,expected)
for path,expected in co.items():
    if path.endswith(("/prepared/residual.f32","/exact/residual.gt100.i64")):
        check(path,expected)
assert sum(p.endswith(("/prepared/residual.f32","/exact/residual.gt100.i64")) for p in result)==2
lock(ROOT/"inputs.json",result)
