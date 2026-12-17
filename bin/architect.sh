#!/bin/zsh
# Solutions Architect: answer the latest turn of architect/<id>.json, then a skeptic reviews every claim.
# Read only everywhere: snapshots, local repos, Slack, Drive, Linear, GitHub. Nothing is sent or edited.
# Usage: bin/architect.sh <id>
set -euo pipefail
source "${0:A:h}/_env.zsh"   # PATH for Homebrew and Claude Code: the app and launchd start scripts with a bare one
ROOT="${0:A:h:h}"; ID="$1"; PY=/opt/homebrew/bin/python3
R="${ROOT/#$HOME/~}"   # this folder as ~/..., for permission rules
[[ "$ID" =~ ^[a-z0-9-]+$ && -f "$ROOT/architect/$ID.json" ]] || { echo "no question $ID"; exit 1; }
# One lock for the whole run (answer, verify, apply, tightening pass), so the app never sees the gap between the
# answer and verify runs as a dead run and fails the turn (Nov 19: a finished tightening pass was marked failed).
# The tightening pass re-execs with the same pid, which keeps this lock.
RLOCK="$ROOT/state/architect-run-$ID.lock"
if ! mkdir "$RLOCK" 2>/dev/null; then
  P=$(cat "$RLOCK/pid" 2>/dev/null || echo "")
  [[ -n "$P" && "$P" != "$$" ]] && kill -0 "$P" 2>/dev/null && { echo "architect $ID already running"; exit 0; }
fi
echo $$ > "$RLOCK/pid"
trap 'rm -rf "$RLOCK"' EXIT
"$ROOT/bin/prefetch-sa.sh" || true
READ=(
  "Read" "Glob" "Grep" "WebSearch" "WebFetch"
  "Bash(gh pr list:*)" "Bash(gh pr view:*)" "Bash(gh issue list:*)" "Bash(gh issue view:*)" "Bash(gh search:*)"
  "Bash(ls:*)" "Bash(jq:*)" "Bash(bin/live_read.sh:*)" "Bash($ROOT/bin/live_read.sh:*)"
  ${(f)"$(/opt/homebrew/bin/python3 -I "$ROOT/bin/connectors.py" tools)"}
)
DENY=("Edit" "Write" "NotebookEdit" "Bash(gh pr create:*)" "Bash(gh pr comment:*)" "Bash(gh pr merge:*)" "Bash(gh issue create:*)" "Bash(gh issue comment:*)" "Agent")
DIRS=(${(f)"$($PY -I -c 'import json,os,sys; m=(json.load(open(sys.argv[1])).get("modules") or {}).get("architect") or {}; print("\n".join(os.path.expanduser(d) for d in m.get("search_dirs") or ["~/Projects"]))' "$ROOT/config/brain.json")"})
A="$ROOT/state/prompt-architect-$ID.md"; V="$ROOT/state/prompt-architect-verify-$ID.md"
# A skipped or failed stage must never reuse an older log. The runner records
# the exact path in .current, including after its own retry.
run_stage() {
  local name="$1" current="$ROOT/state/$1.current" before
  before=$(cat "$current" 2>/dev/null || true)
  RESULT=""
  if "$ROOT/bin/_claude.sh" "$@"; then
    RESULT=$(cat "$current" 2>/dev/null || true)
    [[ "$RESULT" != "$before" && "${RESULT:h}" == "$ROOT/logs" && "${RESULT:t}" == "$name-"*.log && -f "$RESULT" ]] || RESULT=""
  fi
}

# Message mode (Nov 27): draft a broadcast or update in one run, every search in one parallel round, then code checks.
DEPTH=$($PY -I -c 'import json,sys; t=json.load(open(sys.argv[1]))["turns"][-1]; print("revise" if t.get("kind")=="revise" and t.get("depth")!="message" else t.get("depth",""))' "$ROOT/architect/$ID.json")
if [[ "$DEPTH" == message ]]; then
  M="$ROOT/state/prompt-architect-message-$ID.md"
  $PY -I "$ROOT/bin/architect.py" message-prompt "$ID" "$M"
  JB_UNITS=1 run_stage "architect-$ID" "$M" --add-dir "${DIRS[@]}" --allowedTools "${READ[@]}" --disallowedTools "${DENY[@]}"
  ALOG="$RESULT"
  $PY -I "$ROOT/bin/architect.py" message-apply "$ID" "$ALOG"
  exit 0
fi
if [[ -n "${ARCH_ALOG:-}" && -f "$ARCH_ALOG" ]]; then
  ALOG="$ARCH_ALOG"   # resume: check and apply an answer that already ran (ARCH_ALOG=<its log>)
else
  if [[ "$DEPTH" == "exhaustive" ]]; then
    DIG="$ROOT/state/sa-digest-$ID.md"
    LANES=(${(f)"$($PY -I "$ROOT/bin/architect.py" lanes "$ID")"})
    rm -f "$ROOT"/state/sa-lane-{docs,docs1,docs2,live,live1,live2}-$ID.json
    # Only docs need the local digest. Live research can start while it is built.
    for GROUP_NAME in live docs; do
      if [[ "$GROUP_NAME" == docs ]]; then
        $PY -I "$ROOT/bin/sa_search.py" "$ID" "$DIG" || print -r -- "Search incomplete. Look up the terms directly." > "$DIG"
      fi
      for SPEC in "${LANES[@]}"; do
        L=${SPEC%% *}; QS=${SPEC#* }; [[ "$QS" == "$L" ]] && QS=""
        [[ "$L" == "$GROUP_NAME"* ]] || continue
        (
          NAME="architect-lane-$L-$ID"
          EXTRA=()
          if [[ "$L" == docs* ]]; then
            export JB_NO_CONNECTORS=1
            EXTRA=(--strict-mcp-config --add-dir "${DIRS[@]}")
          fi
          $PY -I "$ROOT/bin/architect.py" lane-prompt "$ID" "$L" "$ROOT/state/prompt-$NAME.md" "$DIG" "$QS"
          run_stage "$NAME" "$ROOT/state/prompt-$NAME.md" "${EXTRA[@]}" --allowedTools "${READ[@]}" --disallowedTools "${DENY[@]}"
          $PY -I "$ROOT/bin/architect.py" lane-save "$ID" "$L" "$RESULT"
        ) &
      done
    done
    wait
  fi
  $PY -I "$ROOT/bin/architect.py" prompt "$ID" "$A"
  if [[ "$DEPTH" == "exhaustive" ]]; then
    JB_NO_CONNECTORS=1 JB_UNITS=1 run_stage "architect-$ID" "$A" --tools Read --strict-mcp-config --allowedTools Read
  else
    JB_UNITS=1 run_stage "architect-$ID" "$A" --add-dir "${DIRS[@]}" "$HOME/.claude/projects/${HOME//[\/.]/-}/memory" --allowedTools "${READ[@]}" --disallowedTools "${DENY[@]}"
  fi
  ALOG="$RESULT"
  [[ -n "$ALOG" ]] && $PY -I "$ROOT/bin/architect.py" draft "$ID" "$ALOG" || true
fi
VLOG=""
if [[ -n "$ALOG" ]]; then
  $PY -I "$ROOT/bin/architect.py" verify-prompt "$ID" "$ALOG" "$V"
  if [[ -s "$V" ]]; then
    # One retry total, including stalls or a missing connector session.
    for attempt in 1 2; do
      JB_NO_RETRY=1 JB_UNITS=1 run_stage "architect-verify-$ID" "$V" --add-dir "${DIRS[@]}" --allowedTools "${READ[@]}" --disallowedTools "${DENY[@]}"
      VLOG="$RESULT"
      if $PY -I "$ROOT/bin/architect.py" has-result "$VLOG"; then break; fi
      if (( attempt == 1 )); then echo "architect $ID: source check returned nothing, retrying" >&2; fi
    done
  fi
fi
OUT=$($PY -I "$ROOT/bin/architect.py" apply "$ID" "$ALOG" "$VLOG")
# Over the length limit (V10): one automatic tightening pass, then the owner sees the result.
[[ "$OUT" == *TIGHTEN* && -z "${ARCH_TIGHTENED:-}" ]] && ARCH_TIGHTENED=1 exec "$0" "$ID"   # exec drops the trap; the next run sets it again
true
