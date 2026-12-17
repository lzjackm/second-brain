"""Optional offline queue benchmark with Python Playwright and its Chromium already installed.

Run python3 tests/benchmark_queue.py [baseline-revision] to compare a trusted local revision with
the working tree. Uses synthetic items and intercepted fetches. No server, connectors or app token.
"""
import math
import statistics
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = """
n => {
  window.setInterval = () => 0;  // isolate navigation from timer-driven refresh
  const items = Array.from({length:n}, (_,i) => ({
    id:"row-"+i, title:"Answer the client "+i, area:"docs", status:"open",
    type:i%4 ? "approve_send" : "decide", priority:i*13%97, due:i%3 ? "2026-12-20" : null,
    context:"Confirm status with the team", steps:[{owner:"me", id:"s1", status:"todo",
      text:"Draft reply", draft:"Response "+i, execute:{kind:"slack_draft",target:"C1234567"}, fp:"fp"+i}]
  }));
  window.fetch = async url => new Response(JSON.stringify(
    url === "/api/items" ? items : url === "/api/leads" ? {leads:[]} : {}));
}
"""

MEASURE = """
async mode => {
  const samples = [], frame = () => new Promise(resolve => requestAnimationFrame(resolve));
  for (let j = 0; j < 56; j++) {
    await frame();
    const back = j % 2, row = document.querySelector('#rows .row[data-n="'+(1-back)+'"]');
    const start = performance.now();
    if (mode === "key") document.dispatchEvent(new KeyboardEvent("keydown", {key:back?"k":"j", bubbles:true}));
    if (mode === "click") row.click();
    if (mode === "filter") {
      state.type = back ? "all" : "reply";
      renderList(); renderDetail(); renderDrawer();
    }
    await frame();
    const next = performance.now();
    while (Number(getComputedStyle(document.querySelector("#detail .focus")).opacity) < 0.99) {
      if (performance.now() - next > 2000) throw Error("Detail pane stayed hidden");
      await frame();
    }
    const ready = performance.now();
    if (document.querySelector(".row.sel").dataset.id !== current().id ||
        document.querySelector(".ttl").textContent !== current().title ||
        (mode !== "filter" && state.sel !== 1-back)) throw Error("Selection mismatch");
    if (j >= 6) samples.push([next-start, ready-start]);
  }
  return samples;
}
"""


def run(browser, label, html):
    for n in (25, 100, 356):
        page = browser.new_page(offline=True, viewport={"width": 1360, "height": 900})
        page.route("**/*", lambda route: route.abort())
        page.evaluate(FIXTURE, n)
        page.set_content(html)
        page.wait_for_selector(".row.sel", timeout=10000)
        for mode in ("key", "click", "filter"):
            samples = page.evaluate(MEASURE, mode)
            stats = []
            for values in zip(*samples):
                stats.extend([statistics.median(values), sorted(values)[math.ceil(.95 * len(values)) - 1]])
            print(label, n, mode, *(round(x, 1) for x in stats), flush=True)
        page.close()


if __name__ == "__main__":
    print("revision items action next_frame_ms_p50 p95 opaque_ms_p50 p95")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-background-networking"])
        if len(sys.argv) > 1:
            revision = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                                sys.argv[1] + "^{commit}"], cwd=ROOT, text=True).strip()
            run(browser, revision[:8], subprocess.check_output(["git", "show", revision + ":app/index.html"], cwd=ROOT, text=True))
        run(browser, "working", (ROOT / "app/index.html").read_text())
        browser.close()
