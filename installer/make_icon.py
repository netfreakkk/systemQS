"""Generate multi-size OriginIsland.ico from vector art for EXE & Setup wizard."""

import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ICO = os.path.join(ROOT, "installer", "OriginIsland.ico")


def make_ico():
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark rounded app tile background
    pad = 24
    draw.rounded_rectangle([pad, pad, size - pad, size - pad], radius=112, fill=(10, 11, 18, 255))
    draw.rounded_rectangle(
        [pad + 4, pad + 4, size - pad - 4, size - pad - 4],
        radius=108,
        outline=(167, 139, 250, 95),
        width=6,
    )

    # Dynamic Island sleek capsule near top-center
    draw.rounded_rectangle([96, 118, 416, 206], radius=44, fill=(2, 2, 4, 255), outline=(99, 102, 241, 180), width=5)
    # Glowing indicator & equalizer dots inside capsule
    draw.ellipse([128, 150, 152, 174], fill=(52, 211, 153, 255))
    bars = [
        (308, 146, 318, 178, (56, 189, 248, 255)),
        (328, 136, 338, 188, (129, 140, 248, 255)),
        (348, 142, 358, 182, (244, 114, 182, 255)),
        (368, 150, 378, 174, (52, 211, 153, 255)),
    ]
    for x0, y0, x1, y1, col in bars:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=5, fill=col)

    # Crisp 4-point gradient-inspired sparkle emblem underneath
    cx, cy = 256, 326
    r_out, r_in = 84, 26
    pts = []
    import math
    for i in range(8):
        ang = i * (math.pi / 4.0) - math.pi / 2.0
        r = r_out if i % 2 == 0 else r_in
        pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    draw.polygon(pts, fill=(167, 139, 250, 255))
    draw.ellipse([cx - 18, cy - 18, cx + 18, cy + 18], fill=(244, 114, 182, 255))

    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(OUT_ICO, format="ICO", sizes=sizes)
    print(f"Generated {OUT_ICO} ({os.path.getsize(OUT_ICO)} bytes)")


if __name__ == "__main__":
    make_ico()
