"""Render PULSE Telegram panels in memory. All geometry is in 960 × 420 pixels."""

import math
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


def _header(im, title, clock=None):
    d = ImageDraw.Draw(im)
    for x in (38, 58):
        d.polygon([(x, 60), (x + 15, 28), (x + 29, 28), (x + 14, 60)], fill=LIME)
    _text(d, 98, 44, "PULSE", 34)
    _text(d, 245, 44, "/   " + title, 22, MUTED)
    _text(d, 920, 44, clock or time.strftime("%H:%M"), 26, WHITE, 120, "rm")
    d.line((40, 85, 920, 85), RULE, 2)
    return d


def farm(total, online, farming, paused, cpu, ram, *, clock=None, english=False, accent=LIME):
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "MY FARM" if english else "МОЯ ФЕРМА", clock)
        _text(d, 41, 134, "Accounts online" if english else "Аккаунты в сети", 27, MUTED)
        size = 110 if total < 1000 else 76
        _text(d, 34, 216, online, size, accent, 252)
        offset = min(252, round(d.textlength(str(online), font=_font(size))))
        _text(d, 54 + offset, 235, f"/ {total}", 44, WHITE, 182)
        for y, label, val in [(133, "CPU", cpu), (217, "RAM", ram)]:
            _text(d, 529, y, label, 25)
            _text(d, 920, y, "—" if val is None else f"{val}%", 28, accent, 130, "rm")
            for j in range(28):
                x = 530 + j * 14
                d.rectangle(
                    (x, y + 24, x + 9, y + 44),
                    fill=accent if j < round((val or 0) * 0.28) else RULE,
                )
        d.line((40, 301, 920, 301), RULE, 2)
        for j, (label, value) in enumerate(
            [
                ("Farming" if english else "Фармят", farming),
                ("Paused" if english else "Пауза", paused),
                ("Offline" if english else "Оффлайн", total - online),
            ]
        ):
            x = 40 + j * 301
            if j:
                d.line((x - 20, 330, x - 20, 380), RULE, 2)
            d.rectangle((x, 348, x + 11, 359), [accent, "#ffc652", CORAL][j])
            _text(d, x + 26, 354, label, 24, MUTED)
            _text(d, x + 253, 353, value, 37 if value < 1000 else 29, WHITE, 85, "rm")
        return _jpeg(im, "home")
    except (OSError, ValueError, RuntimeError):
        return None


def account(
    nick, level, avatar, status, game, online, *, cover=None, clock=None, accent=LIME, english=False
):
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
        d = _header(im, "STEAM PROFILE" if english else "ПРОФИЛЬ STEAM", clock)
        accent = accent if online else CORAL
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
            _text(d, 859, 158, ("Lv. " if english else "Ур. ") + str(level), 22, WHITE, 115, "mm")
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
            game or ("No active game" if english else "Нет активной игры"),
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


def profile(name, role, counts, prefs, clock, *, level=1, xp=0, accent=LIME, avatar=None):
    if Image is None:
        return None
    try:
        tr = prefs.tr
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, tr("МОЙ ПРОФИЛЬ", "MY PROFILE"), clock)
        portrait = _picture(avatar, 640)
        if portrait:
            im.paste(ImageOps.fit(portrait, (146, 146)), (41, 112))
            d.rectangle((40, 111, 188, 259), outline=accent, width=3)
        else:
            d.polygon([(40, 260), (96, 123), (226, 123), (170, 260)], accent)
            d.ellipse((118, 148, 157, 187), INK)
            d.pieslice((88, 194, 164, 265), 180, 360, INK)
        _text(d, 246, 145, name, 45, WHITE, 489)
        _text(d, 920, 145, tr("УР. ", "LV. ") + str(level), 34, accent, 174, "rm")
        _text(d, 248, 208, role + "   /   " + prefs.zone, 22, MUTED, 499)
        _text(d, 920, 208, f"{xp % 100}/100 XP", 22, WHITE, 170, "rm")
        _xp_bar(d, 248, 249, 672, xp, accent)
        d.line((40, 297, 920, 297), RULE, 2)
        labels = tr(("Избранное", "Группы", "Планы"), ("Favorites", "Groups", "Plans"))
        for index, (label, count) in enumerate(zip(labels, counts)):
            x = 40 + index * 302
            if index:
                d.line((x - 20, 325, x - 20, 382), RULE, 2)
            _text(d, x, 353, label, 25, MUTED, 172)
            _text(d, x + 267, 352, count, 35 if count < 1000 else 26, WHITE, 95, "rm")
        return _jpeg(im, "profile")
    except (OSError, ValueError, RuntimeError):
        return None


def month(data, prefs):
    if Image is None:
        return None
    try:
        tr = prefs.tr
        im = Image.new("RGB", SIZE, INK)
        d = _header(
            im,
            tr("ИТОГИ ФЕРМЫ", "FARM RECAP") + "   /   " + data.month,
            prefs.local().strftime("%H:%M"),
        )
        _text(d, 40, 143, tr("По всем аккаунтам", "Across all accounts"), 25, MUTED)
        value = f"{data.total / 3600:,.1f}".replace(",", " ") if data.total else "—"
        total = value + tr(" ч", " h")
        if 0 < data.total < 3600:
            total = str(max(1, round(data.total / 60))) + tr(" мин", " min")
        _text(d, 35, 217, total, 65 if len(value) < 8 else 48, LIME, 398)
        _text(d, 40, 345, tr("Активных дней", "Active days"), 25, MUTED)
        _text(d, 396, 344, f"{data.days}/{len(data.daily)}", 32, WHITE, 127, "rm")
        peak = max(data.daily)
        for y in (134, 196, 258, 320):
            d.line((446, y, 920, y), RULE, 2)
        step = 474 / len(data.daily)
        for index, seconds in enumerate(data.daily):
            x = round(446 + index * step)
            height = max(4, round(seconds / peak * 184)) if seconds else 3
            color = LIME if seconds == peak and peak else "#82a94e" if seconds else MUTED
            d.rectangle((x, 321 - height, x + int(step) - 5, 321), color)
        for day in (1, 8, 15, 22, len(data.daily)):
            x = min(908, max(459, 446 + (day - 0.5) * step))
            _text(d, x, 360, f"{day:02}", 20, MUTED, 36, "mm")
        return _jpeg(im, "month")
    except (OSError, ValueError, RuntimeError):
        return None


def preferences(prefs, *, setup=False):
    """Show the current values even while choosing a replacement."""
    if Image is None:
        return None
    try:
        tr = prefs.tr
        im = Image.new("RGB", SIZE, INK)
        heading = (
            tr("БЫСТРЫЙ СТАРТ", "QUICK SETUP") if setup else tr("МОИ НАСТРОЙКИ", "PREFERENCES")
        )
        d = _header(im, heading, prefs.local().strftime("%H:%M"))
        for y, stop in ((154, 183), (232, 95), (310, 226)):
            d.rectangle((43, y - 6, 278, y + 6), RULE)
            d.rectangle((43, y - 6, stop, y + 6), LIME)
            d.rectangle((stop - 11, y - 23, stop + 11, y + 23), LIME)
        for y, label, value in (
            (154, tr("Язык", "Language"), tr("Русский", "English")),
            (232, tr("Часовой пояс", "Time zone"), prefs.zone),
            (
                310,
                tr("На главной", "Home shortcut"),
                prefs.button(prefs.shortcut)[0].split(" ", 1)[1],
            ),
        ):
            _text(d, 353, y, label, 25, MUTED, 237)
            _text(d, 920, y, value, 30, WHITE, 318, "rm")
        return _jpeg(im, "home" if setup else "settings")
    except (OSError, ValueError, RuntimeError):
        return None


def _xp_bar(d, x, y, width, xp, accent):
    d.rectangle((x, y, x + width, y + 9), RULE)
    if xp % 100:
        d.rectangle((x, y, x + round(width * (xp % 100) / 100), y + 9), accent)


def public_rank(level, xp, badges, accent, english, *, sample=False):
    """Dedicated public template. Never pass a private card, name, ID, or avatar."""
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = ImageDraw.Draw(im)
        for x in range(510, 990, 78):
            d.polygon([(x, 420), (x + 206, 0), (x + 260, 0), (x + 54, 420)], "#171f23")
        for x in (630, 720):
            d.polygon([(x, 300), (x + 90, 110), (x + 155, 110), (x + 65, 300)], accent)
        _text(
            d,
            42,
            52,
            ("PULSE    /    DEMO    /    " if sample else "PULSE    /    ")
            + ("PLAYER CARD" if english else "КАРТОЧКА ИГРОКА"),
            24,
            MUTED,
        )
        _text(d, 38, 172, ("LV. " if english else "УР. ") + str(level), 96, accent, 510)
        _xp_bar(d, 44, 266, 440, xp, accent)
        _text(d, 44, 341, f"{xp} XP", 33, WHITE, 210)
        _text(
            d, 486, 341, ("Badges" if english else "Значки") + f"  {badges}", 30, WHITE, 220, "rm"
        )
        return _jpeg(im, "pulse-rank")
    except (OSError, ValueError, RuntimeError):
        return None


def demo(title, accent, *, english=False):
    """Fixed public artwork. No private cover, avatar or system readings."""
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "PRACTICE FARM" if english else "УЧЕБНАЯ ФЕРМА", "DEMO")
        for idx, height in enumerate((62, 102, 171, 89, 145, 216, 134, 178)):
            x = 628 + idx * 38
            d.rectangle((x, 342 - height, x + 23, 342), accent if idx in (2, 5, 7) else RULE)
        _text(d, 39, 204, title, 55, WHITE, 550)
        _text(d, 42, 294, "Practice mode" if english else "Пробный режим", 30, accent, 520)
        return _jpeg(im, "demo")
    except (OSError, ValueError, RuntimeError):
        return None


def launch(title, accent, *, english=False):
    """Reusable launch cards; never put guest identifiers in the Telegram media cache."""
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "EARLY ACCESS" if english else "РАННИЙ ДОСТУП", "PULSE")
        levels = {"PULSE Free": 1, "PULSE Plus": 2, "PULSE Pro": 3}
        count = levels.get(title, 3)
        _text(d, 40, 205, title, 53, WHITE, 550)
        subtitle = "Без оплаты" if title in ("Личный кабинет", "Лист ожидания") else "До запуска"
        if english:
            subtitle = "Free to join" if title in ("My account", "Waitlist") else "Before launch"
        _text(d, 42, 293, subtitle, 30, accent, 535)
        for i in range(3):
            x = 611 + i * 73
            d.polygon(
                [(x, 337), (x + 101, 138), (x + 157, 138), (x + 56, 337)],
                fill=accent if i < count else RULE,
            )
        return _jpeg(im, "launch")
    except (OSError, ValueError, RuntimeError):
        return None


def support(accent, *, english=False):
    """Two overlapping dialogue bubbles in the guest's colour theme."""
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "HELP" if english else "ПОМОЩЬ", "FAQ")
        _text(d, 40, 196, "Support" if english else "Поддержка", 66, WHITE, 521)
        _text(d, 43, 278, "Questions & answers" if english else "Вопросы и ответы", 33, accent, 525)
        d.rounded_rectangle((591, 138, 821, 274), 34, fill=RULE)
        d.polygon([(627, 268), (627, 309), (682, 268)], fill=RULE)
        for y, end in [(178, 774), (209, 674)]:
            d.rounded_rectangle((627, y, end, y + 9), 4, fill=MUTED)
        d.rounded_rectangle((686, 209, 910, 337), 34, fill=accent)
        d.polygon([(819, 331), (874, 372), (874, 331)], fill=accent)
        for x in (751, 798, 845):
            d.ellipse((x - 11, 262, x + 11, 284), fill=INK)
        return _jpeg(im, "support")
    except (OSError, ValueError, RuntimeError):
        return None


def studio(accent, english):
    """Reusable studio cover. Never draw private game or schedule data here."""
    if Image is None:
        return None
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "STUDIO", "7 DAYS" if english else "7 ДНЕЙ")
        _text(d, 38, 182, "My plan" if english else "Мой план", 66, WHITE, 450)
        _text(d, 42, 261, "Weekly planner" if english else "План на неделю", 32, accent, 450)
        for i in range(8):
            x = 515 + i * 57
            d.line((x, 135, x, 345), RULE, 2)
            d.line((x, 130, x, 143), MUTED, 2)
        for i, (start, width) in enumerate(((0, 3), (2, 4), (4, 3))):
            x, y = 520 + start * 57, 162 + i * 62
            d.rectangle((x, y, x + width * 57 - 10, y + 38), accent if i == 1 else "#354148")
            for j in range(1, width):
                d.line((x + j * 57 - 5, y + 5, x + j * 57 - 5, y + 33), INK, 2)
        x = 758
        d.polygon(((x - 10, 116), (x + 10, 116), (x, 130)), WHITE)
        d.line((x, 124, x, 351), WHITE, 2)
        for i in range(5):
            d.rectangle((44 + i * 40, 331, 74 + i * 40, 339), accent if i < 3 else RULE)
        return _jpeg(im, "studio")
    except (OSError, ValueError, RuntimeError):
        return None


def tour(step, accent, english):
    """Finite set of tutorial frames. The countdown lives only in the caption."""
    if Image is None or step not in range(1, 6):
        return None
    primary = (
        ("Аккаунт", "Игра", "Таймер", "В игре", "Готово"),
        ("Account", "Game", "Timer", "Playing", "Done"),
    )
    secondary = (
        (
            "Выберите профиль",
            "Выберите игру",
            "Подтвердите запуск",
            "Игра запущена",
            "Тренировка пройдена",
        ),
        ("Pick a profile", "Choose a game", "Confirm the start", "Timer started", "Tour complete"),
    )
    try:
        im = Image.new("RGB", SIZE, INK)
        d = _header(im, "QUICK TOUR" if english else "ДЕМО ЗА МИНУТУ", "DEMO")
        _text(d, 39, 177, primary[english][step - 1], 68, WHITE, 482)
        _text(d, 43, 261, secondary[english][step - 1], 31, accent, 500)
        for i in range(3):
            x = 43 + i * 134
            d.rectangle((x, 327, x + 120, 335), accent if i < step else RULE)
        cx, cy = 754, 248
        for i in range(60):
            a = i * math.tau / 60
            inner = 113 if i % 5 else 104
            d.line(
                [(cx + math.sin(a) * r, cy - math.cos(a) * r) for r in (inner, 133)],
                accent if i < min(step, 3) * 20 else RULE,
                5 if i % 5 == 0 else 3,
            )
        if step == 5:
            d.line([(697, 250), (736, 286), (811, 212)], accent, 18, joint="curve")
        elif step == 4:
            d.polygon(((720, 193), (811, 248), (720, 303)), accent)
        else:
            _text(d, cx, cy, f"0{step}", 84, WHITE, 183, "mm")
        return _jpeg(im, "tour")
    except (OSError, ValueError, RuntimeError):
        return None
