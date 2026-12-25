"""Render PULSE Telegram panels in memory. All geometry is in 960 × 420 pixels."""

import math
import time
from functools import lru_cache
from io import BytesIO
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
except ImportError:
    Image = None

FONT = Path(__file__).resolve().parents[1] / "assets/fonts/DejaVuSans-Bold.ttf"
SIZE = (960, 420)
LIME = "#c0ff58"
WHITE = "#f8faf8"
MUTED = "#c5cecb"
INK = "#0b1014"
CORAL = "#ff8978"


class Card(bytes):
    """Preserve the filename expected by the Telegram media uploader."""


def _gradient(size, start, end, horizontal=False):
    strip = Image.new("RGB", (1, 2))
    strip.putdata([start, end])
    if horizontal:
        strip = strip.transpose(Image.Transpose.TRANSPOSE)
    return strip.resize(size, Image.Resampling.BILINEAR)


def _glow(im, center, radius, color, strength):
    # Draw a low-resolution light source, then interpolate its blurred falloff.
    x, y = center
    mask = Image.new("L", (im.width // 8, im.height // 8))
    ImageDraw.Draw(mask).ellipse(
        ((x - radius) // 8, (y - radius) // 8, (x + radius) // 8, (y + radius) // 8), strength
    )
    im.paste(
        color, (0, 0, *im.size), mask.filter(ImageFilter.GaussianBlur(radius / 10)).resize(im.size)
    )


@lru_cache(maxsize=1)
def _mesh():
    im = _gradient(SIZE, (12, 17, 21), (21, 30, 31), True)
    _glow(im, (740, 0), 166, "#82bd39", 205)
    _glow(im, (40, 398), 180, "#227364", 175)
    # A sweeping ribbon behind the frosted panels.
    lines = Image.new("RGBA", (1920, 840))
    pen = ImageDraw.Draw(lines)
    for k in range(38):
        path = []
        for x in range(-10, 971, 5):
            y = 415 - 0.22 * x + 85 * math.sin(x / 135 + k * 0.029) - k * 4.4
            path.append((x * 2, round(y * 2)))
        pen.line(path, (203, 255, 124, 30 + k * 2), width=2)
    lines = lines.resize(SIZE, Image.Resampling.LANCZOS)
    im.paste(lines, (0, 0), lines)
    return im


def _picture(data, limit):
    if not data:
        return None
    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as pic:
            if max(pic.size) <= limit:
                return pic.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        pass
    return None


def _background(art):
    if art is None:
        return _mesh().copy()
    im = ImageOps.fit(art, SIZE).filter(ImageFilter.GaussianBlur(5))
    # Keep bright key art legible on the right, darken behind the identity.
    shade = _gradient(SIZE, (185, 185, 185), (68, 68, 68), True).getchannel("R")
    im.paste(INK, (0, 0, *SIZE), shade)
    header = Image.linear_gradient("L").rotate(180).resize((960, 110))
    im.paste(INK, (0, 0, 960, 110), header.point(lambda i: round(i * 0.85)))
    return im


@lru_cache(maxsize=16)
def _mask(size, r):
    w, h = size
    mask = Image.new("L", (w * 2, h * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), r * 2, 255)
    return mask.resize(size, Image.Resampling.LANCZOS)


@lru_cache(maxsize=12)
def _reflection(size, radius):
    """Reusable parts of the glass, independent of the current artwork."""
    mask = _mask(size, radius)
    tint = _gradient(size, (45, 54, 57), (11, 15, 20))
    # Diagonal reflection with a fine, brighter rim at the top.
    light = _gradient((96, 48), (20, 20, 20), (0, 0, 0), True).getchannel("R")
    light = ImageChops.add(
        light, Image.linear_gradient("L").resize(light.size).point(lambda i: (255 - i) // 10)
    )
    inner = Image.new("L", size)
    inner.paste(_mask((size[0] - 4, size[1] - 4), radius - 2), (2, 2))
    rim = ImageChops.subtract(mask, inner)
    rim = ImageChops.multiply(
        rim, Image.linear_gradient("L").resize(size).point(lambda i: 126 - i // 3)
    )
    return mask, tint, light.resize(size), rim


def _glass(im, box, radius, opacity=0.56):
    """Frost the actual background behind this panel."""
    surface = im.crop(box).filter(ImageFilter.GaussianBlur(17))
    mask, tint, light, rim = _reflection(surface.size, radius)
    surface = Image.blend(surface, tint, opacity)
    surface.paste(WHITE, (0, 0, *surface.size), light)
    surface.paste(WHITE, (0, 0, *surface.size), rim)
    im.paste(surface, box[:2], mask)


@lru_cache(maxsize=40)
def _font(size):
    return ImageFont.truetype(str(FONT), size)


def _text(d, x, y, value, size, color=WHITE, width=850, anchor="lm"):
    value = " ".join(str(value).split())[:100]
    font = _font(size)
    if d.textlength(value, font=font) > width:
        lo, hi = 0, len(value)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if d.textlength(value[:mid] + "…", font=font) <= width:
                lo = mid
            else:
                hi = mid - 1
        value = value[:lo] + "…"
    d.text((x, y), value, font=font, fill=color, anchor=anchor)


def _header(im, title):
    d = ImageDraw.Draw(im)
    for x in (41, 61):
        d.polygon([(x, 60), (x + 14, 29), (x + 28, 29), (x + 14, 60)], fill=LIME)
    _text(d, 104, 44, "PULSE", 32)
    d.line((237, 31, 237, 58), "#83908c", 2)
    _text(d, 264, 45, title, 24, MUTED)
    d.ellipse((800, 32, 825, 57), outline=WHITE, width=2)
    d.line([(812, 37), (812, 45), (818, 48)], fill=WHITE, width=2)
    _text(d, 920, 44, time.strftime("%H:%M"), 27, anchor="rm")
    return d


def _jpeg(im, name):
    output = BytesIO()
    im.save(output, "JPEG", quality=92, subsampling=0)
    data = Card(output.getvalue())
    data.name = name + ".jpg"
    return data


def _gauge(im, x, label, value):
    disk = Image.new("RGBA", (324, 324))
    pen = ImageDraw.Draw(disk)
    bounds = (10, 10, 313, 313)
    pen.arc(bounds, 135, 405, fill="#ffffff38", width=19)
    if value:
        end = 135 + 270 * min(100, max(0, value)) / 100
        pen.arc(bounds, 135, end, fill=LIME, width=19)
        for degrees in (135, end):
            angle = math.radians(degrees)
            cx, cy = 162 + 142 * math.cos(angle), 162 + 142 * math.sin(angle)
            pen.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=LIME)
    disk = disk.resize((162, 162), Image.Resampling.LANCZOS)
    im.paste(disk, (x - 81, 111), disk)
    d = ImageDraw.Draw(im)
    _text(d, x, 185, f"{value}%" if value is not None else "—", 35, WHITE, 124, "mm")
    _text(d, x, 237, label, 23, MUTED, 100, "mm")


def farm(total, online, farming, paused, cpu, ram):
    if Image is None:
        return None
    try:
        im = _background(None)
        d = _header(im, "Моя ферма")
        _glass(im, (30, 86, 930, 281), 36)
        _text(d, 68, 132, "Аккаунты в сети", 27, MUTED)
        size = 75 if max(total, online) < 1000 else 58
        _text(d, 64, 200, online, size, LIME, 216)
        offset = round(d.textlength(str(online), font=_font(size)))
        _text(d, 82 + min(216, offset), 207, f"/ {total}", 44, WHITE, 205)
        d.rounded_rectangle((69, 249, 473, 255), 3, fill="#596260")
        if online and total:
            d.rounded_rectangle((69, 249, 69 + max(6, round(404 * online / total)), 255), 3, LIME)
        _gauge(im, 604, "CPU", cpu)
        _gauge(im, 811, "RAM", ram)
        for j, (label, value) in enumerate(
            [("Фармят", farming), ("Пауза", paused), ("Оффлайн", total - online)]
        ):
            x = 30 + j * 305
            _glass(im, (x, 298, x + 290, 390), 29, 0.68)
            if j == 0:
                for k, h in enumerate((13, 23, 32)):
                    d.rounded_rectangle((x + 25 + 10 * k, 359 - h, x + 31 + 10 * k, 359), 2, LIME)
            elif j == 1:
                for dx in (27, 42):
                    d.rounded_rectangle((x + dx, 330, x + dx + 8, 358), 3, "#ffcf74")
            else:
                d.ellipse((x + 23, 330, x + 50, 357), outline=CORAL, width=4)
                d.line((x + 27, 353, x + 46, 334), fill=CORAL, width=4)
            _text(d, x + 66, 344, label, 23)
            _text(d, x + 265, 343, value, 33 if value < 1000 else 25, WHITE, 83, "rm")
        return _jpeg(im, "home")
    except (OSError, ValueError, RuntimeError):
        return None


def account(nick, level, avatar, status, game, online, *, cover=None):
    if Image is None:
        return None
    try:
        art = _picture(cover, 2048) if game else None
        im = _background(art)
        accent = LIME if online else CORAL
        d = _header(im, "Профиль Steam")
        _glass(im, (30, 86, 930, 390), 38, 0.52 if art else 0.43)
        portrait = _picture(avatar, 1024)
        _glass(im, (60, 116, 206, 262), 44, 0.6)
        if portrait is None:
            initial = nick.strip()[:1].upper()
            if not initial or ord(initial[0]) > 1279:
                initial = "?"
            _text(d, 133, 187, initial, 76, accent, 112, "mm")
        else:
            im.paste(ImageOps.fit(portrait, (134, 134)), (66, 122), _mask((134, 134), 38))
        d.ellipse((174, 226, 210, 262), fill=INK)
        d.ellipse((180, 232, 204, 256), fill=accent)
        _text(d, 237, 158, nick, 48, WHITE, 448 if level is not None else 658)
        _text(d, 239, 222, status, 28, accent, 650)
        if level is not None:
            _glass(im, (714, 127, 897, 189), 30, 0.8)
            _text(d, 805, 158, f"Ур. {level}", 27, WHITE, 155, "mm")
        _glass(im, (60, 282, 900, 365), 26, 0.82)
        if art:
            im.paste(ImageOps.fit(art, (133, 63)), (70, 292), _mask((133, 63), 17))
        else:
            d.polygon([(92, 307), (92, 340), (120, 323)], fill=accent if game else MUTED)
        _text(
            d,
            228 if art else 145,
            323,
            game or "Нет активной игры",
            30,
            WHITE if game else MUTED,
            579 if art else 660,
        )
        if game:
            for j, h in enumerate((14, 28, 42, 23, 12)):
                x = 830 + j * 10
                d.rounded_rectangle((x, 323 - h // 2, x + 5, 323 + h // 2), 2, accent)
        return _jpeg(im, "account")
    except (OSError, ValueError, RuntimeError):
        return None
