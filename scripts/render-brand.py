#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "resvg-py==0.5.0",
#     "fonttools==4.69.1",
#     "uharfbuzz==0.57.0",
# ]
# ///
"""Rebuild every BaseDatum brand asset under assets/brand/ from the mark geometry.

    uv run scripts/render-brand.py                    # masters + every raster
    uv run scripts/render-brand.py --font PATH.ttf    # also re-outline the wordmark
    uv run scripts/render-brand.py --contact OUT.png  # also write a contact sheet

The geometry of both forms and of the animation lives in this file (approved
2026-12-21: "bd on the line", "horizon", and the bd -> horizon loop). All
static marks are plain paths with exact arcs and nonzero winding: every
subpath that adds ink runs clockwise, every hole counter-clockwise, so
overlapping parts union without masks.
The wordmark outlines live in assets/brand/src/wordmark.svg; they are only
regenerated when --font points at Michroma-Regular.ttf.
Output is deterministic: pinned dependencies, fixed float formatting, no
timestamps in PNG or ICO files.
"""

from __future__ import annotations

import argparse
import base64
import math
import re
import struct
import sys
from pathlib import Path

import resvg_py

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "brand"

BLACK = "#000"
WHITE = "#fff"
CARNELIAN = "#8f2f1f"
THEMES = {"light": {"ink": BLACK, "bg": WHITE}, "dark": {"ink": WHITE, "bg": BLACK}}

WORD = "BASEDATUM"
TRACKING = 0.34  # em, as the site's nav wordmark (.nav__word)


# ---------------------------------------------------------------- numbers
def fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ---------------------------------------------------------------- shapes
def ring(cx, cy, r, w):
    """Stroked circle as an even ring: outer clockwise, inner counter-clockwise."""
    o, i = r + w / 2, r - w / 2
    return (
        f"M{fmt(cx - o)} {fmt(cy)}A{fmt(o)} {fmt(o)} 0 1 1 {fmt(cx + o)} {fmt(cy)}"
        f"A{fmt(o)} {fmt(o)} 0 1 1 {fmt(cx - o)} {fmt(cy)}Z"
        f"M{fmt(cx - i)} {fmt(cy)}A{fmt(i)} {fmt(i)} 0 1 0 {fmt(cx + i)} {fmt(cy)}"
        f"A{fmt(i)} {fmt(i)} 0 1 0 {fmt(cx - i)} {fmt(cy)}Z"
    )


def box(x0, y0, x1, y1):
    """Clockwise rectangle."""
    return f"M{fmt(x0)} {fmt(y0)}H{fmt(x1)}V{fmt(y1)}H{fmt(x0)}Z"


def hbar(x0, x1, y, w):  # butt-capped horizontal stroke
    return box(x0, y - w / 2, x1, y + w / 2)


def vbar(x, y0, y1, w):  # butt-capped vertical stroke
    return box(x - w / 2, y0, x + w / 2, y1)


def lens(c1, c2, cy, r):
    """Intersection of two equal discs on one horizontal line, clockwise."""
    m, h = (c1 + c2) / 2, math.sqrt(r * r - ((c2 - c1) / 2) ** 2)
    return (
        f"M{fmt(m)} {fmt(cy - h)}A{fmt(r)} {fmt(r)} 0 0 1 {fmt(m)} {fmt(cy + h)}"
        f"A{fmt(r)} {fmt(r)} 0 0 1 {fmt(m)} {fmt(cy - h)}Z"
    )


# ---------------------------------------------------------------- the two forms
# Both on a 64 x 64 box, exactly as the approved sketches.
def bd_ink(with_lens: bool) -> str:
    """'bd on the line': b and d as mirror images standing on a baseline."""
    d = ring(23, 34, 10, 5) + ring(41, 34, 10, 5)
    d += vbar(10.5, 6, 46.5, 5) + vbar(53.5, 6, 46.5, 5)
    d += hbar(4, 60, 54, 2.5)
    if with_lens:
        d += bd_lens()
    return d


def bd_lens() -> str:
    """Overlap of the two bowls (discs of the rings' outer radius)."""
    return lens(23, 41, 34, 12.5)


def horizon_ink() -> str:
    """A body half risen over a level line, its lower half drawn as an arc."""
    d = "M12 36A20 20 0 0 1 52 36Z"  # filled upper half-disc r=20 at (32,36)
    # Lower half of a circle r=18, stroke 2.5, butt caps: inner edge left to
    # right through the bottom, outer edge back: clockwise.
    i, o = 18 - 1.25, 18 + 1.25
    d += (
        f"M{fmt(32 - i)} 36A{fmt(i)} {fmt(i)} 0 0 0 {fmt(32 + i)} 36"
        f"H{fmt(32 + o)}A{fmt(o)} {fmt(o)} 0 0 1 {fmt(32 - o)} 36Z"
    )
    d += hbar(3, 61, 36, 4)  # the level line
    return d


BOUNDS = {"bd": (4, 6, 60, 55.25), "horizon": (3, 16, 61, 55.25)}  # ink extents


# ---------------------------------------------------------------- the animation
def lerp(a, b, t):
    return a + (b - a) * t


def ease(t):
    return 4 * t**3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def frame(t: float) -> dict[str, str]:
    """Attribute values of the loop at t (0 = bd, 1 = horizon); a port of the
    approved sketch's frame(t)."""
    e = ease(t)
    r, sw, cy, dx = lerp(10, 18, e), lerp(5, 2.5, e), lerp(34, 36, e), lerp(9, 0, e)
    ly, lw, lx = lerp(54, 36, e), lerp(2.5, 4, e), lerp(4, 3, e)
    ang = math.radians(lerp(90, 0, e))
    ln, scx, scy, ssw = lerp(40.5, 12, e), lerp(10.5, 9, e), lerp(26.25, 36, e), lerp(5, 4, e)
    hx, hy = math.cos(ang) * ln / 2, math.sin(ang) * ln / 2
    f = min(1.0, max(0.0, (t - 0.55) / 0.45))
    R = r + sw / 2
    return {
        "disc.d": f"M{fmt(32 - R)} {fmt(cy)}A{fmt(R)} {fmt(R)} 0 0 1 {fmt(32 + R)} {fmt(cy)}Z",
        "disc.opacity": fmt(f),
        "b.cx": fmt(32 - dx),
        "d.cx": fmt(32 + dx),
        "ring.cy": fmt(cy),
        "ring.r": fmt(r),
        "ring.stroke-width": fmt(sw),
        "stems.d": (
            f"M{fmt(scx - hx)} {fmt(scy + hy)}L{fmt(scx + hx)} {fmt(scy - hy)}"
            f"M{fmt(64 - scx + hx)} {fmt(scy + hy)}L{fmt(64 - scx - hx)} {fmt(scy - hy)}"
        ),
        "stems.stroke-width": fmt(ssw),
        "line.d": f"M{fmt(lx)} {fmt(ly)}H{fmt(64 - lx)}",
        "line.stroke-width": fmt(lw),
    }


HOLD, MOVE, STEPS = 1.3, 1.9, 30  # seconds, seconds, samples per move


def timeline():
    """(time s, t) keyframes: hold bd, move, hold horizon, move back."""
    k = [(0.0, 0.0), (HOLD, 0.0)]
    k += [(HOLD + MOVE * i / STEPS, i / STEPS) for i in range(1, STEPS + 1)]
    k += [(2 * HOLD + MOVE, 1.0)]
    k += [(2 * HOLD + MOVE + MOVE * i / STEPS, 1 - i / STEPS) for i in range(1, STEPS + 1)]
    return k, 2 * (HOLD + MOVE)


def animated_svg(ink: str, background: str | None = None) -> str:
    """bd -> horizon loop in SMIL; with animation off it shows bd."""
    keys, period = timeline()
    frames = [frame(t) for _, t in keys]
    times = ";".join(fmt(s / period) for s, _ in keys)

    def anim(key):
        attr = key.split(".", 1)[1]
        return (
            f'<animate attributeName="{attr}" dur="{fmt(period)}s" repeatCount="indefinite" '
            f'calcMode="linear" keyTimes="{times}" values="{";".join(f[key] for f in frames)}"/>'
        )

    f0 = frames[0]
    body = rect(0, 0, 64, 64, background) if background else ""
    body += f'<g fill="none" stroke="{ink}" stroke-linecap="butt">\n'
    body += (
        f'<path d="{f0["disc.d"]}" fill="{ink}" stroke="none" opacity="{f0["disc.opacity"]}">'
        f'{anim("disc.d")}{anim("disc.opacity")}</path>\n'
    )
    for side in ("b", "d"):
        body += (
            f'<circle cx="{f0[side + ".cx"]}" cy="{f0["ring.cy"]}" r="{f0["ring.r"]}" '
            f'stroke-width="{f0["ring.stroke-width"]}">'
            f'{anim(side + ".cx")}{anim("ring.cy")}{anim("ring.r")}{anim("ring.stroke-width")}</circle>\n'
        )
    for el in ("stems", "line"):
        body += (
            f'<path d="{f0[el + ".d"]}" stroke-width="{f0[el + ".stroke-width"]}">'
            f'{anim(el + ".d")}{anim(el + ".stroke-width")}</path>\n'
        )
    body += "</g>\n"
    return svg_doc((0, 0, 64, 64), body, title="BaseDatum")


# ---------------------------------------------------------------- svg text
def svg_doc(view, body, width=None, height=None, title="BaseDatum"):
    x, y, w, h = view
    width = fmt(w) if width is None else width
    height = fmt(h) if height is None else height
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{fmt(x)} {fmt(y)} {fmt(w)} {fmt(h)}" '
        f'width="{width}" height="{height}">\n<title>{title}</title>\n{body}</svg>\n'
    )


def rect(x, y, w, h, fill, r=0):
    rr = f' rx="{fmt(r)}"' if r else ""
    return f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(w)}" height="{fmt(h)}"{rr} fill="{fill}"/>\n'


def path(d, fill, cls=None):
    c = f' class="{cls}"' if cls else f' fill="{fill}"'
    return f'<path{c} d="{d}"/>\n'


def placed(d, fill, bounds, cx, cy, scale):
    """Path whose ink bounds are centred on (cx, cy) at `scale` user units per unit."""
    x0, y0, x1, y1 = bounds
    tx, ty = cx - (x0 + x1) / 2 * scale, cy - (y0 + y1) / 2 * scale
    return f'<g transform="matrix({fmt(scale)} 0 0 {fmt(scale)} {fmt(tx)} {fmt(ty)})">\n{path(d, fill)}</g>\n'


# ---------------------------------------------------------------- wordmark
def outline_wordmark(font_path: Path):
    """Shape WORD with HarfBuzz (kerning on), apply tracking, write outlines."""
    import uharfbuzz as hb
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    data = font_path.read_bytes()
    tt = TTFont(font_path)
    upm = tt["head"].unitsPerEm
    cap = tt["OS/2"].sCapHeight
    buf = hb.Buffer()
    buf.add_str(WORD)
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(data)), buf, {"kern": True, "liga": True})
    glyphs, order = tt.getGlyphSet(), tt.getGlyphOrder()
    pen = SVGPathPen(glyphs, ntos=lambda v: fmt(v))
    x, track = 0, TRACKING * upm
    infos = list(zip(buf.glyph_infos, buf.glyph_positions))
    for n, (info, pos) in enumerate(infos):
        glyphs[order[info.codepoint]].draw(TransformPen(pen, (1, 0, 0, -1, x + pos.x_offset, -pos.y_offset)))
        x += pos.x_advance + (track if n < len(infos) - 1 else 0)  # no tracking after the last letter
    version = tt["name"].getDebugName(5) or ""
    src = OUT / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "wordmark.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {-cap} {fmt(x)} {cap}" '
        f'data-upm="{upm}" data-cap="{cap}" '
        f'data-font="Michroma Regular {version} (OFL-1.1), tracking {TRACKING}em">\n'
        f'<path d="{pen.getCommands()}"/>\n</svg>\n'
    )


def load_wordmark():
    text = (OUT / "src" / "wordmark.svg").read_text()
    meta = {k: float(v) for k, v in re.findall(r'data-(upm|cap)="(-?[\d.]+)"', text)}
    d = re.search(r'<path d="([^"]+)"', text).group(1)
    return d, meta


def transform_d(d: str, s: float, tx: float, ty: float):
    """Bake scale+translate into absolute path data (M/L/H/V/Q/C/Z); return d and bbox."""
    out, xs, ys = [], [], []
    for cmd, args in re.findall(r"([MLHVQCZ])([^MLHVQCZ]*)", d):
        nums = [float(n) for n in re.findall(r"-?[\d.]+(?:e-?\d+)?", args)]
        if cmd in "MLQC":
            pts = []
            for i in range(0, len(nums), 2):
                X, Y = tx + nums[i] * s, ty + nums[i + 1] * s
                xs.append(X)
                ys.append(Y)
                pts.append(f"{fmt(X)} {fmt(Y)}")
            out.append(cmd + " ".join(pts))
        elif cmd == "H":
            X = [tx + n * s for n in nums]
            xs += X
            out.append("H" + " ".join(fmt(v) for v in X))
        elif cmd == "V":
            Y = [ty + n * s for n in nums]
            ys += Y
            out.append("V" + " ".join(fmt(v) for v in Y))
        else:
            out.append("Z")
    return "".join(out), (min(xs), min(ys), max(xs), max(ys))


def lockup(kind: str, ink: str):
    """Horizon + BASEDATUM. Horizontal: caps centred on the level line.
    Stacked: caps centred under the mark."""
    word_d, meta = load_wordmark()
    mx0, my0, mx1, my1 = BOUNDS["horizon"]
    if kind == "horizontal":
        cap = 8  # mark units; the half-disc is 20 tall
        s = cap / meta["cap"]
        d, (wx0, wy0, wx1, wy1) = transform_d(word_d, s, mx1 + 14, 36 + cap / 2)
    else:
        cap = 6
        s = cap / meta["cap"]
        _, (bx0, _, bx1, _) = transform_d(word_d, s, 0, 0)
        d, (wx0, wy0, wx1, wy1) = transform_d(word_d, s, 32 - (bx0 + bx1) / 2, my1 + 12 + cap)
    pad = 2
    x0, y0 = min(mx0, wx0) - pad, min(my0, wy0) - pad
    x1, y1 = max(mx1, wx1) + pad, max(my1, wy1) + pad
    view = (math.floor(x0), math.floor(y0), math.ceil(x1) - math.floor(x0), math.ceil(y1) - math.floor(y0))
    body = path(horizon_ink(), ink) + path(d, ink)
    return svg_doc(view, body), view


# ---------------------------------------------------------------- output
def render(svg: str, width: int, height: int | None = None, system_fonts: bool = False) -> bytes:
    return bytes(
        resvg_py.svg_to_bytes(svg_string=svg, width=width, height=height or width, skip_system_fonts=not system_fonts)
    )


def write(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode()
    if not p.exists() or p.read_bytes() != data:
        p.write_bytes(data)


def ico(pngs: list[tuple[int, bytes]]) -> bytes:
    """ICO with PNG-compressed entries (Windows Vista+, all browsers)."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    off = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in pngs:
        b = size if size < 256 else 0
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(data), off + len(blobs))
        blobs += data
    return head + entries + blobs


def max_radius(form):
    """Farthest ink point from the centre of the ink bounds (corners of bars)."""
    x0, y0, x1, y1 = BOUNDS[form]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if form == "horizon":  # the ends of the level line, y 34..38
        return max(math.dist((cx, cy), (3, y)) for y in (34, 38))
    return max(math.dist((cx, cy), p) for p in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)))


def tile(px, form, ink, bg, scale_frac, radius_frac=0.0):
    """Square of `px` units: background (optionally rounded) + centred mark;
    the 64-unit box is drawn `scale_frac * px` wide."""
    d = horizon_ink() if form == "horizon" else bd_ink(False)
    body = rect(0, 0, px, px, bg, px * radius_frac) if bg else ""
    body += placed(d, ink, BOUNDS[form], px / 2, px / 2, px * scale_frac / 64)
    return svg_doc((0, 0, px, px), body)


def in_circle(form, frac):
    """scale_frac that puts every ink point within `frac` of a centred circle's radius."""
    return frac * 0.5 / max_radius(form) * 64


def build(contact: Path | None):
    masters = {}

    def master(name, svg):
        masters[name] = svg
        write(OUT / name, svg)

    full = (0, 0, 64, 64)
    forms = {"horizon": horizon_ink(), "bd": bd_ink(False)}
    for stem, d in forms.items():
        master(f"{stem}.svg", svg_doc(full, path(d, BLACK)))
        master(f"{stem}-dark.svg", svg_doc(full, path(d, WHITE)))
        master(f"{stem}-on-white.svg", svg_doc(full, rect(0, 0, 64, 64, WHITE) + path(d, BLACK)))
        master(f"{stem}-on-black.svg", svg_doc(full, rect(0, 0, 64, 64, BLACK) + path(d, WHITE)))
    # The sketch's variant: the overlap of the bowls in carnelian, under the ink.
    master("bd-carnelian.svg", svg_doc(full, path(bd_lens(), CARNELIAN) + path(forms["bd"], BLACK)))
    master("bd-carnelian-dark.svg", svg_doc(full, path(bd_lens(), CARNELIAN) + path(forms["bd"], WHITE)))
    master("mark-animated.svg", animated_svg(BLACK))
    master("mark-animated-dark.svg", animated_svg(WHITE))
    lockups = {}
    for kind in ("horizontal", "stacked"):
        for theme, suffix in (("light", ""), ("dark", "-dark")):
            svg, view = lockup(kind, THEMES[theme]["ink"])
            lockups[(kind, theme)] = (svg, view)
            master(f"lockup-{kind}{suffix}.svg", svg)

    png = OUT / "png"
    for name in ("horizon", "horizon-dark", "bd", "bd-dark", "bd-carnelian", "bd-carnelian-dark"):
        for px in (16, 32, 48, 64, 128, 256, 512, 1024):
            write(png / f"{name}-{px}.png", render(masters[f"{name}.svg"], px))
    for (kind, theme), (svg, view) in lockups.items():
        suffix = "-dark" if theme == "dark" else ""
        for h in (128, 512):
            write(png / f"lockup-{kind}{suffix}-{h}.png", render(svg, round(h * view[2] / view[3]), h))

    # Favicons: the horizon, white on a rounded black tile for the ICO (reads
    # on light and dark tab bars); the SVG follows the colour scheme.
    fav = OUT / "favicon"
    write(fav / "favicon.ico", ico([(px, render(tile(64, "horizon", WHITE, BLACK, 0.94, 0.1875), px)) for px in (16, 32, 48)]))
    write(
        fav / "favicon.svg",
        svg_doc(
            (2, 2, 60, 60),
            f"<style>path{{fill:{BLACK}}}@media (prefers-color-scheme:dark){{path{{fill:{WHITE}}}}}</style>\n"
            f'<path d="{horizon_ink()}"/>\n',
        ),
    )
    write(fav / "apple-touch-icon.png", render(tile(180, "horizon", WHITE, BLACK, 0.78), 180))
    write(fav / "icon-192.png", render(tile(192, "horizon", WHITE, BLACK, 0.78), 192))
    write(fav / "icon-512.png", render(tile(512, "horizon", WHITE, BLACK, 0.78), 512))
    # Maskable: every ink point inside the 40 % safe-zone radius, 5 % margin.
    write(fav / "icon-maskable-512.png", render(tile(512, "horizon", WHITE, BLACK, in_circle("horizon", 0.8 * 0.95)), 512))
    write(
        fav / "site.webmanifest",
        """{
  "name": "BaseDatum",
  "short_name": "BaseDatum",
  "icons": [
    { "src": "/icon-192.png", "sizes": "192x192", "type": "image/png" },
    { "src": "/icon-512.png", "sizes": "512x512", "type": "image/png" },
    { "src": "/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable" }
  ],
  "theme_color": "#000000",
  "background_color": "#000000",
  "display": "standalone"
}
""",
    )

    # Avatar: the level line's ends stay inside 80 % of a circular crop, which
    # also clears GitHub's rounded square.
    afrac = in_circle("horizon", 0.8)
    write(OUT / "avatar.png", render(tile(1024, "horizon", WHITE, BLACK, afrac), 1024))
    write(OUT / "avatar-light.png", render(tile(1024, "horizon", BLACK, WHITE, afrac), 1024))

    # Open Graph: the stacked lockup, white on black.
    svg, (vx, vy, vw, vh) = lockups[("stacked", "dark")]
    inner = re.search(r"</title>\n(.*)</svg>", svg, re.S).group(1)
    s = 630 * 0.56 / vh
    tx, ty = 600 - (vx + vw / 2) * s, 315 - (vy + vh / 2) * s
    og = rect(0, 0, 1200, 630, BLACK) + f'<g transform="matrix({fmt(s)} 0 0 {fmt(s)} {fmt(tx)} {fmt(ty)})">\n{inner}</g>\n'
    write(OUT / "og.png", render(svg_doc((0, 0, 1200, 630), og), 1200, 630))

    if contact:
        write(contact, contact_sheet(masters))


def contact_sheet(masters):
    """Every master on white and black at 512, 64, 32, 16 px (small ones
    repeated at 4x and 8x, nearest neighbour), then the rasters."""
    W, TEST = 1500, "#56708a"
    rows, y = [], 0

    def image(x, y0, data, w, h, scale=1):
        b = base64.b64encode(data).decode()
        rows.append(
            f'<image x="{x}" y="{y0}" width="{w * scale}" height="{h * scale}" '
            f'image-rendering="optimizeSpeed" href="data:image/png;base64,{b}"/>'
        )
        return x + w * scale + 24

    def strip(bg, label, height, fill):
        nonlocal y
        rows.append(rect(0, y, W, height, bg))
        rows.append(f'<text x="20" y="{y + 22}" font-size="15" font-family="monospace" fill="{fill}">{label}</text>')
        top = y + 36
        y += height
        return top

    def mark_row(name, bg, fill):
        svg = masters[name]
        top = strip(bg, f"{name} on {bg}", 580, fill)
        x = 20
        for px in (512, 64, 32, 16):
            x = image(x, top, render(svg, px), px, px)
        for px, sc in ((32, 4), (16, 8)):
            x = image(x, top, render(svg, px), px, px, sc)

    for stem in ("horizon", "bd", "bd-carnelian", "mark-animated"):
        mark_row(f"{stem}.svg", WHITE, BLACK)
        mark_row(f"{stem}-dark.svg", BLACK, WHITE)
    for name in ("horizon-on-white.svg", "horizon-on-black.svg", "bd-on-white.svg", "bd-on-black.svg"):
        mark_row(name, TEST, WHITE)
    for name in sorted(n for n in masters if n.startswith("lockup")):
        dark = "dark" in name
        top = strip(BLACK if dark else WHITE, name, 260, WHITE if dark else BLACK)
        view = [float(v) for v in re.search(r'viewBox="([^"]+)"', masters[name]).group(1).split()]
        x = 20
        for h in (192, 64, 32):
            x = image(x, top, render(masters[name], round(h * view[2] / view[3]), h), round(h * view[2] / view[3]), h)

    def files(label, paths, size):
        top = strip(TEST, label, size + 60, WHITE)
        x = 20
        for p in paths:
            data = (OUT / p).read_bytes()
            w, h = struct.unpack(">II", data[16:24])
            x = image(x, top, data, round(w * size / h), size)

    files("favicon/: apple-touch-icon, icon-192, icon-512, icon-maskable-512",
          ["favicon/apple-touch-icon.png", "favicon/icon-192.png", "favicon/icon-512.png", "favicon/icon-maskable-512.png"], 256)
    files("avatar, avatar-light, og", ["avatar.png", "avatar-light.png", "og.png"], 256)
    return render(svg_doc((0, 0, W, y), "".join(rows), title="contact"), W, y, system_fonts=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--font", type=Path, help="Michroma-Regular.ttf: re-outline the wordmark first")
    ap.add_argument("--contact", type=Path, help="also write a contact-sheet PNG here")
    args = ap.parse_args()
    if args.font:
        outline_wordmark(args.font)
    if not (OUT / "src" / "wordmark.svg").exists():
        sys.exit("assets/brand/src/wordmark.svg missing: run once with --font Michroma-Regular.ttf")
    build(args.contact)


if __name__ == "__main__":
    main()
