"""Render the workspace's fan mark for Explorer and the notification area."""

import math


def write_icon(path):
    from PIL import Image, ImageDraw

    scale = 16
    size = 48 * scale
    canvas = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=10 * scale, fill="#fcfaf5", outline="#d3d1c8", width=scale
    )
    for angle in (0, 14, 28, 42, 70, 84, 56):
        cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        accent = angle == 56
        top, width = (2, 5) if accent else (5, 4)
        points = [(10, 36), (10, top), (12 + width, top), (12, 36)]
        draw.polygon(
            [
                (
                    (12 + (x - 12) * cosine - (y - 36) * sine) * scale,
                    (36 + (x - 12) * sine + (y - 36) * cosine) * scale,
                )
                for x, y in points
            ],
            fill="#e34216" if accent else "#20211e",
        )
    canvas.save(path, format="ICO", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
