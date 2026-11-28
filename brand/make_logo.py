"""Grinlite logo assets, generated from geometry and real font outlines.

The mark is a lens. A straight line (a line of code) runs through it; inside the lens one piece
of the line is displaced and lit: the line that is off, seen through Grinlite's glass. It comes
in two renderings from the same geometry:

  flat   one or two colours, no effects: README, favicon, small sizes, print
  glass  the desktop app icon and window badge: a glass lens on a dark squircle tile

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

CX, CY = 70, 60           # lens centre, off-centre on purpose (a centred lens reads as a face)
R = 25                    # lens radius
LINE_W = 9                # stroke of the code line
SHIFT = 8                 # how far the line is displaced inside the lens
MAG = 1.35                # a lens magnifies: the line inside is thicker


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


# --------------------------------------------------------------------------- flat mark

def mark_flat(variant: str = "ring", ink: str = INK, accent: str | None = SIGNAL, bg: str = PAPER, uid: str = "f") -> str:
    """variant 'solid': a solid lens with the displaced line cut through it.
       variant 'ring':  an outlined lens."""
    out = []
    gap = 5
    left_end = CX - R - gap
    right_start = CX + R + gap
    # the line outside the lens
    out.append(f'<path d="M{8 + LINE_W / 2} {CY}H{f(left_end - LINE_W / 2)}M{f(right_start + LINE_W / 2)} {CY}H{112 - LINE_W / 2}" '
               f'stroke="{ink}" stroke-width="{LINE_W}" stroke-linecap="round" fill="none"/>')
    y = CY + SHIFT
    inner_r = R - (0 if variant == "solid" else 5)
    half = math.sqrt(max(inner_r ** 2 - SHIFT ** 2, 0)) - (7 if variant == "solid" else 5)
    seg = f'M{f(CX - half + LINE_W / 2)} {y}H{f(CX + half - LINE_W / 2)}'
    lit = accent or (bg if variant == "solid" else ink)
    if variant == "solid":
        out.append(f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="{ink}"/>')
        out.append(f'<path d="{seg}" stroke="{lit}" stroke-width="{f(LINE_W * MAG)}" stroke-linecap="round" fill="none"/>')
    else:
        out.append(f'<circle cx="{CX}" cy="{CY}" r="{R - 2.5}" fill="none" stroke="{ink}" stroke-width="5"/>')
        out.append(f'<path d="{seg}" stroke="{lit}" stroke-width="{f(LINE_W * MAG)}" stroke-linecap="round" fill="none"/>')
    return "".join(out)


# --------------------------------------------------------------------------- glass mark

def mark_glass(uid: str = "g", tile: bool = True) -> str:
    """The app icon: a glass lens on a dark squircle. Highlights are material, not glow."""
    d = squircle()
    defs = f"""<defs>
  <linearGradient id="{uid}t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#22272B"/><stop offset="1" stop-color="#0E1012"/></linearGradient>
  <linearGradient id="{uid}lens" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".20"/><stop offset=".55" stop-color="#FFFFFF" stop-opacity=".06"/><stop offset="1" stop-color="#FFFFFF" stop-opacity=".12"/></linearGradient>
  <linearGradient id="{uid}rim" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".85"/><stop offset=".45" stop-color="#FFFFFF" stop-opacity=".18"/><stop offset="1" stop-color="#FFFFFF" stop-opacity=".45"/></linearGradient>
  <clipPath id="{uid}c"><circle cx="{CX}" cy="{CY}" r="{R}"/></clipPath>
  <filter id="{uid}b" x="-10%" y="-50%" width="120%" height="200%"><feGaussianBlur stdDeviation="1.6"/></filter>
</defs>"""
    parts = [defs]
    if tile:
        parts.append(f'<path d="{d}" fill="url(#{uid}t)"/>')
        parts.append(f'<path d="{d}" fill="none" stroke="#FFFFFF" stroke-opacity=".10" stroke-width="1.5"/>')
    line = "#E9EDEA"
    gap = 4
    parts.append(f'<path d="M{18 + LINE_W / 2} {CY}H{f(CX - R - gap - LINE_W / 2)}M{f(CX + R + gap + LINE_W / 2)} {CY}H{104 - LINE_W / 2}" '
                 f'stroke="{line}" stroke-width="{LINE_W}" stroke-linecap="round" fill="none"/>')
    # inside the lens: a faint ghost where the line should be, and the displaced line, lit
    parts.append(f'<g clip-path="url(#{uid}c)">'
                 f'<rect x="{CX - R}" y="{CY - R}" width="{2 * R}" height="{2 * R}" fill="#0B0D0E" fill-opacity=".55"/>'
                 f'<path d="M{CX - R} {CY}H{CX + R}" stroke="{line}" stroke-opacity=".16" stroke-width="{LINE_W}" filter="url(#{uid}b)"/>'
                 f'<path d="M{f(CX - 14)} {CY + SHIFT}H{f(CX + 14)}" stroke="{SIGNAL_GLASS}" stroke-width="{f(LINE_W * MAG)}" stroke-linecap="round"/>'
                 f'</g>')
    # the glass itself: a light fill, a rim that catches light top-left, a soft specular arc
    parts.append(f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="url(#{uid}lens)"/>')
    parts.append(f'<circle cx="{CX}" cy="{CY}" r="{R - 0.75}" fill="none" stroke="url(#{uid}rim)" stroke-width="1.5"/>')
    a0, a1 = math.radians(200), math.radians(255)
    rr = R - 5
    parts.append(f'<path d="M{f(CX + rr * math.cos(a0))} {f(CY + rr * math.sin(a0))}A{rr} {rr} 0 0 1 {f(CX + rr * math.cos(a1))} {f(CY + rr * math.sin(a1))}" '
                 f'stroke="#FFFFFF" stroke-opacity=".55" stroke-width="2.2" stroke-linecap="round" fill="none"/>')
    return "".join(parts)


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
    """Mark + wordmark; the wordmark's x-height band is centred on the lens."""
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
        lockup_svg(120, mark_flat(ink=PAPER, accent=SIGNAL_GLASS, bg=INK, uid="lr"), ink=PAPER), encoding="utf-8")
    write_lab()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("grinlite-*.svg"))))


def write_lab() -> None:
    def row(label, content, cls=""):
        return f'<section class="{cls}"><h2>{label}</h2><div class="r">{content}</div></section>'

    glass_sizes = "".join(svg(mark_glass(uid=f"gs{s}"), s) for s in (180, 96, 48, 32, 16))
    flat_sizes = "".join(svg(mark_flat(uid=f"fs{s}"), s) for s in (120, 64, 32, 16))
    variants = (svg(mark_flat("solid", uid="v1"), 96) + svg(mark_flat("solid", accent=None, uid="v2"), 96)
                + svg(mark_flat("ring", uid="v3"), 96) + svg(mark_flat("ring", accent=None, uid="v4"), 96))
    words = "".join(f'<figure>{wordmark_svg(48, which=k)}<figcaption>{k}</figcaption></figure>' for k in WORDMARKS)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Grinlite logo lab</title>
<style>
  body {{ margin: 0; background: {PAPER}; color: {INK}; font: 13px/1.4 system-ui, sans-serif; }}
  section {{ padding: 26px 34px; border-bottom: 1px solid #d5d8d4; }}
  section.dark {{ background: {INK}; color: {PAPER}; border-color: #2b2f31; }}
  section.wall {{ background: radial-gradient(circle at 20% 20%, #3a6f8f 0, transparent 45%), radial-gradient(circle at 80% 70%, #b0563c 0, transparent 40%), #1c2a33; color: #fff; }}
  h2 {{ font: 600 12px/1 system-ui; margin: 0 0 18px; opacity: .65; }}
  .r {{ display: flex; flex-wrap: wrap; gap: 34px; align-items: center; }}
  figure {{ margin: 0; }} figcaption {{ font-size: 11px; opacity: .55; margin-top: 8px; }}
</style></head><body>
{row("App icon (glass) on a desktop wallpaper", glass_sizes, "wall")}
{row("Lockup with the glass mark", lockup_svg(110, mark_glass(uid="h0")))}
{row("Lockup, flat (ring)", lockup_svg(110, mark_flat(uid="h1")))}
{row("Lockup on dark", lockup_svg(110, mark_flat(ink=PAPER, accent=SIGNAL_GLASS, bg=INK, uid="h2"), ink=PAPER), "dark")}
{row("Flat mark at 120, 64, 32, 16 px", flat_sizes)}
{row("Flat variants: solid, solid one colour, ring, ring one colour", variants)}
{row("Wordmark candidates", words)}
</body></html>"""
    (OUT / "logo-lab.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
