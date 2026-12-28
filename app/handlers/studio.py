"""Private PULSE Studio editor. The guest router verifies callbacks and message ownership."""

import re
import sqlite3
from dataclasses import dataclass, replace
from io import BytesIO
from secrets import token_hex
from time import monotonic

from app import config
from app.services import studio

WEEKDAYS = ("Пн Вт Ср Чт Пт Сб Вс", "Mo Tu We Th Fr Sa Su")


@dataclass
class Editor:
    plan: studio.Plan = studio.Plan()
    saved: studio.Plan = studio.Plan()
    revision: str = ""
    mode: str = ""
    aid: int = 0


def _clock(minutes):
    return "%02d:%02d" % divmod(minutes % 1440, 60)


def _zone(offset):
    return "UTC" + ("+" if offset >= 0 else "−") + _clock(abs(offset))


def _time_range(plan):
    return _clock(plan.start) + "–" + _clock(plan.start + plan.duration)


def _parse_window(text):
    match = re.fullmatch(
        r"([01][0-9]|2[0-3]):([0-5][0-9])\s*[-–—]\s*([01][0-9]|2[0-3]):([0-5][0-9])", text
    )
    if not match:
        raise ValueError
    start, end = [int(match[i]) * 60 + int(match[i + 1]) for i in (1, 3)]
    length = (end - start) % 1440
    if length < 15:
        raise ValueError
    return start, length


def _parse_zone(text):
    match = re.fullmatch(
        r"(?:UTC)?([+-]?)([0-9]{1,2})(?::(00|15|30|45))?", text.upper().replace("−", "-")
    )
    if not match:
        raise ValueError
    offset = (int(match[2]) * 60 + int(match[3] or 0)) * (-1 if match[1] == "-" else 1)
    if not -720 <= offset <= 840:
        raise ValueError
    return offset


def _rows(buttons, size=2):
    return [buttons[i : i + size] for i in range(0, len(buttons), size)]


def _game(editor):
    return next((g for g in editor.plan.games if g.aid == editor.aid), None)


def _modify(editor, hours=None, done=None):
    item = _game(editor)
    if hours is None:
        if not item or not 0 <= done <= item.hours:
            raise ValueError
        goal = replace(item, done=done)
    else:
        goal = studio.Goal(editor.aid, hours, item.done if item else 0)
    games = tuple(goal if g.aid == editor.aid else g for g in editor.plan.games)
    updated = replace(editor.plan, games=games if item else games + (goal,))
    updated.validate()
    editor.plan = updated


def _summary(t, plan, days):
    hours = sum(g.hours for g in plan.games)
    unit = t("ч", "h")
    if plan.days == 127:
        selected = t("Каждый день", "Every day")
    else:
        selected = " ".join(day for i, day in enumerate(days) if plan.days & (1 << i))
    lines = [
        f"{selected} · {_time_range(plan)} · {_zone(plan.offset)}",
        t("Выполнено", "Completed") + f" · {hours - plan.remaining}/{hours} {unit}",
    ]
    if plan.remaining:
        end = studio.forecast(plan).finish.strftime("%d.%m.%Y %H:%M")
        lines.append(t("Прогноз до", "Projected finish") + f" <b>{end}</b>")
    else:
        lines.append(t("✅ Все цели достигнуты", "✅ All goals completed"))
    return "\n".join(lines)


def _calendar(t, plan, days):
    view = studio.forecast(plan)
    lines = [t("Ближайшие 7 дней", "Next 7 days") + " · " + _zone(plan.offset)]
    for i in range(7):
        day = view.today + i * studio.DAY
        blocks = [b for b in view.blocks if b.start.date() == day.date()]
        minutes = sum(b.minutes for b in blocks)
        duration = "%d:%02d" % divmod(minutes, 60) if minutes else "—"
        lines.append(f"<code>{days[day.weekday()]} {day:%d.%m}  {duration:>5}</code>")
    if view.blocks:
        next_block = view.blocks[0]
        lines.append(
            t("\nДалее", "\nUp next")
            + f" · {studio.name(next_block.aid)}\n{next_block.start:%d.%m %H:%M} – {next_block.end:%d.%m %H:%M}"
        )
    else:
        lines.append(t("\nНа этой неделе сеансов больше нет.", "\nNo sessions left this week."))
    lines.append(t("План не запускает игры в Steam.", "The planner does not start games on Steam."))
    return "\n".join(lines), view


def _export(bot, args):
    uid, calendar, caption, error = args
    data = BytesIO(calendar)
    data.name = "pulse-week.ics"
    try:
        bot.send_document(uid, data, caption=caption, disable_notification=True)
    except Exception:
        # A timeout may happen after delivery. Do not automatically resend the file.
        bot.send_message(uid, error, disable_notification=True)


ROOT = "studio"


def _input(state, mode, text=None):
    t = state.tr
    editor = state.editor
    plan = editor.plan
    prompts = {
        "search": t(
            "Введите название из каталога или любой числовой Steam AppID. Например, Dota 2 или 570.",
            "Enter a catalogue title or a numeric Steam AppID. For example, Dota 2 or 570.",
        ),
        "hours": t(
            "Введите цель от 1 до 1000 целых часов. Она не может быть меньше уже выполненного времени.",
            "Enter 1–1000 whole hours, at least as many as you have already completed.",
        ),
        "done": t(
            "Сколько целых часов уже выполнено? Введите общее число от 0 до цели.",
            "How many whole hours have you completed? Enter the total from 0 to your goal.",
        ),
        "window": t(
            "Введите время от 15 минут в формате 18:00–22:00. Ночной интервал относится ко дню начала.",
            "Enter a time range of at least 15 minutes, e.g. 18:00–22:00. Overnight sessions belong to their starting day.",
        ),
        "zone": t(
            "Введите смещение UTC от −12 до +14. Например, +3 или +05:30. Переход на летнее время задаётся вручную.",
            "Enter an offset between UTC−12 and UTC+14, e.g. +3 or +05:30. Adjust daylight saving manually.",
        ),
    }
    back = {"window": "studio:schedule", "zone": "studio:schedule", "search": "studio:add"}.get(
        mode, ROOT
    )
    if text is None:
        editor.mode = mode
        return prompts[mode], [], back
    try:
        if mode == "search":
            results = studio.find(text)
            if not results:
                raise ValueError
            rows = _rows([(studio.name(aid), f"studio:pick:{aid}") for aid in results])
            rows.append([(t("🔍 Другой запрос", "🔍 Search again"), "studio:ask:search")])
            return t("Выберите игру.", "Choose a game."), rows, "studio:add"
        if mode == "window":
            start, duration = _parse_window(text)
            editor.plan = replace(plan, start=start, duration=duration)
            return _schedule(state, False)
        elif mode == "zone":
            editor.plan = replace(plan, offset=_parse_zone(text))
            return _schedule(state, False)
        elif mode in ("done", "hours"):
            if not re.fullmatch(r"[0-9]{1,4}", text):
                raise ValueError
            _modify(editor, **{mode: int(text)})
            return _overview(state, False)
    except ValueError:
        editor.mode = mode
        return t("Не получилось. ", "Please try again. ") + prompts[mode], [], back
    raise ValueError("Invalid input mode")


def _catalogue(state, preview, page):
    t = state.tr
    plan = state.editor.plan
    items = list(studio.CATALOG.items())
    rows = _rows(
        [
            (
                ("✓ " if any(g.aid == aid for g in plan.games) else "") + label,
                f"studio:pick:{aid}",
            )
            for aid, label in items[page * 6 : page * 6 + 6]
        ]
    )
    nav = []
    if page:
        nav.append(("←", f"studio:add:{page - 1}"))
    nav.append((f"{page + 1}/{(len(items) + 5) // 6}", f"studio:add:{page}"))
    if (page + 1) * 6 < len(items):
        nav.append(("→", f"studio:add:{page + 1}"))
    rows.append(nav)
    if not preview:
        rows.append([(t("🔍 Название или AppID", "🔍 Name or AppID"), "studio:ask:search")])
    return (
        t(
            "Выберите игру из каталога. До пяти игр в одном плане.",
            "Pick a title from the catalogue. Up to five games per plan.",
        ),
        rows,
        ROOT,
    )


def _goal(state, preview, key):
    t = state.tr
    editor = state.editor
    plan = editor.plan
    unit = t("ч", "h")
    hour_prompt = t("Выберите цель в часах.", "Choose a goal in hours.")
    if key == "hours":
        current = _game(editor)
        sizes = [h for h in (5, 10, 25, 50, 100, 250, 1000) if not current or h >= current.done]
        rows = _rows([(f"{h} {unit}", f"studio:hoursset:{h}") for h in sizes], 3)
        if not preview:
            rows.append([(t("✏️ Ввести число", "✏️ Custom hours"), "studio:ask:hours")])
        return f"🎮 <b>{studio.name(editor.aid)}</b>\n{hour_prompt}", rows, ROOT
    current = _game(editor)
    lines = [
        f"🎮 <b>{studio.name(current.aid)}</b> · {current.done}/{current.hours} {unit}",
        t("Прогресс отмечается вручную.", "Progress is tracked manually."),
    ]
    rows = [[(t("🎯 Цель", "🎯 Goal"), "studio:hours")]]
    if not preview:
        rows[0].append((t("⏱ Прогресс", "⏱ Progress"), "studio:ask:done"))
    if current.done < current.hours:
        rows.append([(t("✅ Завершить", "✅ Complete"), "studio:complete")])
    else:
        rows.append([(t("Начать заново", "Start over"), "studio:again")])
    if plan.games[0] != current:
        rows.append([(t("На первое место", "Move to top"), "studio:first")])
    rows.append([(t("Убрать из плана", "Remove from plan"), "studio:drop")])
    return "\n\n".join(lines), rows, ROOT


def _schedule(state, preview, notice=""):
    t = state.tr
    days = t(*WEEKDAYS).split()
    editor = state.editor
    plan = editor.plan
    rows = _rows(
        [
            (("✓ " if plan.days & (1 << i) else "") + day, f"studio:day:{i}")
            for i, day in enumerate(days)
        ],
        4,
    )
    rows.extend(
        [
            [
                (t("Вечера", "Evenings"), "studio:preset:31:1080:240"),
                (t("Ночи", "Nights"), "studio:preset:127:1320:480"),
            ],
            [
                (t("Выходные", "Weekends"), "studio:preset:96:600:480"),
                (t("Ежедневно", "Every day"), "studio:preset:127:1080:240"),
            ],
        ]
    )
    if not preview:
        rows.append(
            [
                (t("⏱ Время", "⏱ Time window"), "studio:ask:window"),
                (t("🌐 Часовой пояс", "🌐 Time zone"), "studio:ask:zone"),
            ]
        )
    rows.append([(t("📆 Неделя", "📆 Week"), "studio:week"), (t("✅ Готово", "✅ Done"), ROOT)])
    body = (
        _summary(t, plan, days)
        + "\n\n"
        + t(
            "Отметьте дни или выберите готовое расписание. Время местное, смещение UTC фиксированное.",
            "Select days or choose a preset. Times are local with a fixed UTC offset.",
        )
    )
    return (notice + "\n" if notice else "") + body, rows, ROOT


def _week(uid, state, export, after_render):
    t = state.tr
    plan = state.editor.plan
    days = t(*WEEKDAYS).split()
    body, view = _calendar(t, plan, days)
    rows = []
    if view.blocks and uid not in config.ADMIN_IDS:
        if export:
            if state.next_export > monotonic():
                body += t(
                    "\nКалендарь можно скачать раз в минуту.",
                    "\nYou can download the calendar once a minute.",
                )
            else:
                state.next_export = monotonic() + 60
                caption = t(
                    "План на 7 дней · импортируйте файл в календарь.",
                    "7-day plan · import this file into your calendar.",
                )
                error = t(
                    "Telegram не подтвердил отправку календаря. Если файла нет, повторите через минуту.",
                    "Telegram did not confirm delivery. If no file arrived, try again in a minute.",
                )
                after_render.append((_export, (uid, studio.calendar_file(view), caption, error)))
        rows.append([(t("📆 Скачать .ics", "📆 Download .ics"), "studio:export")])
    rows.append([(t("⚙️ Расписание", "⚙️ Schedule"), "studio:schedule")])
    return body, rows, ROOT


def _storage(uid, state, key, arg):
    t = state.tr
    editor = state.editor
    plan = editor.plan
    days = t(*WEEKDAYS).split()
    if key == "save":
        body = (
            _summary(t, plan, days)
            + "\n\n"
            + t(
                "Сохранить игры, цели, прогресс и расписание с вашим Telegram ID на 30 дней с последнего сохранения? Предыдущий план заменится. Удалить его можно в любой момент.",
                "Save the games, goals, progress and schedule with your Telegram ID for 30 days from the last save? This replaces your previous plan. You can delete it at any time.",
            )
        )
        return (
            body,
            [
                [
                    (t("✅ Сохранить", "✅ Save"), "studio:commit:" + token_hex(8)),
                    (t("Отмена", "Cancel"), ROOT),
                ]
            ],
            ROOT,
        )
    if key == "delete":
        return (
            t("Удалить сохранённый план и черновик?", "Delete your saved plan and draft?"),
            [
                [
                    (t("❌ Удалить", "❌ Delete"), "studio:purge:" + token_hex(8)),
                    (t("Отмена", "Cancel"), ROOT),
                ]
            ],
            ROOT,
        )
    try:
        if key == "commit":
            success = studio.save(uid, plan, editor.revision, arg)
            if success:
                editor.saved, editor.revision = plan, arg
                state.studio_step = 3
                notice = t("✅ План сохранён на 30 дней.", "✅ Plan saved for 30 days.")
        else:
            success = studio.remove(uid, editor.revision)
            if success:
                state.editor = Editor()
                notice = t("План удалён.", "Plan deleted.")
    except sqlite3.Error:
        return (
            t(
                "Хранилище недоступно. Попробуйте ещё раз.",
                "Storage unavailable. Please try again.",
            ),
            [],
            ROOT,
        )
    if not success:
        return (
            t(
                "План изменился или истёк. Откройте свежую версию.",
                "The plan changed or expired. Reload the latest version.",
            ),
            [[(t("🔄 Загрузить", "🔄 Reload"), "studio:reload")]],
            "cabinet",
        )
    return _overview(state, False, notice)


def _overview(state, preview, notice=""):
    t = state.tr
    days = t(*WEEKDAYS).split()
    unit = t("ч", "h")
    editor = state.editor
    plan = editor.plan
    lines = [notice] if notice else []
    rows = []
    if plan.games:
        state.studio_step = max(2, state.studio_step)
        lines.append(_summary(t, plan, days))
        rows.extend(
            [
                [
                    (
                        f"{i + 1} · {studio.name(g.aid)} · {g.done}/{g.hours} {unit}",
                        f"studio:pick:{g.aid}",
                    )
                ]
                for i, g in enumerate(plan.games)
            ]
        )
        lines.append(
            t(
                "Цели считаются по очереди. Нажмите на игру, чтобы отметить прогресс или изменить порядок.",
                "Goals are planned in order. Select a game to update progress or change priority.",
            )
        )
    else:
        lines.append(
            t(
                "Соберите очередь из одной или нескольких игр (до пяти), задайте цели в часах и узнайте дату завершения.",
                "Plan up to five games, set goals in hours and see a projected finish date.",
            )
        )
    if len(plan.games) < studio.MAX_GAMES:
        rows.append([(t("➕ Добавить игру", "➕ Add game"), "studio:add")])
    if plan.games:
        rows.append(
            [
                (t("⚙️ Расписание", "⚙️ Schedule"), "studio:schedule"),
                (t("📆 Неделя", "📆 Week"), "studio:week"),
            ]
        )
    if preview:
        lines.append(
            t(
                "Просмотр администратора. Изменения временные.",
                "Admin preview. Changes are temporary.",
            )
        )
    elif plan != editor.saved:
        lines.append(
            t(
                "Черновик · сохраните изменения до выхода.",
                "Draft · save your changes before leaving.",
            )
        )
        buttons = [(t("Сбросить правки", "Undo edits"), "studio:undo")]
        if plan.games:
            buttons.insert(0, (t("✅ Сохранить", "✅ Save"), "studio:save"))
        rows.append(buttons)
    elif editor.revision and not notice:
        lines.append(t("✅ План сохранён", "✅ Plan saved"))
    if editor.revision:
        rows.append([(t("Удалить план", "Delete plan"), "studio:delete")])
    lines.append(
        t(
            "Только расчёт. Игры в Steam не запускаются.",
            "Forecast only. No games are started on Steam.",
        )
    )
    return "\n\n".join(lines), rows, "cabinet"


def _edit(uid, state, key, arg, after_render):
    preview = uid in config.ADMIN_IDS
    editor = state.editor
    mode, editor.mode = editor.mode, ""
    text, state.entry = state.entry, ""
    plan = editor.plan
    if key == "ask" and not preview:
        return _input(state, arg)
    if key == "input" and not preview and mode:
        return _input(state, mode, text)
    if key == "add":
        return _catalogue(state, preview, int(arg or 0))
    if key == "pick":
        editor.aid = int(arg)
        key = "edit" if _game(editor) else "hours"
    if key in ("hours", "edit"):
        return _goal(state, preview, key)
    if key in ("save", "delete", "commit", "purge") and not preview:
        return _storage(uid, state, key, arg)
    if key in ("week", "export"):
        return _week(uid, state, key == "export", after_render)
    if key == "schedule":
        return _schedule(state, preview)
    if key == "undo":
        editor.plan = editor.saved
    elif key in ("first", "drop"):
        remaining = tuple(g for g in plan.games if g.aid != editor.aid)
        editor.plan = replace(
            plan, games=((_game(editor),) + remaining if key == "first" else remaining)
        )
    elif key == "hoursset":
        _modify(editor, hours=int(arg))
    elif key in ("complete", "again"):
        _modify(editor, done=_game(editor).hours if key == "complete" else 0)
    elif key == "day":
        mask = plan.days ^ (1 << int(arg))
        notice = ""
        if mask:
            editor.plan = replace(plan, days=mask)
        else:
            notice = state.tr("Оставьте хотя бы один день.", "Keep at least one active day.")
        return _schedule(state, preview, notice)
    elif key == "preset":
        days_mask, start, duration = map(int, arg.split(":"))
        editor.plan = replace(plan, days=days_mask, start=start, duration=duration)
        return _schedule(state, preview)
    return _overview(state, preview)


def screen(user, state, action, after_render):
    t = state.tr
    uid = user.id
    preview = uid in config.ADMIN_IDS
    title = t("Мой план", "My plan")
    key, _, arg = action.partition(":")[2].partition(":")
    if not state.editor or key == "reload":
        try:
            snapshot = None if preview else studio.load(uid)
        except (sqlite3.Error, ValueError, TypeError):
            return (
                title,
                t(
                    "Не удалось открыть план. Попробуйте позже.",
                    "Plan unavailable. Please try again later.",
                ),
                [],
                "cabinet",
            )
        state.editor = (
            Editor(snapshot.plan, snapshot.plan, snapshot.revision) if snapshot else Editor()
        )
    body, rows, back = _edit(uid, state, key, arg, after_render)
    return title, body, rows, back
