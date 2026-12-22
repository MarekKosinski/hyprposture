"""Render docs/glow.png: what the warning looks like on a mock desktop.

.venv/bin/python docs/render_preview.py
"""

from pathlib import Path

import cairo

from hyprposture.config import Glow
from hyprposture.overlay import paint_glow

W, H = 1600, 900
style = Glow()
surface = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
cr = cairo.Context(surface)
cr.set_source_rgb(0.09, 0.10, 0.12)
cr.paint()
# A few mock windows so the glow has something to sit over.
for x, y, w, h in ((40, 40, 900, 820), (960, 40, 600, 400), (960, 460, 600, 400)):
    cr.set_source_rgb(0.14, 0.15, 0.18)
    cr.rectangle(x, y, w, h)
    cr.fill()
    cr.set_source_rgb(0.19, 0.20, 0.24)
    cr.rectangle(x, y, w, 34)
    cr.fill()
    cr.set_source_rgb(0.24, 0.25, 0.29)
    for row in range(8):
        cr.rectangle(x + 28, y + 70 + row * 34, (w - 56) * (0.9 - 0.09 * (row % 4)), 10)
        cr.fill()
level = 0.6
paint_glow(cr, W, H, style.color, style.strength * (0.3 + 0.7 * level),
           H * style.width * (0.6 + 0.4 * level))  # fmt: skip
surface.write_to_png(str(Path(__file__).with_name("glow.png")))
