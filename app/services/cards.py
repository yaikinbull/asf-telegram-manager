"""Render PULSE Telegram panels in memory. All geometry is in 960 × 420 pixels."""

import time
from functools import lru_cache
from io import BytesIO
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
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


def _jpeg(im, name):
    output = BytesIO()
    im.save(output, "JPEG", quality=92, subsampling=0)
    data = Card(output.getvalue())
    data.name = name + ".jpg"
    return data


RULE = "#353c3d"


def _header(im, title):
    d = ImageDraw.Draw(im)
    for x in (38, 58):
        d.polygon([(x, 60), (x + 15, 28), (x + 29, 28), (x + 14, 60)], fill=LIME)
    _text(d, 98, 44, "PULSE", 34)
    _text(d, 245, 44, "/   " + title, 22, MUTED)
    _text(d, 920, 44, time.strftime("%H:%M"), 26, WHITE, 120, "rm")
    d.line((40, 85, 920, 85), RULE, 2)
    return d


def farm(total, online, farming, paused, cpu, ram):
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "МОЯ ФЕРМА")
        _text(d, 41, 134, "Аккаунты в сети", 27, MUTED)
        size = 110 if total < 1000 else 76
        _text(d, 34, 216, online, size, LIME, 252)
        offset = min(252, round(d.textlength(str(online), font=_font(size))))
        _text(d, 54 + offset, 235, f"/ {total}", 44, WHITE, 182)
        for y, label, val in [(133, "CPU", cpu), (217, "RAM", ram)]:
            _text(d, 529, y, label, 25)
            _text(d, 920, y, "—" if val is None else f"{val}%", 28, LIME, 130, "rm")
            for j in range(28):
                x = 530 + j * 14
                d.rectangle(
                    (x, y + 24, x + 9, y + 44), fill=LIME if j < round((val or 0) * 0.28) else RULE
                )
        d.line((40, 301, 920, 301), RULE, 2)
        for j, (label, value) in enumerate(
            [("Фармят", farming), ("Пауза", paused), ("Оффлайн", total - online)]
        ):
            x = 40 + j * 301
            if j:
                d.line((x - 20, 330, x - 20, 380), RULE, 2)
            d.rectangle((x, 348, x + 11, 359), [LIME, "#ffc652", CORAL][j])
            _text(d, x + 26, 354, label, 24, MUTED)
            _text(d, x + 253, 353, value, 37 if value < 1000 else 29, WHITE, 85, "rm")
        return _jpeg(im, "home")
    except (OSError, ValueError, RuntimeError):
        return None


def account(nick, level, avatar, status, game, online, *, cover=None):
    if Image is None:
        return None
    try:
        art = _picture(cover, 2048) if game else None
        im = Image.new("RGB", SIZE, INK)
        if art:
            scene = ImageOps.fit(art, SIZE).filter(ImageFilter.GaussianBlur(2))
            fade = _gradient(SIZE, (0, 0, 0), (255, 255, 255), True).getchannel("R")
            im.paste(scene, (0, 0), fade.point(lambda i: min(222, max(0, (i - 60) * 1.25))))
            im.paste(INK, (0, 0, 960, 85), Image.new("L", (960, 85), 155))
        d = _header(im, "ПРОФИЛЬ STEAM")
        accent = LIME if online else CORAL
        portrait = _picture(avatar, 1024)
        if portrait:
            im.paste(ImageOps.fit(portrait, (134, 134)), (41, 119))
        else:
            d.rectangle((41, 119, 175, 253), "#20262a")
            _text(d, 108, 184, nick.strip()[:1].upper() or "?", 72, accent, 122, "mm")
        for x, y, k in [(36, 114, 1), (180, 258, -1)]:
            d.line([(x + 20 * k, y), (x, y), (x, y + 20 * k)], accent, 3)
        _text(d, 210, 157, nick, 48, WHITE, 568 if level is not None else 704)
        d.rectangle((213, 216, 225, 228), accent)
        _text(d, 240, 222, status, 27, accent, 660)
        if level is not None:
            d.rectangle((797, 132, 920, 184), INK)
            _text(d, 859, 158, f"Ур. {level}", 22, WHITE, 115, "mm")
        strip = im.crop((40, 290, 920, 384)).filter(ImageFilter.GaussianBlur(12))
        im.paste(Image.blend(strip, Image.new("RGB", strip.size, "#191f22"), 0.8), (40, 290))
        d.line((40, 290, 920, 290), "#606769")
        if art:
            im.paste(ImageOps.fit(art, (148, 70)), (53, 302))
        else:
            d.rectangle((40, 290, 45, 384), accent if game else RULE)
        _text(
            d,
            228 if art else 70,
            337,
            game or "Нет активной игры",
            31,
            WHITE if game else MUTED,
            659 if art else 815,
        )
        return _jpeg(im, "account")
    except (OSError, ValueError, RuntimeError):
        return None


def valuation(rows, game, money):
    """Plot only comparable snapshots, with timestamps on a linear scale."""
    if Image is None or len(rows) < 2 or not rows[0]["coverage"]:
        return None
    samples = [
        r for r in reversed(rows) if r["coverage"] == rows[0]["coverage"] and not r["missing"]
    ]
    if len(samples) < 2 or samples[0]["created"] == samples[-1]["created"] or rows[0]["missing"]:
        return None
    try:
        canvas = Image.new("RGB", SIZE, INK)
        d = _header(canvas, "СТОИМОСТЬ  /  " + game)
        first, last = samples[0], samples[-1]
        low = min(r["cents"] for r in samples)
        high = max(r["cents"] for r in samples)
        _text(d, 40, 135, money(last["cents"]), 46, LIME, 510)
        _text(d, 920, 135, str(len(samples)) + " замеров", 24, MUTED, 300, "rm")
        for y in (190, 260, 330):
            d.line((40, y, 730, y), RULE, 2)
        for y, v in ((190, high), (330, low)):
            _text(d, 920, y, money(v), 21, MUTED, 180, "rm")
        points = [
            (
                40 + 690 * (r["created"] - first["created"]) / (last["created"] - first["created"]),
                330 - 140 * (r["cents"] - low) / (high - low) if high > low else 260,
            )
            for r in samples
        ]
        d.line(points, LIME, 5, joint="curve")
        for x, y in points if len(points) < 25 else points[-1:]:
            d.ellipse((x - 6, y - 6, x + 6, y + 6), fill=WHITE)
        for x, row, anchor in ((40, first, "lm"), (730, last, "rm")):
            _text(
                d,
                x,
                380,
                time.strftime("%d.%m %H:%M", time.localtime(row["created"])),
                21,
                MUTED,
                220,
                anchor,
            )
        return _jpeg(canvas, "economy")
    except (OSError, ValueError):
        return None
