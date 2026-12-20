"""Erzeugt das Tachyon-Logo: flach, Petrol, ein Teilchen mit seinem Tscherenkow-Kegel

Bewusst ohne Leuchten und Verlauf, damit es auch in 16 Pixeln klar bleibt
"""

import sys
from pathlib import Path

import cairocffi as cairo

PETROL = (0x0F / 255, 0x6E / 255, 0x7E / 255)
CONE = (0xBF / 255, 0xE6 / 255, 0xEC / 255)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">
  <rect x="0.5" y="0.5" width="15" height="15" rx="3" fill="#0f6e7e"/>
  <path d="M11.5 4.5 L3 9.5 M11.5 4.5 L6.5 13" stroke="#bfe6ec" stroke-width="1.4" stroke-linecap="round" fill="none"/>
  <circle cx="11.5" cy="4.5" r="1.9" fill="#ffffff"/>
</svg>
"""


def draw(ctx, s: float) -> None:
    k = s / 16
    ctx.scale(k, k)
    r = 3
    ctx.new_sub_path()
    ctx.arc(15.5 - r, 0.5 + r, r, -1.5708, 0)
    ctx.arc(15.5 - r, 15.5 - r, r, 0, 1.5708)
    ctx.arc(0.5 + r, 15.5 - r, r, 1.5708, 3.1416)
    ctx.arc(0.5 + r, 0.5 + r, r, 3.1416, 4.7124)
    ctx.close_path()
    ctx.set_source_rgb(*PETROL)
    ctx.fill()
    ctx.set_source_rgb(*CONE)
    ctx.set_line_width(1.4)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.move_to(11.5, 4.5)
    ctx.line_to(3, 9.5)
    ctx.move_to(11.5, 4.5)
    ctx.line_to(6.5, 13)
    ctx.stroke()
    ctx.arc(11.5, 4.5, 1.9, 0, 6.2832)
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()


def png(path: Path, size: int) -> None:
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    draw(cairo.Context(surf), size)
    surf.write_to_png(str(path))


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "logo.svg").write_text(SVG, encoding="utf-8")
    for n in (512, 192, 32):
        png(out / f"logo-{n}.png", n)
    from PIL import Image

    Image.open(out / "logo-512.png").save(out / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
