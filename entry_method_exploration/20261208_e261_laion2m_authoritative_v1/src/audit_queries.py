"""Verify exact-vector isolation against the four physical query windows."""
from data import RUN, DATA, ROOT, WEBVID, fbin, sha, write_json
import numpy as np

split = {}
for name in ("train", "test"):
    array = fbin(DATA / f"{name}.fbin")
    split[name] = {row.tobytes() for row in array}
    assert len(split[name]) == len(array)
assert not split["train"] & split["test"]
ref = ROOT / "entry_method_exploration/20261016_m5_multimodal_transfer_v1/inputs"
windows = {"WebVid": WEBVID, "COCO": ref/"coco/prepared/test.f32", "Flickr30k": ref/"flickr30k/prepared/test.f32"}
report = {}
for name, path in windows.items():
    array = fbin(path) if name == "WebVid" else np.memmap(path, dtype="<f4", mode="r").reshape(-1, 512)
    keys = {row.tobytes() for row in array}
    intersections = {name: len(keys & selected) for name, selected in split.items()}
    assert not any(intersections.values())
    report[name] = {"rows": len(array), "path": str(path), "sha256": sha(path), "exact_intersections": intersections}
write_json(DATA/"public_query_overlap.json", {"train_test": 0, "public_windows": report})
