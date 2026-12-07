"""Live preview of the profile README, laid out like github.com/PascaII.

    uv run scripts/preview.py        # then open http://localhost:4322

README.md (or a draft in variants/, picked in the top bar) is rendered by GitHub's own markdown API (`gh api markdown`), so the sanitising
matches the real profile. The page reloads itself when README.md or any image changes.
Grey blocks stand in for the pinned repos and the contribution graph, and a red line marks
the bottom of a 1920x1080 browser window (950px viewport), so you can see what fits.
"""

import re
import http.server
import json
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
PORT = 4322
CSS = "https://cdn.jsdelivr.net/npm/github-markdown-css@5.8.1/github-markdown-{}.css"

# measured on github.com/PascaII at 1920x950: the README box starts at y=165,
# a pin row is 107px + 16px gap, the graph block below the pins is ~180px to the last dot row
PIN_ROW, GRAPH = 123, 138


def stamp():
    files = [ROOT / "README.md", *ROOT.glob("variants/*.md"), *ROOT.glob("img/*.svg")]
    return max((f.stat().st_mtime for f in files if f.is_file()), default=0)


def render(name):
    out = subprocess.run(
        ["gh", "api", "markdown", "-f", "mode=markdown", "-f", f"text={(ROOT / name).read_text()}"],
        capture_output=True, text=True, check=True,
    )
    return out.stdout


def fix_theme(html, theme):
    # Picture sources are picked before the frame's colour scheme applies, so pin the theme here.
    # The markdown API also wraps the <img> of a <picture> in a link, which stops the browser from
    # using the <source>s; github.com doesn't do that, so unwrap it.
    html = re.sub(r'(<picture>(?:(?!</picture>).)*?)<a [^>]*>(<img [^>]*>)</a>', r"\1\2", html, flags=re.S)
    return html.replace("(prefers-color-scheme: dark)", "all" if theme == "dark" else "not all")


def frame(theme, pins, name):
    bg, fg, border, block = (
        ("#ffffff", "#1f2328", "#d1d9e0", "#f6f8fa") if theme == "light" else ("#0d1117", "#f0f6fc", "#3d444d", "#151b23")
    )
    rows = "".join(
        f'<div style="display:flex;gap:16px;margin-bottom:16px">'
        f'<div class="blk" style="height:107px"></div><div class="blk" style="height:107px"></div></div>'
        for _ in range((pins + 1) // 2)
    )
    return f"""<!doctype html><meta charset=utf-8>
<link rel=stylesheet href="{CSS.format(theme)}">
<style>
 body{{margin:0;background:{bg};color:{fg}}}
 main{{width:896px;margin:0 auto;padding-top:165px}}
 .box{{border:1px solid {border};border-radius:6px;padding:24px}}
 .markdown-body{{background:none;font-size:14px}}
 .blk{{flex:1;background:{block};border:1px solid {border};border-radius:6px}}
 h2{{font:400 16px/1.5 -apple-system,sans-serif;margin:24px 0 8px}}
 .fold{{position:absolute;left:0;right:0;top:950px;border-top:1px dashed #e5534b}}
 .fold span{{position:absolute;right:8px;top:2px;font:12px -apple-system,sans-serif;color:#e5534b}}
</style>
<div class=fold><span>bottom of a 1920x1080 window</span></div>
<main>
 <div class=box><article class=markdown-body>{fix_theme(render(name), theme)}</article></div>
 <h2>Pinned</h2>{rows}
 <h2>contributions in the last year</h2><div class=blk style="height:{GRAPH - 40}px"></div>
</main>"""


INDEX = """<!doctype html><meta charset=utf-8><title>profile README preview</title>
<style>body{margin:0;font:13px -apple-system,sans-serif}nav{padding:8px 12px;display:flex;gap:16px;background:#eee}
iframe{border:0;width:100%;height:1150px;display:block}</style>
<nav><b>PascaII README</b> <span id=opts></span> | <a href="/compare">compare art motion</a></nav>
<iframe id=f></iframe>
<script>
const p = new URLSearchParams(location.search), theme = p.get('theme') || 'light', pins = p.get('pins') || '4'
const file = p.get('file') || 'README.md'
const link = (k, v, label) => { const q = new URLSearchParams(p); q.set(k, v); const cur = (p.get(k) || {theme: 'light', pins: '4', file: 'README.md'}[k]) === v
  return `<a href="?${q}" style="${cur ? 'font-weight:700;color:#000' : ''}">${label}</a>` }
document.getElementById('opts').innerHTML = [
  ...FILES.map(f => link('file', f, f.replace('variants/', '').replace('.md', ''))), '|',
  link('theme', 'light', 'light'), link('theme', 'dark', 'dark'), '|', link('pins', '4', '4 pins'), link('pins', '6', '6 pins')].join(' ')
const f = document.getElementById('f')
f.style.colorScheme = theme  // makes prefers-color-scheme inside the frame follow the chosen theme
const load = () => f.src = `/frame?theme=${theme}&pins=${pins}&file=${encodeURIComponent(file)}&t=${Date.now()}`
load()
let last = 0
setInterval(async () => {
  const s = await (await fetch('/stamp')).json()
  if (last && s !== last) load()
  last = s
}, 800)
</script>"""


COMPARE = """<!doctype html><meta charset=utf-8><title>art motion</title>
<style>body{margin:0;font:13px ui-monospace,monospace;background:#eee}nav{padding:8px 12px}
main{display:flex;flex-wrap:wrap;gap:12px;padding:0 12px 12px}
figure{margin:0;display:flex;flex-direction:column;gap:6px}figure div{display:flex}
figure img{width:260px;padding:12px;display:block}.l{background:#fff}.d{background:#0d1117}
figcaption b{margin-right:6px}</style>
<nav><a href="/">README preview</a> · every image is the real file from img/, as GitHub would show it</nav>
<main>__CARDS__</main>"""
NOTES = {
    "": "live: what the README shows now (SEASON in about.py)",
    "snow": "winter: sparse flakes falling, 14-24 s each",
    "glitter": "spring: sparkles flash on the rock, one every ~0.6 s",
}


def compare():
    cards = []
    for kind, note in NOTES.items():
        sfx = f"-{kind}" if kind else ""
        cards.append(
            f'<figure><figcaption><b>{kind or "live"}</b>{note}</figcaption><div>'
            f'<img class=l src="img/art-light{sfx}.svg"><img class=d src="img/art-dark{sfx}.svg"></div></figure>'
        )
    return COMPARE.replace("__CARDS__", "".join(cards))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def send(self, body, kind):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path == "/":
            files = ["README.md", *sorted(str(f.relative_to(ROOT)) for f in ROOT.glob("variants/*.md"))]
            self.send(INDEX.replace("<script>", f"<script>const FILES = {json.dumps(files)};", 1), "text/html")
        elif url.path == "/compare":
            self.send(compare(), "text/html")
        elif url.path == "/stamp":
            self.send(json.dumps(stamp()), "application/json")
        elif url.path == "/frame":
            try:
                name = q.get("file", ["README.md"])[0]
                if not (ROOT / name).resolve().is_relative_to(ROOT) or not name.endswith(".md"):
                    raise ValueError(name)
                html = frame(q.get("theme", ["light"])[0], int(q.get("pins", ["4"])[0]), name)
            except subprocess.CalledProcessError as e:
                html = f"<pre>gh api markdown failed:\n{e.stderr}</pre>"
            self.send(html, "text/html")
        else:
            super().do_GET()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"http://localhost:{PORT}")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
