"""Trim the white margins from the network logos in static/img/networks.

Logos are third-party trademarks used to identify the mobile money networks
offered at checkout.  Sources (seeklogo brand pages): M-Pesa, Mixx by Yas
(formerly Tigo Pesa), Airtel Money Tanzania and HaloPesa.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / "static" / "img" / "networks"


def trim(path: Path) -> None:
    image = Image.open(path).convert("RGB")
    pixels = image.load()
    width, height = image.size
    left, top, right, bottom = width, height, 0, 0
    for y in range(height):
        for x in range(width):
            r, g, b = pixels[x, y]
            if r < 245 or g < 245 or b < 245:
                left = min(left, x)
                top = min(top, y)
                right = max(right, x)
                bottom = max(bottom, y)
    if right <= left or bottom <= top:
        return
    pad = 12
    box = (
        max(0, left - pad),
        max(0, top - pad),
        min(width, right + pad),
        min(height, bottom + pad),
    )
    image = image.crop(box)
    if image.height > 160:
        ratio = 160 / image.height
        image = image.resize((max(1, round(image.width * ratio)), 160), Image.LANCZOS)
    image.save(path, optimize=True)
    print(f"{path.name}: {image.width}x{image.height}")


if __name__ == "__main__":
    for logo in sorted(ROOT.glob("*.png")):
        trim(logo)
