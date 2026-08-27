"""Draw the app icon and write assets/icon.png (+ .ico for Windows).

Run with any Python that has Pillow: ``python packaging/make_icon.py``.
The icon is a rounded blue square with a white clock face - drawn at 8x and
downsampled so the edges stay crisp at small sizes.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent.parent / "assets"
ACCENT_TOP = (41, 141, 255)
ACCENT_BOTTOM = (0, 96, 216)


def draw(size: int) -> Image.Image:
    scale = 8
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    canvas = ImageDraw.Draw(image)

    # Rounded-square background with a vertical gradient.
    radius = big * 0.225
    gradient = Image.new("RGBA", (1, big))
    for y in range(big):
        t = y / big
        gradient.putpixel((0, y), tuple(
            round(a + (b - a) * t) for a, b in zip(ACCENT_TOP, ACCENT_BOTTOM)
        ) + (255,))
    gradient = gradient.resize((big, big))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=radius, fill=255)
    image.paste(gradient, (0, 0), mask)

    # Clock face.
    centre = big / 2
    face_radius = big * 0.30
    canvas.ellipse((centre - face_radius, centre - face_radius,
                    centre + face_radius, centre + face_radius),
                   fill=(255, 255, 255, 255))

    # Hour ticks at 12/3/6/9.
    for angle in (0, 90, 180, 270):
        rad = math.radians(angle)
        outer, inner = face_radius * 0.88, face_radius * 0.74
        canvas.line(
            (centre + inner * math.sin(rad), centre - inner * math.cos(rad),
             centre + outer * math.sin(rad), centre - outer * math.cos(rad)),
            fill=ACCENT_BOTTOM + (255,), width=max(scale, big // 40),
        )

    # Hands at ten past ten, the classic watch pose.
    hand_width = max(scale, big // 26)
    for angle, length in ((-50, 0.48), (60, 0.68)):
        rad = math.radians(angle)
        canvas.line(
            (centre, centre,
             centre + face_radius * length * math.sin(rad),
             centre - face_radius * length * math.cos(rad)),
            fill=ACCENT_BOTTOM + (255,), width=hand_width,
        )
    pin = hand_width * 0.9
    canvas.ellipse((centre - pin, centre - pin, centre + pin, centre + pin),
                   fill=ACCENT_BOTTOM + (255,))

    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    draw(512).save(ASSETS / "icon.png")
    draw(256).save(
        ASSETS / "icon.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Wrote {ASSETS / 'icon.png'} and {ASSETS / 'icon.ico'}")


if __name__ == "__main__":
    main()
