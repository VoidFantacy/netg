#!/usr/bin/env bash
set -euo pipefail

STAGE="$1"
PROMPT_FILE="$2"
OUT_DIR="/data/netg/ACSG/overnight_handoff/20261207_v1"
mkdir -p "$OUT_DIR"

CODEX_BIN="${CODEX_BIN:-codex}"
if ! command -v "$CODEX_BIN" >/dev/null 2>&1; then
  echo "ERROR: codex binary not found" > "$OUT_DIR/${STAGE}.status"
  exit 127
fi

export PATH="/data/netg/ACSG/.venv_cpu/bin:$PATH"
export TMPDIR="/data/netg/ACSG/tmp_overnight"
mkdir -p "$TMPDIR"

echo "START $(date -Is) PID=$$" > "$OUT_DIR/${STAGE}.status"
set +e
"$CODEX_BIN" exec \
  -C /data/netg/ACSG \
  --dangerously-bypass-approvals-and-sandbox \
  -o "$OUT_DIR/${STAGE}.last_message.md" \
  - < "$PROMPT_FILE" > "$OUT_DIR/${STAGE}.log" 2>&1
RC=$?
set -e
echo "END $(date -Is) RC=$RC" >> "$OUT_DIR/${STAGE}.status"
exit $RC
