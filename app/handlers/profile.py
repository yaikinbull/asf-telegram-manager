"""One private Telegram panel for the user's preferences and farm highlights."""

from app import config, emoji
from app.formatting import escaped
from app.handlers import dashboard
from app.handlers.common import render
from app.handlers.confirmation import STALE
from app.keyboards.main_kb import keyboard
from app.services import cards, profiles, recap, progress
from app.database import db

PAGE = 10
VIEWS = ("month", "last", "records", "previous_records")


def show(bot, user, styling=False):
    uid = user.id
    prefs = profiles.get(uid)
    tr = prefs.tr
    role = tr("Администратор", "Administrator")
    if uid == config.OWNER_ID:
        role = tr("Владелец", "Owner")
    elif uid in config.VIEWER_IDS:
        role = tr("Наблюдатель", "Viewer")
    name = " ".join((getattr(user, "first_name", None) or "").split())[:64] or role
    counts = profiles.counts(uid)
    rank = progress.read(uid, counts)
    accent = progress.THEMES[rank.theme][0]
    photo = progress.avatar(bot, uid) if rank.avatar else None
    clock = prefs.local().strftime("%H:%M")
    lines = [
        f"👤 <b>{escaped(name, 80)}</b> · {role}",
        f"⏱ {clock} · {prefs.zone}",
        tr("⭐ Избранное", "⭐ Favorites")
        + f" {counts[0]}  ·  "
        + tr("Группы", "Groups")
        + f" {counts[1]}  ·  "
        + tr("Планы", "Plans")
        + f" {counts[2]}",
    ]
    lines.append(
        tr("Уровень ", "Level ")
        + str(rank.level)
        + f" · {rank.xp} XP · "
        + tr("Значки ", "Badges ")
        + f"{len(rank.earned)}/{len(progress.BADGES)}"
    )
    rows = [
        [prefs.button("month"), prefs.button("records")],
        [(tr("⭐ Мои значки", "⭐ My badges"), "profile:badges")],
    ]
    if uid not in config.VIEWER_IDS:
        rows[-1].append((tr("🎨 Стиль", "🎨 Style"), "profile:style"))
        lines.extend(
            ["", tr("На главной", "Home shortcut") + " · " + prefs.button(prefs.shortcut)[0]]
        )
        if prefs.monthly_since:
            lines.append(
                tr("Итоги приходят 1-го числа в 09:00.", "Recap arrives on the 1st at 09:00.")
            )
        rows.extend(
            [
                [
                    (tr("🌐 Русский", "🌐 English"), "profile:language"),
                    (tr("⏱ Часовой пояс", "⏱ Time zone"), "profile:zones"),
                ],
                [(tr("🎛 Кнопка на главной", "🎛 Home shortcut"), "profile:shortcut")],
                [
                    (tr("🔔 Итоги раз в месяц · вкл", "🔔 Monthly recap · on"), "profile:off")
                    if prefs.monthly_since
                    else (tr("🔔 Итоги раз в месяц · выкл", "🔔 Monthly recap · off"), "profile:on")
                ],
            ]
        )
    rows.append(
        [(tr("⚙️ Настройки", "⚙️ Settings"), "settings"), (tr("🏠 Главная", "🏠 Home"), "home")]
    )
    if styling:
        lines = [
            tr("🎨 <b>Стиль профиля</b>", "🎨 <b>Profile style</b>"),
            tr("Цвет меняется на личной и публичной карточках.", "Accent applies to both cards."),
        ]
        if config.PULSE_EMOJI:
            if db.appearance(uid)[1] in ("standard", "lime"):
                lines.append(
                    tr(
                        "Чтобы эмодзи меняли цвет, включите Motion в настройках отображения.",
                        "Enable Motion in display settings to match emoji colors.",
                    )
                )
            else:
                lines.append(
                    tr(
                        "Анимированные эмодзи следуют за стилем.",
                        "Animated emoji follow this theme.",
                    )
                )
            lines.append(emoji.pack_link(rank.theme, prefs.language == "en").strip())
        if rank.avatar and not photo:
            lines.append(
                tr(
                    "Фото Telegram недоступно. Пока показываем значок.",
                    "Telegram photo unavailable. Showing an icon.",
                )
            )
        options = [
            (("✓ " if key == rank.theme else "") + tr(ru, en), "profile:style:" + key)
            for key, (_, ru, en) in progress.THEMES.items()
        ]
        rows = [
            options[:2],
            options[2:],
            [
                (tr("Скрыть фото", "Hide photo"), "profile:style:icon")
                if rank.avatar
                else (
                    tr("👤 Показать фото Telegram", "👤 Show Telegram photo"),
                    "profile:style:photo",
                )
            ],
            footer(prefs),
        ]
    return render(
        bot,
        uid,
        "\n".join(lines),
        keyboard(*rows, back=None),
        banner="settings",
        cover=cards.profile(
            name,
            role,
            counts,
            prefs,
            clock,
            level=rank.level,
            xp=rank.xp,
            accent=accent,
            avatar=photo,
        ),
    )


def footer(prefs):
    return [
        (prefs.tr("⬅️ Профиль", "⬅️ Profile"), "profile"),
        (prefs.tr("🏠 Главная", "🏠 Home"), "home"),
    ]


def zones(bot, uid, prefs, page, setup):
    tr = prefs.tr
    offsets = profiles.OFFSETS
    if page is None:
        page = offsets.index(prefs.utc_minutes if prefs.utc_minutes is not None else 180) // PAGE
    pages = (len(offsets) + PAGE - 1) // PAGE
    page = min(page, pages - 1)
    prefix = "profile:setup:" if setup else "profile:"

    def option(value):
        title = (
            tr("Время сервера", "Server time") if value is None else profiles.offset_label(value)
        )
        return ("✓ " if prefs.utc_minutes == value else "") + title, prefix + "tz:" + (
            "server" if value is None else str(value)
        )

    buttons = [option(v) for v in offsets[page * PAGE : (page + 1) * PAGE]]
    rows = [[option(None)]] + [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append(
        [
            ("←", prefix + "zones:" + str((page - 1) % pages)),
            (f"{page + 1}/{pages}", "noop"),
            ("→", prefix + "zones:" + str((page + 1) % pages)),
        ]
    )
    rows.append([(tr("⬅️ К настройке", "⬅️ Setup"), "setup:open")] if setup else footer(prefs))
    text = (
        tr("⏱ <b>Часовой пояс</b>", "⏱ <b>Time zone</b>")
        + f" · {prefs.zone} · {prefs.local():%H:%M}\n\n"
        + tr(
            "Выберите фиксированное смещение UTC для панели, истории, архива и итогов. Для Москвы выберите UTC+03:00. Игровые расписания остаются по времени сервера.",
            "Choose a fixed UTC offset for the dashboard, history, archive and recaps. Game schedules still follow server time.",
        )
    )
    return render(
        bot,
        uid,
        text,
        keyboard(*rows, back=None),
        banner="settings",
        cover=cards.preferences(prefs, setup=setup),
    )


def report(bot, uid, prefs, action):
    tr = prefs.tr
    previous = action in ("last", "previous_records")
    records = action in ("records", "previous_records")
    data = recap.build(prefs, previous)
    current, last = ("records", "previous_records") if records else ("month", "last")
    switch = prefs.button("month" if records else "records")
    if previous:
        switch = (switch[0], "profile:last" if records else "profile:previous_records")
    kb = keyboard(
        [
            (("" if previous else "✓ ") + tr("Этот месяц", "This month"), "profile:" + current),
            (("✓ " if previous else "") + tr("Прошлый", "Last month"), "profile:" + last),
        ],
        [switch],
        footer(prefs),
        back=None,
    )
    return render(
        bot,
        uid,
        recap.describe(prefs, data, records),
        kb,
        banner="stats",
        cover=cards.month(data, prefs),
    )


def route(bot, call):
    uid = call.from_user.id
    prefs = profiles.get(uid)
    tr = prefs.tr
    action = call.data.partition(":")[2]
    setup = action.startswith("setup:")
    if setup:
        action = action[6:]
    key, _, arg = action.partition(":")
    if not action and not setup:
        bot.answer_callback_query(call.id)
        return show(bot, call.from_user)
    if action in VIEWS and not setup:
        bot.answer_callback_query(call.id)
        return report(bot, uid, prefs, action)
    if action == "badges" and not setup:
        bot.answer_callback_query(call.id)
        return badges(bot, uid, prefs)
    if uid in config.VIEWER_IDS:
        return bot.answer_callback_query(call.id, tr("Только просмотр", "View only"))
    if not setup and (
        action == "style" or (key == "style" and arg in (*progress.THEMES, "icon", "photo"))
    ):
        bot.answer_callback_query(call.id)
        if arg:
            progress.style(uid, arg)
        return show(bot, call.from_user, styling=True)
    if not setup and action == "share":
        rank = progress.read(uid, profiles.counts(uid))
        image = cards.public_rank(
            rank.level,
            rank.xp,
            len(rank.earned),
            progress.THEMES[rank.theme][0],
            prefs.language == "en",
        )
        if not image:
            return bot.answer_callback_query(call.id, tr("Карточка недоступна", "Card unavailable"))
        bot.answer_callback_query(call.id)
        return bot.send_photo(uid, image)
    if action == "language" and not setup:
        bot.answer_callback_query(call.id)
        return render(
            bot,
            uid,
            tr(
                "🌐 <b>Язык профиля, итогов и главной</b>\nОстальные разделы пока на русском.",
                "🌐 <b>Profile, recap and home language</b>\nOther sections are currently in Russian.",
            ),
            keyboard(dashboard.languages(prefs), footer(prefs), back=None),
            banner="settings",
            cover=cards.preferences(prefs),
        )
    if action == "shortcut" and not setup:
        bot.answer_callback_query(call.id)
        buttons = [
            (
                ("✓ " if item == prefs.shortcut else "") + prefs.button(item)[0],
                "profile:quick:" + item,
            )
            for item in profiles.choices(uid)
        ]
        return render(
            bot,
            uid,
            tr(
                "🎛 <b>Кнопка рядом с профилем</b>\nВыберите раздел для быстрого доступа.",
                "🎛 <b>Button next to your profile</b>\nChoose a shortcut for the home screen.",
            ),
            keyboard(
                *[buttons[i : i + 2] for i in range(0, len(buttons), 2)], footer(prefs), back=None
            ),
            banner="settings",
            cover=cards.preferences(prefs),
        )
    if action == "zones" or (
        key == "zones" and arg in map(str, range((len(profiles.OFFSETS) + PAGE - 1) // PAGE))
    ):
        bot.answer_callback_query(call.id)
        return zones(bot, uid, prefs, int(arg) if arg else None, setup)
    if key == "lang" and arg in ("ru", "en"):
        change = ("language", arg)
    elif key == "tz" and (arg == "server" or arg in map(str, profiles.OFFSETS)):
        change = ("utc_minutes", None if arg == "server" else int(arg))
    elif not setup and key == "quick" and arg in profiles.choices(uid):
        change = ("shortcut", arg)
    elif not setup and action in ("on", "off"):
        change = ("monthly", action)
    else:
        return bot.answer_callback_query(call.id, STALE)
    profiles.change(uid, *change)
    bot.answer_callback_query(call.id)
    if setup:
        return dashboard.setup(bot, uid, "open")
    return show(bot, call.from_user)


def badges(bot, uid, prefs):
    tr = prefs.tr
    rank = progress.read(uid, profiles.counts(uid))
    lines = [
        tr("⭐ <b>Мои значки</b>", "⭐ <b>My badges</b>")
        + f" · {len(rank.earned)}/{len(progress.BADGES)}",
        tr("Уровень ", "Level ") + str(rank.level) + f" · {rank.xp} XP",
        tr("До следующего уровня", "Next level in") + f" · {100 - rank.xp % 100} XP",
        "",
    ]
    for key, (ru, en, target) in progress.BADGES.items():
        earned = key in rank.earned
        lines.append(
            ("✅ " if earned else "➖ ")
            + tr(ru, en)
            + ("" if earned else f" · {rank.values[key]}/{target}")
        )
    lines.extend(
        [
            "",
            tr(
                "+10 XP за день в боте по UTC. Каждый значок даёт +25 XP один раз.",
                "+10 XP per active UTC day. Each badge gives +25 XP once.",
            ),
        ]
    )
    rows = []
    if uid not in config.VIEWER_IDS:
        lines.append(
            tr(
                "Карточка для пересылки содержит только уровень, XP и число значков.",
                "The share card only shows level, XP and badge count.",
            )
        )
        rows.append([(tr("📊 Получить карточку", "📊 Get share card"), "profile:share")])
    rows.append(footer(prefs))
    return render(
        bot,
        uid,
        "\n".join(lines),
        keyboard(*rows, back=None),
        banner="stats",
        cover=cards.public_rank(
            rank.level,
            rank.xp,
            len(rank.earned),
            progress.THEMES[rank.theme][0],
            prefs.language == "en",
        ),
    )
