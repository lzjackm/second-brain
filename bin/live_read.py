#!/usr/bin/env python3
"""Read-only live lookups against the product's API, for the Solution Architect (Nov 29: a client asked whether their
Builder ID was set up; the architect told them to check, when one read of the live API answers it).

Config is private, outside the repo: <private dir>/live-api.json (press.PRIVATE), with the endpoints per network, the
API key and its header, and `routes` (path -> the read methods served there). Only listed methods can be called, and
params must be plain values, so a run can't send a write or reach another host. The key is never printed.

Usage (through bin/live_read.sh, which tool_guard allows): live_read.sh <network> <method> [name=value ...]
  live_read.sh mainnet atlas.getBuilder accountAddress=0xc4f8...
"""
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import press  # noqa: E402

VALUE = re.compile(r"^[A-Za-z0-9_.:\-]{1,100}$")
CAP = 8000


def config():
    f = press.PRIVATE / "live-api.json"
    return json.loads(f.read_text()) if f.exists() else None


def call(network, method, params, cfg=None, opener=urllib.request.urlopen):
    cfg = cfg or config()
    if not cfg:
        return {"error": "no live API configured (live-api.json in the private folder)"}
    host = (cfg.get("endpoints") or {}).get(network)
    if not host:
        return {"error": f"unknown network {network!r}; configured: {', '.join(cfg.get('endpoints') or {})}"}
    path = next((p for p, ms in (cfg.get("routes") or {}).items() if method in ms), None)
    if not path:
        return {"error": f"{method} is not an allowed read; allowed: {', '.join(m for ms in cfg['routes'].values() for m in ms)}"}
    for k, v in params.items():
        if not (re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}", k) and VALUE.fullmatch(v)):
            return {"error": f"bad param {k}={v[:40]}: plain names and values only"}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": {k: (int(v) if v.isdigit() and len(v) < 16 else v) for k, v in params.items()}}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "second-brain"}
    key = (cfg.get("keys") or {}).get(network) or cfg.get("key")   # per-network key when the networks differ (Dec 1)
    if key:
        headers[cfg.get("key_header") or "X-Api-Key"] = key
    req = urllib.request.Request(host.rstrip("/") + path, data=body, headers=headers, method="POST")
    try:
        with opener(req, timeout=20) as r:
            out = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        out = {"error": f"HTTP {e.code}", "body": e.read().decode(errors="ignore")[:300]}
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        out = {"error": f"request failed: {str(e)[:200]}"}
    return {"network": network, "endpoint": host.rstrip("/") + path, "method": method, "params": params,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "response": out}


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    params = dict(a.split("=", 1) for a in argv[2:] if "=" in a)
    text = json.dumps(call(argv[0], argv[1], params), indent=1)
    print(text[:CAP] + ("\n... (cut)" if len(text) > CAP else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
