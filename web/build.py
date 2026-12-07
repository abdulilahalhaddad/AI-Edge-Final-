"""Builds the hosted page into web/dist/.   Run `node web/eval.js` first, then `python web/build.py`."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB, DIST = ROOT / "web", ROOT / "web" / "dist"
if DIST.exists():
    shutil.rmtree(DIST)
(DIST / "photos").mkdir(parents=True)
res = (WEB / "eval_results.json").read_text().replace("</", "<\\/")
html = (WEB / "index.html").read_text(encoding="utf-8")
assert "/*EVAL*/null" in html
(DIST / "index.html").write_text(html.replace("/*EVAL*/null", json.dumps(json.loads(res), separators=(",", ":"))), encoding="utf-8")
for f in ("sim.js", "atlanta.js"):
    shutil.copy(WEB / f, DIST / f)
for p in (WEB / "photos").glob("*.png"):
    shutil.copy(p, DIST / "photos" / p.name)
print("built", sorted(p.name for p in DIST.iterdir()))
