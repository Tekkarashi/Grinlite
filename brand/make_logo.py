"""Grinlite logo assets, generated from geometry and real font outlines.

The mark: a solid signal lamp (a disc) cut into vertical slices, one per changed hunk of a
commit. One slice has dropped out of line: the hunk that broke the build. That is the whole
product in one shape. It is flat, one colour, and holds at 16 px.

The wordmark: "grinlite" set from real font outlines (fontTools), tracked by hand.

    uv run python brand/make_logo.py            # writes the SVG assets and logo-lab.html
"""

from __future__ import annotations

import os
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent
FONTS = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"

INK = "#16191B"
PAPER = "#F2F3F1"
SIGNAL = "#0F9F68"  # flat signal green; no gradient, no glow


def f(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


# --------------------------------------------------------------------------- the mark

def mark_body(slices: int = 4, culprit: int = 2, drop: float = 14, gap: float = 7,
              ink: str = INK, accent: str | None = SIGNAL, uid: str = "m") -> str:
    """Disc of radius 44 on a 120 x 120 canvas, cut into `slices` vertical strips."""
    cx, cy, r = 60, 53, 44
    width = (2 * r - gap * (slices - 1)) / slices
    out = [f'<defs><clipPath id="{uid}"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath></defs>']
    for i in range(slices):
        x = cx - r + i * (width + gap)
        dy = drop if i == culprit else 0
        fill = accent if (i == culprit and accent) else ink
        # the strip and its piece of the disc move together
        out.append(f'<g transform="translate(0 {f(dy)})"><rect x="{f(x)}" y="{cy - r - 1}" width="{f(width)}" '
                   f'height="{2 * r + 2}" fill="{fill}" clip-path="url(#{uid})"/></g>')
    return "".join(out)


def mark_svg(size: int = 120, tile: str | None = None, **kw) -> str:
    bg = f'<rect width="120" height="120" rx="26" fill="{tile}"/>' if tile else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" width="{size}" height="{size}" '
            f'role="img" aria-label="Grinlite">{bg}{mark_body(**kw)}</svg>')


# --------------------------------------------------------------------------- the wordmark

def x_height(font_file: str, size: float) -> float:
    font = TTFont(str(FONTS / font_file))
    return font["OS/2"].sxHeight * size / font["head"].unitsPerEm


def text_outline(font_file: str, text: str, size: float = 100, tracking: float = 0,
                 kern: dict[str, float] | None = None) -> tuple[str, float, float, float]:
    """SVG path data for `text` in `font_file` at `size` (cap/x metrics in px). Returns
    (d, advance_width, ascender, descender)."""
    font = TTFont(str(FONTS / font_file))
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    scale = size / upm
    hhea = font["hhea"]
    x = 0.0
    parts = []
    for i, ch in enumerate(text):
        gname = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        # flip y: font units are y-up, SVG is y-down
        tpen = TransformPen(pen, (scale, 0, 0, -scale, x, hhea.ascent * scale))
        gs[gname].draw(tpen)
        parts.append(pen.getCommands())
        pair = text[i:i + 2]
        x += gs[gname].width * scale + tracking + (kern or {}).get(pair, 0)
    return " ".join(parts), x - tracking, hhea.ascent * scale, -hhea.descent * scale


WORDMARKS = {
    "cabinet": ("CabinetGrotesk-Bold.otf", -2.5, {"ri": 1}),
    "cabinet-x": ("CabinetGrotesk-Extrabold.otf", -3, {"ri": 1}),
    "clash": ("ClashDisplay-Semibold.otf", -1.5, {}),
    "satoshi": ("Satoshi-Bold.otf", -3, {}),
    "plex": ("IBMPlexSans-600.ttf", -3, {}),
}
CHOSEN = "cabinet"


def wordmark_svg(height: int = 64, ink: str = INK, which: str = CHOSEN) -> str:
    font_file, tracking, kern = WORDMARKS[which]
    d, w, asc, desc = text_outline(font_file, "grinlite", 100, tracking, kern)
    h = asc + desc
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(w)} {f(h)}" height="{height}" '
            f'width="{f(w * height / h)}" role="img" aria-label="grinlite"><path d="{d}" fill="{ink}"/></svg>')


def lockup_svg(height: int = 96, ink: str = INK, accent: str | None = SIGNAL, which: str = CHOSEN,
               uid: str = "l") -> str:
    """Mark + wordmark, optically aligned: the disc's top sits on the ascender line."""
    font_file, tracking, kern = WORDMARKS[which]
    size = 86
    d, w, asc, desc = text_outline(font_file, "grinlite", size, tracking * size / 100, kern)
    xh = x_height(font_file, size)
    # the wordmark's x-height band is centred on the disc (disc centre y = 53)
    gap = 22
    word_x = 88 + gap  # the disc spans x 0..88 after the shift
    word_y = 53 - (asc - xh / 2)
    total_w = word_x + w
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(total_w)} 120" height="{height}" '
            f'width="{f(total_w * height / 120)}" role="img" aria-label="Grinlite">'
            f'<g transform="translate(-16 0)">{mark_body(ink=ink, accent=accent, uid=uid)}</g>'
            f'<path transform="translate({f(word_x)} {f(word_y)})" d="{d}" fill="{ink}"/></svg>')


# --------------------------------------------------------------------------- outputs

def main() -> None:
    (OUT / "grinlite-mark.svg").write_text(mark_svg(512), encoding="utf-8")
    (OUT / "grinlite-mark-mono.svg").write_text(mark_svg(512, accent=None, uid="mm"), encoding="utf-8")
    (OUT / "grinlite-mark-app.svg").write_text(mark_svg(512, tile=INK, ink=PAPER, uid="ma"), encoding="utf-8")
    (OUT / "grinlite-wordmark.svg").write_text(wordmark_svg(96), encoding="utf-8")
    (OUT / "grinlite-lockup.svg").write_text(lockup_svg(120), encoding="utf-8")
    (OUT / "grinlite-lockup-reversed.svg").write_text(lockup_svg(120, ink=PAPER, uid="lr"), encoding="utf-8")
    for old in ("grinlite-mark-on-light.svg", "grinlite-wordmark-light.svg", "grinlite-lockup-dark.svg"):
        (OUT / old).unlink(missing_ok=True)
    write_lab()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("grinlite-*.svg"))))


def write_lab() -> None:
    def row(label, content, dark=False):
        return f'<section class="{"dark" if dark else ""}"><h2>{label}</h2><div class="r">{content}</div></section>'

    sizes = "".join(mark_svg(s, uid=f"s{s}") for s in (160, 64, 32, 16))
    mono = mark_svg(96, accent=None, uid="mo") + mark_svg(96, tile=INK, ink=PAPER, uid="ap") + mark_svg(32, tile=INK, ink=PAPER, uid="ap2")
    variants = "".join(
        f'<figure>{mark_svg(96, slices=n, culprit=c, drop=dr, uid=f"v{n}{c}{int(dr)}")}<figcaption>{n} slices, slice {c + 1}, drop {int(dr)}</figcaption></figure>'
        for n, c, dr in [(4, 2, 14), (4, 1, 14), (4, 2, 20), (3, 1, 14), (5, 3, 13)])
    words = "".join(f'<figure>{wordmark_svg(52, which=k)}<figcaption>{k}</figcaption></figure>' for k in WORDMARKS)
    lockups = "".join(f'<figure>{lockup_svg(84, which=k, uid=f"lk{k}")}<figcaption>{k}</figcaption></figure>' for k in WORDMARKS)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Grinlite logo lab</title>
<style>
  body {{ margin: 0; background: {PAPER}; color: {INK}; font: 13px/1.4 system-ui, sans-serif; }}
  section {{ padding: 26px 34px; border-bottom: 1px solid #d5d8d4; }}
  section.dark {{ background: {INK}; color: {PAPER}; border-color: #2b2f31; }}
  h2 {{ font: 600 12px/1 system-ui; margin: 0 0 18px; opacity: .6; }}
  .r {{ display: flex; flex-wrap: wrap; gap: 34px; align-items: center; }}
  figure {{ margin: 0; }} figcaption {{ font-size: 11px; opacity: .55; margin-top: 8px; }}
</style></head><body>
{row("Lockup (chosen)", lockup_svg(120, uid="hero"))}
{row("Lockup reversed", lockup_svg(120, ink=PAPER, uid="rev"), dark=True)}
{row("Mark at 160, 64, 32, 16 px", sizes)}
{row("One colour, app tile, favicon tile", mono)}
{row("Slice variations", variants)}
{row("Wordmark candidates", words)}
{row("Lockup candidates", lockups)}
</body></html>"""
    (OUT / "logo-lab.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
