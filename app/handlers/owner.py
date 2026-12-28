"""Owner-only analytics and review of voluntary launch requests."""

import re

from app import config
from app.handlers.common import render
from app.keyboards.main_kb import keyboard
from app.services import audience, waitlist, support


def show(bot, uid, days=7, section="overview"):
    if uid != config.OWNER_ID or not config.PUBLIC_DEMO:
        return
    totals, trend, ranked = audience.report(days)
    guests = totals["guests"]
    pending = waitlist.pending()
    unanswered = support.pending()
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
            [
                ("📈 Источники", f"owner:traffic:{days}"),
                (
                    "👥 Заявки" + (f" · +{pending}" if pending else ""),
                    "owner:list:all:0",
                ),
            ],
            [("🎯 Путь гостя", f"owner:journey:{days}")],
            [("📬 Поддержка" + (f" · {unanswered}" if unanswered else ""), "owner:desk:open:0")],
            back="settings",
        ),
        banner="stats",
    )


def _traffic(bot, uid, days):
    data = audience.acquisition(days)
    guests = sum(n for _, n, _, _ in data)
    viewers = sum(n for _, _, n, _ in data)
    requests = sum(n for _, _, _, n in data)
    period = "Сегодня" if days == 1 else f"{days} дней"
    text = [
        f"📈 <b>Источники · {period} · UTC</b>",
        f"Гостей {guests}  ·  Смотрели тарифы {viewers}",
        f"Заявок {requests}  ·  Доля гостей {100 * requests / max(guests, 1):.1f}%",
        "",
        "Гости / тарифы / заявки",
    ]
    text.extend(
        f"{label}  ·  <b>{n}</b> / {seen} / {joined}  ·  {100 * joined / n:.1f}%"
        for label, n, seen, joined in data
    )
    if not data:
        text.append("Переходов пока нет.")
    text.extend(
        [
            "",
            "Процент — доля гостей с действующей заявкой за период. Учитываем первый источник гостя.",
        ]
    )
    if not config.DEMO_ANALYTICS:
        text.append("Сбор статистики выключен.")
    return render(
        bot,
        uid,
        "\n".join(text),
        keyboard(
            [
                (
                    ("✓ " if n == days else "") + ("Сегодня" if n == 1 else f"{n} дн."),
                    f"owner:traffic:{n}",
                )
                for n in audience.DAYS
            ],
            [("🌐 Ссылки для площадок", f"owner:links:{days}")],
            [("🔄 Обновить", f"owner:traffic:{days}")],
            back=f"owner:overview:{days}",
        ),
        banner="stats",
    )


def _links(bot, uid, days):
    username = bot.user.username
    if not isinstance(username, str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username):
        raise ValueError("Invalid bot username")
    text = [
        "🌐 <b>Ссылки для площадок</b>",
        "Скопируйте нужную ссылку. Визит засчитывается после нажатия «Старт» в Telegram.",
        "",
    ]
    text.extend(
        f"{label}\n<code>https://t.me/{username}?start=demo_{key}</code>"
        for key, label in audience.CAMPAIGNS.items()
    )
    return render(
        bot,
        uid,
        "\n".join(text),
        keyboard(back=f"owner:traffic:{days}"),
        banner="stats",
    )


def _requests(bot, uid, kind, index, notice=""):
    counts, records, index, pages = waitlist.page(kind, index)
    text = [
        "👥 <b>Лист ожидания</b> · за всё время",
        f"Активных {counts['all']}  ·  Новых {counts['new']}",
        "  ·  ".join(f"{info[0]} {counts[key]}" for key, info in waitlist.PLANS.items()),
        "",
        f"{waitlist.FILTERS[kind]} · стр. {index + 1}/{pages}",
    ]
    if notice:
        text.append(notice)
    if not records:
        text.append("Заявок в этом разделе нет.")
    filters = [
        (("✓ " if key == kind else "") + title, f"owner:list:{key}:0")
        for key, title in waitlist.FILTERS.items()
    ]
    rows = [filters[:2], filters[2:]]
    for entry in records:
        number = entry["id"]
        label = (
            f"#{number} · {waitlist.PLANS[entry['plan']][0]} · {waitlist.date(entry['created'])}"
        )
        rows.append(
            [
                (
                    ("✓ " if entry["reviewed"] else "🆕 ") + label,
                    f"owner:entry:{number}:{kind}:{index}",
                )
            ]
        )
    nav = []
    if index:
        nav.append(("←", f"owner:list:{kind}:{index - 1}"))
    nav.append(("🔄 Обновить", f"owner:list:{kind}:{index}"))
    if index + 1 < pages:
        nav.append(("→", f"owner:list:{kind}:{index + 1}"))
    enabled = waitlist.alerts_enabled()
    alerts = (
        "🔔 Новые заявки · вкл" if enabled else "🔕 Новые заявки · выкл",
        f"owner:alerts:{int(not enabled)}:{kind}:{index}",
    )
    return render(
        bot,
        uid,
        "\n".join(text),
        keyboard(*rows, nav, [alerts], back="owner:overview:7"),
        banner="stats",
    )


def _entry(bot, uid, number, kind, index):
    entry = waitlist.by_number(number)
    if not entry:
        return _requests(bot, uid, kind, index, "Заявка уже отозвана.")
    plan = entry["plan"]
    user = "@" + entry["username"] if entry["username"] else "Профиль"
    user = f'<a href="tg://user?id={entry["uid"]}">{user}</a>'
    status = "Просмотрена" if entry["reviewed"] else "Новая"
    text = [
        f"👤 <b>Заявка №{number} · {waitlist.PLANS[plan][0]}</b>",
        f"{status} · {waitlist.date(entry['created'])} UTC",
        f"{user} · ID <code>{entry['uid']}</code>",
        "Источник · " + audience.SOURCES.get(entry["source"], "Нет данных"),
        "",
        "Отметка видна только владельцу. Сообщение гостю не отправляется.",
    ]
    change = "Вернуть в новые" if entry["reviewed"] else "✅ Просмотрено"
    target = f"owner:mark:{number}:{plan}:{1 - entry['reviewed']}:{kind}:{index}"
    return render(
        bot,
        uid,
        "\n".join(text),
        keyboard([(change, target)], back=f"owner:list:{kind}:{index}"),
        banner="stats",
    )


def route(bot, call):
    uid = call.from_user.id
    if uid != config.OWNER_ID or not config.PUBLIC_DEMO:
        return bot.answer_callback_query(call.id, "Недоступно")
    data = call.data
    if data.startswith(("owner:ticket:", "owner:desk:")):
        from app.handlers import inbox

        return inbox.route(bot, call)
    opened = re.fullmatch(r"owner:open:([1-9][0-9]{0,17})", data)
    if opened:
        bot.answer_callback_query(call.id)
        return _entry(bot, uid, int(opened[1]), "all", 0)
    alerts = re.fullmatch(r"owner:alerts:([01]):(all|new|free|plus|pro):([0-9]{1,8})", data)
    if alerts:
        bot.answer_callback_query(call.id)
        waitlist.set_alerts(alerts[1] == "1")
        return _requests(bot, uid, alerts[2], int(alerts[3]))
    section = re.fullmatch(r"owner:(overview|buttons|traffic|links|journey):(1|7|30)", data)
    listing = re.fullmatch(r"owner:list:(all|new|free|plus|pro):([0-9]{1,8})", data)
    entry = re.fullmatch(
        r"owner:entry:([1-9][0-9]{0,17}):(all|new|free|plus|pro):([0-9]{1,8})", data
    )
    mark = re.fullmatch(
        r"owner:mark:([1-9][0-9]{0,17}):(free|plus|pro):([01]):(all|new|free|plus|pro):([0-9]{1,8})",
        data,
    )
    if not any((section, listing, entry, mark)):
        return bot.answer_callback_query(call.id, "Недоступно")
    bot.answer_callback_query(call.id)
    if section:
        days = int(section[2])
        if section[1] == "journey":
            return _journey(bot, uid, days)
        if section[1] == "traffic":
            return _traffic(bot, uid, days)
        if section[1] == "links":
            return _links(bot, uid, days)
        return show(bot, uid, days, section[1])
    if listing:
        return _requests(bot, uid, listing[1], int(listing[2]))
    if entry:
        return _entry(bot, uid, int(entry[1]), entry[2], int(entry[3]))
    updated = waitlist.review(int(mark[1]), mark[2], int(mark[3]))
    return _requests(
        bot,
        uid,
        mark[4],
        int(mark[5]),
        "" if updated else "Заявка изменилась или отозвана.",
    )


def _journey(bot, uid, days):
    data = audience.journey(days)
    guests = data["guests"]
    period = "Сегодня" if days == 1 else f"{days} дней"
    lines = [
        f"🎯 <b>Путь гостя · {period}</b>",
        f"Гостей {guests}  ·  RU {guests - data['english']}  ·  EN {data['english']}",
        "",
    ]
    for key, label in (
        ("started", "Открыли демо за минуту"),
        ("played", "Запустили таймер в демо"),
        ("opened", "Открыли планировщик"),
        ("planned", "Собрали или открыли план"),
        ("saved", "Сохранили план"),
        ("pricing", "Посмотрели тарифы"),
        ("joined", "Оставили заявку"),
    ):
        count = data[key]
        percent = round(100 * count / max(guests, 1))
        lines.append(f"{label} · <b>{count}</b> ({percent}%)")
    lines.extend(
        [
            "",
            "Считаем уникальных гостей за период по UTC. Шаги могут идти в разном порядке. Заявки учитываются до отзыва. Язык берём по последнему визиту.",
        ]
    )
    if not config.DEMO_ANALYTICS:
        lines.append("\nСбор статистики выключен.")
    return render(
        bot,
        uid,
        "\n".join(lines),
        keyboard(
            [
                (
                    ("✓ " if n == days else "") + ("Сегодня" if n == 1 else f"{n} дн."),
                    f"owner:journey:{n}",
                )
                for n in audience.DAYS
            ],
            [("🔄 Обновить", f"owner:journey:{days}")],
            back=f"owner:overview:{days}",
        ),
        banner="stats",
    )
