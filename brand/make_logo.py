"""Grinlite logo assets, generated from geometry and real font outlines.

The mark is a G cut from a disc as five lines of code. Four are plain; the crossbar is green and
has slid a step to the right, out of line: the one line that is off, which Grinlite finds. Stripes
read as lines of text at any size, and the shape is a letter, so the mark carries the name.

  flat   one or two colours, no effects: README, favicon, small sizes, print
  glass  the desktop app icon: the same bars on a dark squircle tile with a glass edge

The wordmark is "grinlite" set from real font outlines (fontTools).

    uv run python brand/make_logo.py            # writes the SVG assets and logo-lab.html
"""

from __future__ import annotations

import math
import os
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent
FONTS = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"

INK = "#14171A"
PAPER = "#F2F3F1"
SIGNAL = "#0F9F68"        # flat rendering
SIGNAL_GLASS = "#3DDC97"  # on the dark glass tile

CX, CY = 60, 60
R = 46                    # radius of the disc the bars are cut from
BAR_H = 14.5              # bar thickness
PITCH = 19                # bar centre to bar centre
SHIFT = 10                # how far the green crossbar sits off its place


def f(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


def squircle(size: float = 120, n: float = 5.0, steps: int = 96) -> str:
    """A superellipse (continuous-curvature corners), like an app icon outline."""
    a = size / 2
    pts = []
    for i in range(steps):
        t = 2 * math.pi * i / steps
        c, s = math.cos(t), math.sin(t)
        x = a + a * math.copysign(abs(c) ** (2 / n), c)
        y = a + a * math.copysign(abs(s) ** (2 / n), s)
        pts.append(f"{f(x)} {f(y)}")
    return "M" + "L".join(pts) + "Z"


def bars() -> tuple[list[tuple[float, float, float]], tuple[float, float, float]]:
    """The G as bars (x1, x2, y) cut from one disc: four plain bars and the green crossbar.
    The disc clips them, so the outline stays a circle; the crossbar is clipped by the same
    disc moved SHIFT to the right, so it reads as one slice that slid out of line."""
    ys = [CY + (i - 2) * PITCH for i in range(5)]
    lo, hi = CX - R - 1, CX + R + 1
    plain = [(lo, hi, ys[0]), (lo, CX - 2, ys[1]), (lo, CX - 21, ys[2]), (lo, hi, ys[3]), (lo, hi, ys[4])]
    green = (CX - 4, hi, ys[2])
    return plain, green


def rect(x1: float, x2: float, y: float, h: float = BAR_H) -> str:
    return f'<rect x="{f(x1)}" y="{f(y - h / 2)}" width="{f(x2 - x1)}" height="{f(h)}"/>'


def _bars_svg(uid: str, ink: str, accent: str) -> str:
    plain, green = bars()
    return (f'<defs><clipPath id="{uid}d"><circle cx="{CX}" cy="{CY}" r="{R}"/></clipPath>'
            f'<clipPath id="{uid}s"><circle cx="{CX + SHIFT}" cy="{CY}" r="{R}"/></clipPath></defs>'
            f'<g clip-path="url(#{uid}d)" fill="{ink}">' + "".join(rect(*r) for r in plain) + "</g>"
            f'<g clip-path="url(#{uid}s)" fill="{accent}">{rect(green[0] + SHIFT, green[1] + SHIFT, green[2])}</g>')


# --------------------------------------------------------------------------- flat mark

def mark_flat(ink: str = INK, accent: str | None = SIGNAL, uid: str = "f") -> str:
    # the slid-out slice makes the mark heavier on the right; nudge left to centre it optically
    return f'<g transform="translate(-{f(SHIFT / 2)} 0)">{_bars_svg(uid, ink, accent or ink)}</g>'


# --------------------------------------------------------------------------- glass mark

def mark_glass(uid: str = "g", tile: bool = True) -> str:
    """App icon: dark squircle tile with a glass rim; the bars in light ink and signal green."""
    sq = squircle()
    defs = (f'<defs><linearGradient id="{uid}t" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="#262C30"/><stop offset="1" stop-color="#0D0F11"/></linearGradient>'
            f'<linearGradient id="{uid}r" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="#FFFFFF" stop-opacity=".55"/><stop offset=".5" stop-color="#FFFFFF" stop-opacity=".08"/>'
            f'<stop offset="1" stop-color="#FFFFFF" stop-opacity=".28"/></linearGradient>'
            f'<linearGradient id="{uid}b" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#D2D8D5"/></linearGradient></defs>')
    out = defs
    if tile:
        out += (f'<path d="{sq}" fill="url(#{uid}t)"/>'
                f'<path d="{sq}" fill="none" stroke="url(#{uid}r)" stroke-width="1.6" transform="translate(.8 .8) scale(.9867)"/>')
    k = 0.66
    return out + (f'<g transform="translate({f(CX - CX * k - SHIFT * k / 2)} {f(CY - CY * k)}) scale({k})">'
                  f'{_bars_svg(uid, f"url(#{uid}b)", SIGNAL_GLASS)}</g>')


def svg(body: str, size: int = 120) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" width="{size}" height="{size}" '
            f'role="img" aria-label="Grinlite">{body}</svg>')


# --------------------------------------------------------------------------- the wordmark

def x_height(font_file: str, size: float) -> float:
    font = TTFont(str(FONTS / font_file))
    return font["OS/2"].sxHeight * size / font["head"].unitsPerEm


def text_outline(font_file: str, text: str, size: float = 100, tracking: float = 0) -> tuple[str, float, float, float]:
    font = TTFont(str(FONTS / font_file))
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    scale = size / font["head"].unitsPerEm
    hhea = font["hhea"]
    x = 0.0
    parts = []
    for ch in text:
        g = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[g].draw(TransformPen(pen, (scale, 0, 0, -scale, x, hhea.ascent * scale)))
        parts.append(pen.getCommands())
        x += gs[g].width * scale + tracking
    return " ".join(parts), x - tracking, hhea.ascent * scale, -hhea.descent * scale


WORDMARKS = {
    "satoshi-medium": ("Satoshi-Medium.otf", 0.6),
    "satoshi-bold": ("Satoshi-Bold.otf", -0.5),
    "cabinet-medium": ("CabinetGrotesk-Medium.otf", 0.4),
    "cabinet-bold": ("CabinetGrotesk-Bold.otf", -1.0),
    "clash-medium": ("ClashDisplay-Medium.otf", 0.8),
}
CHOSEN = "satoshi-medium"


def wordmark_svg(height: int = 64, ink: str = INK, which: str = CHOSEN) -> str:
    font_file, tracking = WORDMARKS[which]
    d, w, asc, desc = text_outline(font_file, "grinlite", 100, tracking)
    h = asc + desc
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(w)} {f(h)}" height="{height}" '
            f'width="{f(w * height / h)}" role="img" aria-label="grinlite"><path d="{d}" fill="{ink}"/></svg>')


def lockup_svg(height: int = 96, mark: str = "", ink: str = INK, which: str = CHOSEN) -> str:
    """Mark + wordmark; the wordmark's x-height band is centred on the mark."""
    font_file, tracking = WORDMARKS[which]
    size = 78
    d, w, asc, desc = text_outline(font_file, "grinlite", size, tracking * size / 100)
    xh = x_height(font_file, size)
    word_x = 120 + 8
    word_y = CY - (asc - xh / 2)
    total_w = word_x + w
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(total_w)} 120" height="{height}" '
            f'width="{f(total_w * height / 120)}" role="img" aria-label="Grinlite">{mark}'
            f'<path transform="translate({f(word_x)} {f(word_y)})" d="{d}" fill="{ink}"/></svg>')


# --------------------------------------------------------------------------- outputs

def main() -> None:
    (OUT / "grinlite-mark.svg").write_text(svg(mark_flat(uid="m"), 512), encoding="utf-8")
    (OUT / "grinlite-mark-mono.svg").write_text(svg(mark_flat(accent=None, uid="mm"), 512), encoding="utf-8")
    (OUT / "grinlite-mark-app.svg").write_text(svg(mark_glass(uid="ma"), 512), encoding="utf-8")
    (OUT / "grinlite-wordmark.svg").write_text(wordmark_svg(96), encoding="utf-8")
    (OUT / "grinlite-lockup.svg").write_text(lockup_svg(120, mark_flat(uid="l")), encoding="utf-8")
    (OUT / "grinlite-lockup-glass.svg").write_text(lockup_svg(120, mark_glass(uid="lg")), encoding="utf-8")
    (OUT / "grinlite-lockup-reversed.svg").write_text(
        lockup_svg(120, mark_flat(ink=PAPER, accent=SIGNAL_GLASS, uid="lr"), ink=PAPER), encoding="utf-8")
    write_lab()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("grinlite-*.svg"))))


def write_lab() -> None:
    def row(label, content, cls=""):
        return f'<section class="{cls}"><h2>{label}</h2><div class="r">{content}</div></section>'

    glass_sizes = "".join(svg(mark_glass(uid=f"gs{s}"), s) for s in (180, 96, 48, 32, 16))
    flat_sizes = "".join(svg(mark_flat(uid=f"fs{s}"), s) for s in (120, 64, 32, 16))
    variants = (svg(mark_flat(uid="v1"), 96) + svg(mark_flat(accent=None, uid="v2"), 96)
                + svg(mark_flat(ink=PAPER, accent=SIGNAL_GLASS, uid="v3"), 96))
    words = "".join(f'<figure>{wordmark_svg(48, which=k)}<figcaption>{k}</figcaption></figure>' for k in WORDMARKS)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Grinlite logo lab</title>
<style>
  body {{ margin: 0; background: {PAPER}; color: {INK}; font: 13px/1.4 system-ui, sans-serif; }}
  section {{ padding: 26px 34px; border-bottom: 1px solid #d5d8d4; }}
  section.mid {{ background: #8a9490; }}
  section.dark {{ background: {INK}; color: {PAPER}; border-color: #2b2f31; }}
  section.wall {{ background: radial-gradient(circle at 20% 20%, #3a6f8f 0, transparent 45%), radial-gradient(circle at 80% 70%, #b0563c 0, transparent 40%), #1c2a33; color: #fff; }}
  h2 {{ font: 600 12px/1 system-ui; margin: 0 0 18px; opacity: .65; }}
  .r {{ display: flex; flex-wrap: wrap; gap: 34px; align-items: center; }}
  figure {{ margin: 0; }} figcaption {{ font-size: 11px; opacity: .55; margin-top: 8px; }}
</style></head><body>
{row("App icon (glass) on a desktop wallpaper", glass_sizes, "wall")}
{row("Lockup with the glass mark", lockup_svg(110, mark_glass(uid="h0")))}
{row("Lockup, flat", lockup_svg(110, mark_flat(uid="h1")))}
{row("Lockup on dark", lockup_svg(110, mark_flat(ink=PAPER, accent=SIGNAL_GLASS, uid="h2"), ink=PAPER), "dark")}
{row("Flat mark at 120, 64, 32, 16 px", flat_sizes)}
{row("Flat variants: two colours, one colour, reversed", variants, "mid")}
{row("Wordmark candidates", words)}
</body></html>"""
    (OUT / "logo-lab.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
