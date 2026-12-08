#!/usr/bin/env bash
set -euo pipefail
exp="$(cd "$(dirname "$0")/.." && pwd)"
cd "$exp"
export TMPDIR="$exp/tmp"
if [[ -s data/data_manifest.json ]]; then
    exit 0
fi
mkdir -p downloads logs
for obj in img_emb/img_emb_0.npy img_emb/img_emb_1.npy text_emb/text_emb_2.npy; do
    name=${obj##*/}
    url="https://deploy.laion.ai/8f83b608504d46bb81708ec86e912220/embeddings/$obj"
    if [[ ! -f "downloads/$name" ]]; then
        curl --fail --show-error --silent --retry 5 --connect-timeout 15 -C - \
             -D "logs/$name.http" -o "downloads/$name.part" "$url"
        test "$(stat -c %s "downloads/$name.part")" -eq 1024458880
        mv "downloads/$name.part" "downloads/$name"
    fi
done
sha256sum downloads/img_emb_0.npy downloads/img_emb_1.npy downloads/text_emb_2.npy > logs/source_sha256.partial
mv logs/source_sha256.partial logs/source_sha256.txt
