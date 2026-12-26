"""Private, read-only overview of the public demo."""

import re

from app import config
from app.handlers.common import render
from app.keyboards.main_kb import keyboard
from app.services import audience


def show(bot, uid, days=7, section="overview"):
    if uid != config.OWNER_ID or not config.PUBLIC_DEMO:
        return
    totals, trend, ranked = audience.report(days)
    guests = totals["guests"]
    period = "Сегодня" if days == 1 else f"{days} дней"
    lines = [
        "📊 <b>Панель владельца · демо</b>",
        f"{period} · UTC · без администраторов",
        "",
    ]
    if not guests:
        lines.append("За этот период гостей пока нет.")
    elif section == "buttons":
        lines.append(f"<b>Нажатия · {totals['clicks']}</b>")
        lines.extend(f"{label} · {count}" for label, count in ranked)
        if not ranked:
            lines.append("Гости пока только открывали демо.")
    else:
        peak = max(trend)
        rate = round(100 * totals["engaged"] / guests)
        lines.extend(
            [
                f"<b>Гостей · {guests}</b>   Сеансов · {totals['sessions']}",
                f"Новых · {totals['newcomers']}   Вернулись · {totals['returning']}",
                f"Нажали кнопку · {totals['engaged']} из {guests} ({rate}%)",
                f"Всего нажатий · {totals['clicks']}",
            ]
        )
        if days > 1:
            chart = "".join("▁▂▃▄▅▆▇█"[round(7 * n / peak)] if n else "·" for n in trend)
            lines.extend(
                [
                    "",
                    f"<code>{chart}</code>",
                    f"Гости по дням · пик {peak} · сегодня {trend[-1]}",
                ]
            )
        if ranked:
            lines.extend(["", "Чаще всего нажимают"])
            lines.extend(f"{label} · {n}" for label, n in ranked[:3])
        lines.append(
            "\nВозврат — новый сеанс после 30 минут тишины. Новый гость может вернуться в тот же день."
        )
    if not config.DEMO_ANALYTICS:
        lines.append("\nСбор статистики выключен.")
    other = (
        ("📊 Все кнопки", f"owner:buttons:{days}")
        if section == "overview"
        else ("📈 Обзор", f"owner:overview:{days}")
    )
    return render(
        bot,
        uid,
        "\n".join(lines),
        keyboard(
            [
                (
                    ("✓ " if n == days else "") + ("Сегодня" if n == 1 else f"{n} дн."),
                    f"owner:{section}:{n}",
                )
                for n in audience.DAYS
            ],
            [other, ("🔄 Обновить", f"owner:{section}:{days}")],
            back="settings",
        ),
        banner="stats",
    )


def route(bot, call):
    match = re.fullmatch(r"owner:(overview|buttons):(1|7|30)", call.data)
    if not match or call.from_user.id != config.OWNER_ID or not config.PUBLIC_DEMO:
        return bot.answer_callback_query(call.id, "Недоступно")
    bot.answer_callback_query(call.id)
    return show(bot, call.from_user.id, int(match[2]), match[1])
