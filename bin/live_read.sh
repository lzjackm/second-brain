#!/bin/zsh
# Read-only live API lookups for the Solution Architect: see bin/live_read.py. tool_guard allows this wrapper only.
source "${0:A:h}/_env.zsh"
exec /opt/homebrew/bin/python3 -I "${0:A:h}/live_read.py" "$@"
