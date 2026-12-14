"""Generate flat demo covers and PWA icons (development assets).

Run: python tools/make_covers.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent.parent
UPLOADS = BASE / "static" / "uploads"
ICONS = BASE / "static" / "icons"
FONTS = Path("C:/Windows/Fonts")


def _font(names, size):
    for name in names:
        candidate = FONTS / name
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _bold(size):
    return _font(["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"], size)


def _regular(size):
    return _font(["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"], size)


def _serif_bold(size):
    return _font(["georgiab.ttf", "timesbd.ttf", "DejaVuSerif-Bold.ttf"], size)


def _hex(value):
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _wrap(draw, text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def make_cover(filename: str, title: str, writer: str, background: str, accent: str, ink: str = "#FFFFFF"):
    """800x1200 flat cover: solid base, soft horizon circle, title + writer."""
    width, height = 800, 1200
    bg = _hex(background)
    accent_rgb = _hex(accent)
    ink_rgb = _hex(ink)

    image = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(image)

    # Soft vertical wash so covers do not look completely flat.
    for y in range(height):
        t = y / height
        draw.line([(0, y), (width, y)], fill=_mix(bg, _mix(bg, (0, 0, 0), 0.28), t * 0.55))

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    odraw.ellipse((120, 150, 700, 730), fill=accent_rgb + (38,))
    odraw.ellipse((250, 300, 570, 620), fill=accent_rgb + (55,))
    odraw.rectangle((0, 700, width, 712), fill=accent_rgb + (150,))
    for i in range(5):
        y = 760 + i * 26
        odraw.rectangle((70, y, 70 + (i + 1) * 88, y + 3), fill=accent_rgb + (60,))
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)

    label = _bold(22)
    draw.text((70, 74), "A STORIKA STORY", font=label, fill=accent_rgb)

    size = 74
    title_font = _bold(size)
    lines = _wrap(draw, title, title_font, width - 140)
    while len(lines) > 4 and size > 46:
        size -= 8
        title_font = _bold(size)
        lines = _wrap(draw, title, title_font, width - 140)

    y = 790
    for line in lines:
        draw.text((70, y), line, font=title_font, fill=ink_rgb)
        y += int(size * 1.16)

    draw.rectangle((70, 1030, 150, 1036), fill=accent_rgb)
    writer_font = _serif_bold(34)
    draw.text((70, 1054), writer, font=writer_font, fill=ink_rgb)

    UPLOADS.mkdir(parents=True, exist_ok=True)
    image.save(UPLOADS / filename, "JPEG", quality=88, optimize=True)
    return filename


def make_icons():
    ICONS.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        image = Image.new("RGB", (size, size), _hex("#2B2D6E"))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, size - int(size * 0.12), size, size), fill=_hex("#F5A524"))
        font = _serif_bold(int(size * 0.62))
        text = "S"
        box = draw.textbbox((0, 0), text, font=font)
        x = (size - (box[2] - box[0])) / 2 - box[0]
        y = (size - (box[3] - box[1])) / 2 - box[1] - int(size * 0.04)
        draw.text((x, y), text, font=font, fill=_hex("#F5A524"))
        image.save(ICONS / f"icon-{size}.png", "PNG")


if __name__ == "__main__":
    make_icons()
    make_cover("sample.jpg", "Mzimu wa Bahari", "Neema Mushi", "#123B4A", "#F5A524")
    print("Wrote demo cover and PWA icons.")
