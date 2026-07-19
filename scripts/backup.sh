#!/usr/bin/env bash
# 备份 SQLite 与 outputs
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="${RMF_DATA_DIR:-$ROOT/data}"
OUT="${1:-$ROOT/data/backups}"
mkdir -p "$OUT"
STAMP=$(date +%Y%m%d_%H%M%S)
if [[ -f "$DATA/rmf.db" ]]; then
  cp -a "$DATA/rmf.db" "$OUT/rmf_${STAMP}.db"
  echo "db -> $OUT/rmf_${STAMP}.db"
fi
if [[ -d "$DATA/outputs" ]]; then
  tar -czf "$OUT/outputs_${STAMP}.tar.gz" -C "$DATA" outputs
  echo "outputs -> $OUT/outputs_${STAMP}.tar.gz"
fi
echo "backup done"
