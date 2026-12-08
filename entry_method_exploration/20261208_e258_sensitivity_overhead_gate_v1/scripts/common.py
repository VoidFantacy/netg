import csv
import hashlib
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent
E255 = X / "20261207_e255_paper_main_baselines_v1"
E257 = X / "20261208_e257_core_ablations_v1"
E252 = X / "20261123_b64_classical_retest_v1"
E251 = X / "20261123_b64_four_dataset_retest_v1"
E253 = X / "20261123_gt10_b32_mixed64_classical_v1"
E213 = X / "20261121_span4_gt10_b32_nsg_gate_v1"
WEB = "webvid2_5m_light_v1"
YDX = "yandex_t2i_official10M_ip_v1"
NAMES = dict(coco="COCO", flickr30k="Flickr30k")
NAMES.update({
    WEB: "WebVid 2.5M", YDX: "Yandex first10M",
    "deep10m_l2_v1": "Deep10M", "sift10m_bigann_l2_v1": "BIGANN-SIFT10M",
    "gist1m_l2_v1": "GIST1M",
})
A = {
    "coco": {1: [64, 100, 128, 144, 160, 176, 192, 200, 224, 256, 320, 400],
             100: [100, 152, 176, 184, 192, 196, 200, 208, 216, 224, 256, 320]},
    WEB: {1: [100, 128, 156, 166, 168, 176, 184, 192, 200, 224, 256, 320],
          100: [128, 152, 168, 176, 184, 192, 196, 200, 204, 208, 216, 232, 256]},
}
B_VALUES = [0, 8, 16, 32, 48, 64, 96, 128]
PREFIXES = [2000, 4000, 8000, 16000]
CAL_GRID = [192, 200, 202, 204, 206, 208, 212, 216, 224, 232, 248, 272]
PACKET_FIELDS = ["ids.i32", "distances.f32", "entry_ids.i32", "profile_distances.f32"]
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(ROOT/"tmp"),
           MPLCONFIGDIR=str(ROOT/"cache"), XDG_CACHE_HOME=str(ROOT/"cache"))
ENV.update({name+"_NUM_THREADS":"1" for name in ("OMP","OPENBLAS","BLAS","MKL","NUMEXPR")})
ENV.update(OMP_DYNAMIC="FALSE", MKL_DYNAMIC="FALSE")


def read(path):
    return Path(path).read_text()


def jread(path):
    return json.loads(read(path))


def jwrite(path, value):
    path = Path(path)
    pending = path.with_suffix(path.suffix+".tmp")
    pending.write_text(json.dumps(value, indent=2)+"\n")
    pending.replace(path)


def lock(path, value):
    if path.exists():
        assert jread(path) == value, path
    else:
        jwrite(path, value)


def digest(path):
    with Path(path).open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(8 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sealed(root, name):
    path = root/name
    expected = jread(root/"seal.json")["files"][name]
    assert digest(path)==expected["sha256"], path
    return path


def read_csv(path):
    with Path(path).open(newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    assert rows, path
    columns = list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, columns)
        writer.writeheader()
        writer.writerows(rows)


def raw(dir, n, k):
    import struct
    blob = [(dir/"raw"/field).read_bytes() for field in PACKET_FIELDS]
    assert [len(v) for v in blob]==[4*n*k,4*n*k,12*n,12*n], dir
    h = hashlib.sha256(struct.pack("<QQ", n, k))
    for part in blob:
        h.update(part)
    h.update(bytes(n*16))
    ids = np.frombuffer(blob[0], "<i4").reshape(n,k)
    route = np.frombuffer(blob[2], "<i4").reshape(n,3)
    return ids, route, h.hexdigest()


def point(dir, n, k, l, arm, rounds=2, trace=False):
    ids, routes, sha = raw(dir, n, k)
    receipts = [jread(dir/f"round{rep}.json") for rep in range(rounds)]
    for rep, r in enumerate(receipts):
        assert (r["K"],r["L"],r["method"],r["n"],r["rep"],r["cpu"],r["threads"],
                r["sha256"],r["instrumented"]) == (k,l,arm,n,rep,15,1,sha,trace), dir
        assert 0 < r["seconds"] and r["qps"] == n/r["seconds"]
    return ids, routes, sha, receipts


def membership(values, keys, nb):
    wanted = values + nb*np.arange(len(values), dtype=np.int64)[:,None]
    loc = np.minimum(np.searchsorted(keys, wanted), len(keys)-1)
    return keys[loc] == wanted


def member_keys(ids, nb):
    return (np.sort(ids,axis=1)+nb*np.arange(len(ids), dtype=np.int64)[:,None]).ravel()


def hits(ids, gt, nb):
    return membership(ids,member_keys(gt,nb),nb)


def table_rows(path, b, hubs):
    p = Path(path)
    ids = np.fromfile(p/f"B{b}.ids.i32", "<i4").reshape(len(hubs), b)
    counts = np.fromfile(p/f"B{b}.counts.i8", "u1")
    return {int(h): row[:count].tolist() for h,row,count in zip(hubs,ids,counts,strict=True)}


def hubs_for(c):
    with open(c["table"],"rb") as stream:
        head=stream.read(40)
        assert head[:8]==b"M5POST1\0"
        version,h,b=np.frombuffer(head[8:20],"<u4")
        assert version==1 and b==32
        hubs=np.frombuffer(stream.read(int(h)*4),"<i4")
    assert set(hubs)==set(np.fromfile(c["router"]["ids"],"<i4"))
    return hubs


def path_for(c, group, arm, l):
    return Path(c["output_dir"])/group/f"{arm}_L{l}"
