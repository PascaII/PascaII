"""Build the profile header: the Matterhorn as a halftone, a hand-drawn star, and the text.

    uv run scripts/about.py

Writes to img/:
  text-{light,dark}[-narrow].svg  art, star and text in one image (narrow = phone layout)
  art-{light,dark}.svg            art and star alone, for a README that sets real text beside it
  stack-{light,dark}.svg          the logo row

The halftone works like the portrait on pascaii.github.io: one dot per cell, the grey sets
the dot size and the alpha scales it, so the sky is empty and the cut edges fade out.

Sources in assets/: matterhorn.jpg and star.jpg (Pascal's, free to use), newsreader.woff2
(Newsreader, SIL Open Font License; Fontsource latin opsz file trimmed to wght 400-550).
Logos: Simple Icons (CC0), cached in data/. The output is deterministic.
"""

import base64
import io
import re
import urllib.request
from pathlib import Path

import numpy as np
import potrace
from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from PIL import Image, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
DATA = ROOT / "data"
OUT = ROOT / "img"
ICON_URL = "https://cdn.jsdelivr.net/npm/simple-icons@15/icons/{}.svg"

# ---- content ---------------------------------------------------------------------------

LABEL = "pascal bitterli · software engineer · zurich"
INTRO = [
    "I like making software fast and then proving it is.",
    "Five years at Partners Group, apprentice to junior",
    "engineer: data pipelines, internal AI tools,",
    "monitoring and developer tooling.",
]
LATELY = [
    "into: prediction markets, low-latency systems, local models",
    "trying: new dev tools and AI models as they come out",
    "competing: Battlecode, Advent of Code, Optiver × ETH",
    "off-screen: the gym, friends, a Honda CBR 500R",
]
STACK = [
    ("python", "Python"),
    ("rust", "Rust"),
    ("typescript", "TypeScript"),
    ("pytorch", "PyTorch"),
    ("postgresql", "PostgreSQL"),
    ("docker", "Docker"),
    ("amazonwebservices", "AWS"),
    ("grafana", "Grafana"),
]

THEMES = {
    # GitHub's own text and muted colours, so the image sits in the page like real text
    "light": {"ink": "#1f2328", "mute": "#59636e", "dots": "#1f2328"},
    "dark": {"ink": "#f0f6fc", "mute": "#9198a1", "dots": "#e6edf3"},
}
SERIF = "Newsreader, Georgia, serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"

# ---- art ---------------------------------------------------------------------------------

CELL = 2.2  # svg units per dot cell, about the portrait's density on the site
CROP = (0.08, 0.38, 1.0, 0.86)  # of the photo: summit near the top, some sky to the left
ART_W = 300  # svg units


def skyline(rgb):
    """Row where the mountain starts, per column. The sky is a smooth gradient: fit it per
    colour channel with a low-order surface, call everything that differs the mountain, and
    refit on what lies above the skyline found so far."""
    a = np.asarray(rgb.filter(ImageFilter.GaussianBlur(1.2)), np.float32) / 255
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    X, Y = xx / w, yy / h
    terms = lambda X, Y: np.stack([np.ones_like(X), X, Y, X * Y, Y * Y], -1)
    top = np.full(w, 0.42 * h)
    for _ in range(3):
        sky = yy < top[None, :] - 8
        fit = lambda ch: terms(X, Y) @ np.linalg.lstsq(terms(X[sky][::5], Y[sky][::5]), ch[sky][::5], rcond=None)[0]
        diff = np.abs(a - np.stack([fit(a[..., c]) for c in range(3)], -1)).max(-1)
        y0 = int(0.3 * h)
        found = np.full(w, h, float)
        for x in range(w):
            run = np.convolve((diff[y0:, x] > 0.07).astype(int), np.ones(6, int), "valid")
            hit = np.flatnonzero(run == 6)
            if len(hit):
                found[x] = y0 + hit[0]
        top = np.array([np.median(found[max(0, x - 2) : x + 3]) for x in range(w)])
    return top


def halftone_grid():
    """grey and alpha per dot cell, like portrait.png on the site."""
    rgb = Image.open(ASSETS / "matterhorn.jpg").convert("RGB")
    w, h = rgb.size
    top = skyline(rgb)
    mask = (np.arange(h)[:, None] >= top[None, :]).astype(np.float32)

    # local contrast baked into the grey so the rock survives at this size (as on the site)
    grey = ImageOps.grayscale(rgb).filter(ImageFilter.UnsharpMask(18, 90, 0))
    box = tuple(round(v * s) for v, s in zip(CROP, (w, h, w, h)))
    cols = round(ART_W / CELL)
    rows = round(cols * (box[3] - box[1]) / (box[2] - box[0]))
    g = np.asarray(ImageOps.autocontrast(grey.crop(box), cutoff=1).resize((cols, rows), Image.BOX), np.float32) / 255
    m = Image.fromarray((mask * 255).astype(np.uint8)).crop(box).resize((cols, rows), Image.BOX)
    alpha = np.asarray(m, np.float32) / 255

    # cut edges fade out instead of ending flat: bottom, and the sides where the slopes leave the frame
    y = np.linspace(0, 1, rows)[:, None]
    x = np.linspace(0, 1, cols)[None, :]
    alpha *= np.clip((1 - y) / 0.3, 0, 1) ** 1.2
    alpha *= np.clip(x / 0.12, 0, 1) * np.clip((1 - x) / 0.12, 0, 1)
    return g, alpha


GREY, ALPHA = halftone_grid()


def halftone(theme, ox=0.0, oy=0.0):
    """Dots as zero-length round-capped strokes, one path per size step, which keeps the file small."""
    tone = 1 - GREY**1.5 if theme == "light" else GREY  # same mapping as src/portrait.ts
    r = CELL / 2 * (0.12 + 0.88 * tone) * ALPHA
    steps = 10
    level = np.round(r / (CELL / 2) * steps).astype(int)
    paths = []
    for k in range(1, steps + 1):
        d = []
        for row in range(GREY.shape[0]):
            cs = np.flatnonzero((level[row] == k) & (ALPHA[row] > 8 / 255))
            if not len(cs):
                continue
            y = oy + (row + 0.5) * CELL
            prev = None
            for c in cs:
                x = ox + (c + 0.5) * CELL
                d.append(f"M{x:.5g} {y:.5g}h0" if prev is None else f"m{x - prev:.3g} 0h0")
                prev = x
        if d:
            paths.append(f'<path stroke-width="{k / steps * CELL:.3g}" d="{"".join(d)}"/>')
    t = THEMES[theme]
    return f'<g fill="none" stroke="{t["dots"]}" stroke-linecap="round">{"".join(paths)}</g>'


def star_path():
    """The hand-drawn star, traced to vector outlines (texture kept), in a 0..100 box."""
    img = ImageOps.grayscale(Image.open(ASSETS / "star.jpg"))
    img = img.crop(img.point(lambda v: 255 if v < 128 else 0).getbbox())
    scale = 420 / max(img.size)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    bits = np.asarray(img) < 128
    curves = potrace.Bitmap(~bits).trace(  # potracer fills the False pixels
        turdsize=3, alphamax=1.0, opttolerance=0.4
    )
    s = 100 / max(img.size)
    f = lambda p: f"{p.x * s:.1f} {p.y * s:.1f}"
    d = []
    for curve in curves:
        d.append(f"M{f(curve.start_point)}")
        for seg in curve.segments:
            if seg.is_corner:
                d.append(f"L{f(seg.c)}L{f(seg.end_point)}")
            else:
                d.append(f"C{f(seg.c1)} {f(seg.c2)} {f(seg.end_point)}")
        d.append("Z")
    return "".join(d), (img.width * s, img.height * s)


STAR, STAR_BOX = star_path()


def star(theme, x, y, size):
    """Star with its top-left corner at x, y, `size` units across its longer side."""
    return (
        f'<path transform="translate({x:g} {y:g}) scale({size / 100:g})" fill="{THEMES[theme]["dots"]}" '
        f'fill-rule="evenodd" d="{STAR}"/>'
    )


def art(theme, ox=0.0, oy=0.0):
    """Halftone plus the star, which sits in the empty sky left of the summit."""
    return halftone(theme, ox, oy) + star(theme, ox + 0.12 * ART_W, oy + 8, 40)


ART_H = GREY.shape[0] * CELL

# ---- motion: a few glints on the snow and light snowfall, both off for reduced motion -----

MOTION_CSS = (
    "@keyframes glint{0%,100%{opacity:0;transform:scale(.2)}3%{opacity:1;transform:scale(1)}"
    "7%{opacity:0;transform:scale(.2)}}"
    ".glint{opacity:0;transform-box:fill-box;transform-origin:center;animation:glint 9s ease-in-out infinite}"
    "@keyframes fall{to{transform:translate(var(--dx),var(--dy))}}"
    ".flake{animation:fall linear infinite}"
    "@media (prefers-reduced-motion:reduce){.glint,.flake{display:none}}"
)


def glints(theme, n=14, seed=3):
    """Small four-pointed sparkles on rock where they contrast with the dots (on matching dots they
    vanish), each flashing once in a 9 s cycle."""
    rng = np.random.default_rng(seed)
    lo, hi = (0.3, 0.5) if theme == "light" else (0.55, 0.7)  # where the glint contrasts with the dots
    rows, cols = np.nonzero((GREY > lo) & (GREY < hi) & (ALPHA > 0.95))
    picks, out = [], []
    for i in rng.permutation(len(rows)):
        x, y = (cols[i] + 0.5) * CELL, (rows[i] + 0.5) * CELL
        if all((x - px) ** 2 + (y - py) ** 2 > 18**2 for px, py in picks):
            picks.append((x, y))
        if len(picks) == n:
            break
    a = 3.4  # arm length
    for k, (x, y) in enumerate(picks):
        d = f"M{x - a:.4g} {y:.4g}H{x + a:.4g}M{x:.4g} {y - a:.4g}V{y + a:.4g}"
        out.append(f'<path class="glint" style="animation-delay:{-k * 9 / n - rng.uniform(0, 0.4):.2f}s" d="{d}"/>')
    colour = "#ffffff" if theme == "light" else THEMES[theme]["dots"]  # light: paper, a gap in the ink
    width = 1.1 if theme == "light" else 0.7  # a white line has to clear the ink dots around it
    return f'<g stroke="{colour}" stroke-width="{width}" stroke-linecap="round">{"".join(out)}</g>'


def snow(theme, n=22, seed=5):
    """Sparse flakes drifting down and a little to the right, already falling at load."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        x, r = rng.uniform(0, ART_W), rng.uniform(0.45, 0.9)
        dur = rng.uniform(14, 24)
        out.append(
            f'<circle class="flake" cx="{x:.4g}" cy="-4" r="{r:.2g}" opacity="{rng.uniform(0.35, 0.75):.2f}" '
            f'style="--dx:{rng.uniform(4, 22):.3g}px;--dy:{ART_H + 8:.4g}px;'
            f'animation-duration:{dur:.3g}s;animation-delay:{-rng.uniform(0, dur):.3g}s"/>'
        )
    return f'<g fill="{THEMES[theme]["dots"]}">{"".join(out)}</g>'


KINDS = {"glitter": glints, "snow": snow}
SEASON = "snow"  # what img/art-*.svg shows; switch to "glitter" in spring


def motion(theme, kind):
    return KINDS[kind](theme) if kind in KINDS else ""

# ---- downloads and font ------------------------------------------------------------------


def fetch(url, path):
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "readme-art-script/0.1"})
        path.write_bytes(urllib.request.urlopen(req).read())
    return path


def font_css(text):
    """Newsreader at a fixed optical size and weight, cut down to the glyphs in `text`."""
    font = instancer.instantiateVariableFont(TTFont(ASSETS / "newsreader.woff2"), {"opsz": 16, "wght": 400})
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["kern", "liga"]
    sub = subset.Subsetter(opts)
    sub.populate(text=text)
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    data = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:Newsreader;src:url(data:font/woff2;base64,{data}) format('woff2')}}"


def icon(name):
    url = ICON_URL.format(name)
    if name == "amazonwebservices":  # dropped from Simple Icons in v14; v13 still has it
        url = url.replace("simple-icons@15", "simple-icons@13")
    svg = fetch(url, DATA / "icons" / f"{name}.svg").read_text()
    return re.search(r' d="([^"]+)"', svg).group(1)


# ---- text ------------------------------------------------------------------------------


def stack_row(x, y, t, width):
    out, cx = [], x
    for name, label in STACK:
        if cx + 19 + len(label) * 7.0 > x + width:  # wrap
            cx, y = x, y + 22
        out.append(
            f'<path transform="translate({cx:g} {y - 11:g}) scale(.5833)" fill="{t["mute"]}" d="{icon(name)}"/>'
            f'<text x="{cx + 19:g}" y="{y:g}" font-family="{MONO}" font-size="11.5" fill="{t["mute"]}">{label}</text>'
        )
        cx += 19 + len(label) * 7.0 + 16
    return "".join(out), y


def text_block(x, y, t, serif=20, width=470):
    out = [f'<text x="{x}" y="{y:g}" font-family="{MONO}" font-size="12" fill="{t["mute"]}">{LABEL}</text>']
    y += 34
    for line in INTRO:
        out.append(f'<text x="{x}" y="{y:g}" font-family="{SERIF}" font-size="{serif}" fill="{t["ink"]}">{line}</text>')
        y += serif * 1.3
    y += 12
    for line in LATELY:
        out.append(
            f'<text x="{x}" y="{y:g}" font-family="{MONO}" font-size="12.5" fill="{t["ink"]}">'
            f'<tspan fill="{t["mute"]}">→ </tspan>{line}</text>'
        )
        y += 20
    row, y = stack_row(x, y + 14, t, width)
    return "".join(out) + row, y


ALT = " ".join(
    [LABEL + ".", *INTRO, "; ".join(LATELY) + ".", "Stack: " + ", ".join(l for _, l in STACK) + "."]
)
FONT_CSS = font_css("".join(INTRO))


def svg(w, h, body, title, font=False, css=""):
    style = f"<style>{FONT_CSS if font else ''}{css}</style>" if font or css else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h:g}" width="{w:g}" height="{h:g}" role="img">'
        f"<title>{title}</title>{style}{body}</svg>\n"
    )


# ---- layouts -----------------------------------------------------------------------------


def text_wide(theme):
    """Text on the left, art on the right, one image."""
    t = THEMES[theme]
    w = 848
    text, bottom = text_block(4, 22, t)
    h = max(ART_H, bottom + 8)
    return svg(w, h, art(theme, w - ART_W, (h - ART_H) / 2) + text, ALT, font=True)


def text_narrow(theme):
    """Art on top, text below, for phones."""
    t = THEMES[theme]
    w = 440
    text, bottom = text_block(4, ART_H + 30, t, serif=17.5, width=w - 8)
    return svg(w, bottom + 10, art(theme, (w - ART_W) / 2, 0) + text, ALT, font=True)


def art_only(theme, kind="none"):
    return svg(ART_W, ART_H, art(theme) + motion(theme, kind), "The Matterhorn as a halftone, with a hand-drawn star",
               css=MOTION_CSS if kind != "none" else "")


def stack_only(theme):
    row, y = stack_row(1, 14, THEMES[theme], 440)  # wraps to two lines next to the floated art
    return svg(440, y + 6, row, "Stack: " + ", ".join(l for _, l in STACK))


def main():
    OUT.mkdir(exist_ok=True)
    for theme in THEMES:
        (OUT / f"text-{theme}.svg").write_text(text_wide(theme))
        (OUT / f"text-{theme}-narrow.svg").write_text(text_narrow(theme))
        (OUT / f"art-{theme}.svg").write_text(art_only(theme, SEASON))  # what the README shows
        for kind in KINDS:  # every season's version, for the preview's compare page
            (OUT / f"art-{theme}-{kind}.svg").write_text(art_only(theme, kind))
        (OUT / f"stack-{theme}.svg").write_text(stack_only(theme))


if __name__ == "__main__":
    main()
