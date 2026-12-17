#!/bin/zsh
# Deterministic work before an area's lead or pipeline run, so the run needs no shell access to other repos:
# the area's own bin/prefetch-<area>.sh if there is one, the decision ledger if this is its area, then the
# writing-limit enforcer (bin/brevity.py) and duplicate merge (bin/dedupe.py) for the area's items.
# Usage: bin/prefetch.sh <area>
set -euo pipefail
source "${0:A:h}/_env.zsh"   # PATH for Homebrew and Claude Code: the app and launchd start scripts with a bare one
ROOT="${0:A:h:h}"; AREA="$1"; PY=/opt/homebrew/bin/python3
[[ -x "$ROOT/bin/prefetch-$AREA.sh" ]] && { "$ROOT/bin/prefetch-$AREA.sh" || echo "prefetch-$AREA failed" >&2; }
LEDGER_AREA=$($PY -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import identity as i; print(i.LEDGER_AREA if i.LEDGER_PATH else "")' "$ROOT/bin")
# The ledger snapshot is shared by lead, sync, revise and the pipeline: refetch it only when it's over 10 minutes old
# (Dec 11 review: every sync and revise ran the whole chain of git fetches, PR exports and freshness checks again).
LEDGER_SNAP="$ROOT/state/snapshots/$AREA/DECISIONS.md"
if [[ "$AREA" == "$LEDGER_AREA" ]]; then
  if [[ -f "$LEDGER_SNAP" && -z "$(find "$LEDGER_SNAP" -mmin +10 2>/dev/null)" ]]; then
    echo "ledger snapshot fresh"
  else
    "$ROOT/bin/prefetch-ledger.sh" || echo "prefetch-ledger failed" >&2
  fi
fi
# Code, ADRs, specs and published docs (state/snapshots/sa/, kept fresh by its own window): drafts on how a product works
# read these first (P41; Dec 1: drafts skipped them because only the Solution Architect knew they were there).
[[ "$AREA" == "$LEDGER_AREA" && -x "$ROOT/bin/prefetch-sa.sh" ]] && { "$ROOT/bin/prefetch-sa.sh" > /dev/null || echo "prefetch-sa failed" >&2; }
$PY -I "$ROOT/bin/brevity.py" "$AREA" > /dev/null || echo "brevity failed" >&2
$PY -I "$ROOT/bin/dedupe.py" "$AREA" || true
$PY -I "$ROOT/bin/reply_gate.py" "$AREA" || true
$PY -I "$ROOT/bin/pr_gate.py" "$AREA" || true   # no approve or merge steps on PRs the owner opened
$PY -I "$ROOT/bin/self_task_gate.py" "$AREA" || true   # Claude's own checks go to the fix queue, not the owner
$PY -I "$ROOT/bin/step_order.py" "$AREA" || true   # waiting steps never come before what they wait on
$PY -I "$ROOT/bin/waiting_gate.py" "$AREA" || true   # no waiting items with no step left for the owner
$PY -I "$ROOT/bin/due_gate.py" "$AREA" || true   # a due time the owner set stays put; a run's change becomes a suggestion
$PY -I "$ROOT/bin/memory_db.py" build > /dev/null || echo "memory_db failed" >&2   # state/memory.db for memq and lookup scripts (prompts/_memory.md)
