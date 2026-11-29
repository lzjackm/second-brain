#!/bin/zsh
# Read Drive docs, sheets and unread attachments ahead of time into state/snapshots/drive/ (bin/source_snapshot.py).
# Runs before each pipeline pass when due (sources older than 12 hours, or attachments waiting). Read-only connectors.
# Usage: bin/source_snapshot.sh [--force]
set -euo pipefail
source "${0:A:h}/_env.zsh"
ROOT="${0:A:h:h}"
R="${ROOT/#$HOME/~}"
cd "$ROOT"
PY=/opt/homebrew/bin/python3
$PY -I bin/source_snapshot.py due || [[ "${1:-}" == "--force" ]] || { echo "sources fresh; skipped"; exit 0; }
mkdir -p state/snapshots/drive/files
IN="state/snapshots/drive/wanted.json"
$PY -I bin/source_snapshot.py wanted "$IN"
NOW=$(TZ=America/New_York date +%Y-%m-%dT%H:%M:%S%z | sed -E 's/([0-9]{2})([0-9]{2})$/\1:\2/')
TMP="state/prompt-source-snapshot.md"
sed -e "s|{{NOW}}|$NOW|g" -e "s|{{INPUT}}|$IN|g" prompts/source-snapshot.md > "$TMP"
# Read tools only (bin/connectors.py tools); writes only inside state/snapshots/drive/.
JB_KEEP_DOWNLOADS="$ROOT/state/snapshots/drive/files/raw/kept" bin/_claude.sh "source-snapshot" "$TMP" \
  --allowedTools "Read" "Write($R/state/snapshots/drive/**)" "Edit($R/state/snapshots/drive/**)" \
  ${(f)"$($PY -I bin/connectors.py tools)"} || echo "source snapshot run failed" >&2
$PY -I bin/source_snapshot.py post
