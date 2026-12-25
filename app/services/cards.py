"""Small in-memory JPEG panels, with a static fallback on legacy installations."""

import time
from io import BytesIO
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError:
    Image = None

FONT = Path(__file__).resolve().parents[1] / "assets/fonts/DejaVuSans-Bold.ttf"
LIME = "#c1fc51"
WHITE = "#f3f5ef"
MUTED = "#aab1ac"
INK = "#101315"


class Card(bytes):
    pass


def _base(title):
    im = Image.new("RGB", (960, 420), INK)
    d = ImageDraw.Draw(im)
    for x in range(0, 960, 24):
        for y in range(0, 420, 24):
            d.point((x, y), "#434843")
    for x in [43, 62]:
        d.polygon([(x, 65), (x + 13, 36), (x + 26, 36), (x + 13, 65)], fill=LIME)

    def text(x, y, value, size=26, color=WHITE, width=850):
        font = ImageFont.truetype(str(FONT), size)
        value = " ".join(str(value).split())[:100]
        if d.textlength(value, font=font) > width:
            while value and d.textlength(value + "…", font=font) > width:
                value = value[:-1]
            value += "…"
        d.text((x, y), value, font=font, fill=color, anchor="lt")

    text(101, 39, "PULSE", 30)
    text(246, 44, title, 21, MUTED)
    text(828, 40, time.strftime("%H:%M"), 27, LIME)
    return im, d, text


def _jpeg(im, name):
    output = BytesIO()
    im.save(output, "JPEG", quality=91)
    data = Card(output.getvalue())
    data.name = name + ".jpg"
    return data


def farm(total, online, farming, paused, cpu, ram):
    if Image is None:
        return None
    try:
        im, d, text = _base("МОЯ ФЕРМА")
        text(40, 117, f"{online} / {total}", 82, LIME, 510)
        text(44, 211, "АККАУНТОВ В СЕТИ", 23, MUTED)
        for j, (label, value) in enumerate([("CPU", cpu), ("RAM", ram)]):
            y = 121 + 72 * j
            text(580, y, label, 23)
            text(824, y, f"{value}%" if value is not None else "—", 23, LIME)
            d.rounded_rectangle((580, y + 34, 913, y + 46), 6, "#33383b")
            if value:
                d.rounded_rectangle((580, y + 34, 580 + round(333 * value / 100), y + 46), 6, LIME)
        for j, (label, value) in enumerate(
            [("Фармят", farming), ("Пауза", paused), ("Оффлайн", total - online)]
        ):
            x = 42 + j * 298
            d.rounded_rectangle((x, 277, x + 277, 374), 20, "#202527")
            text(x + 19, 315, label, 21, MUTED)
            text(x + 158, 310, value, 35, WHITE, 105)
        return _jpeg(im, "home")
    except (OSError, ValueError, RuntimeError):
        return None


def account(nick, level, avatar, status, game, online):
    if Image is None:
        return None
    try:
        im, d, text = _base("STEAM  /  ПРОФИЛЬ")
        accent = LIME if online else "#ff7762"
        d.rounded_rectangle((43, 114, 293, 364), 46, accent)
        d.rounded_rectangle((48, 119, 288, 359), 41, "#222929")
        initial = nick.strip()[:1].upper()
        if not initial or ord(initial[0]) > 1279:
            initial = "?"
        text(112, 188, initial, 124, accent, 130)
        if avatar:
            try:
                with Image.open(BytesIO(avatar), formats=["JPEG"]) as pic:
                    if max(pic.size) <= 512:
                        mask = Image.new("L", (238, 238))
                        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 237, 237), 38, 255)
                        im.paste(ImageOps.fit(pic.convert("RGB"), mask.size), (49, 120), mask)
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
        text(340, 126, nick, 48, WHITE, 565)
        text(341, 202, status, 26, accent)
        text(341, 257, game or "Нет активной игры", 30, WHITE, 565)
        text(341, 326, f"УРОВЕНЬ   {level}" if level is not None else "STEAM  /  ASF", 22, MUTED)
        return _jpeg(im, "account")
    except (OSError, ValueError, RuntimeError):
        return None
