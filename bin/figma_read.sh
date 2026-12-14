#!/bin/zsh
# Read-only Figma API lookups (bin/figma_read.py). tool_guard allows this wrapper only, the way it allows live_read.sh:
# runs can't start python3 directly (Dec 11 review: the advertised `python3 bin/figma_read.py` was always refused).
source "${0:A:h}/_env.zsh"
exec /opt/homebrew/bin/python3 -I "${0:A:h}/figma_read.py" "$@"
