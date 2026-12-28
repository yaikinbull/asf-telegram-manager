"""Guest data controls. All mutations require a session-bound confirmation."""

import sqlite3
from secrets import token_hex

from app import config
from app.services import privacy


def screen(user, state, action):
    t = state.tr
    title = t("Мои данные", "My data")
    if user.id in config.ADMIN_IDS:
        return (
            title,
            t(
                "В режиме просмотра данные гостя не сохраняются.",
                "Preview mode does not save guest data.",
            ),
            [],
            "settings",
        )
    parts = action.split(":")
    try:
        state.private = privacy.private(user.id)
        notice = ""
        if len(parts) == 3:
            choice = parts[1]
            privacy.change(user.id, choice)
            state.private = choice != "allow"
            if choice == "erase":
                state.reset()
                notice = t(
                    "Данные удалены. Приватный режим включён.", "Data deleted. Private mode is on."
                )
            else:
                notice = t("Настройки сохранены.", "Settings saved.")
        if len(parts) == 2:
            choice = parts[1]
            detail = {
                "hide": t(
                    "Удалить историю визитов и источник заявки? Новые визиты не попадут в статистику и уведомления. План, заявка и вопросы сохранятся.",
                    "Delete visit history and the source of your request? Future visits will be excluded from analytics and alerts. Your plan, request and questions will stay.",
                ),
                "allow": t(
                    "Снова разрешить сбор статистики? Если оповещения о входе включены, при следующем запуске владелец увидит имя, @username и Telegram ID.",
                    "Allow analytics again? If visit alerts are enabled, the owner will see your name, @username and Telegram ID when you next open the demo.",
                ),
                "erase": t(
                    "Удалить план, заявку, вопросы, ответы, оценки и данные визитов? Это действие необратимо. Включится приватный режим. Сообщения в Telegram останутся.",
                    "Permanently delete your plan, request, questions, answers, ratings and visits? Private mode will be enabled. Existing Telegram messages will remain.",
                ),
            }
            rows = [
                [
                    (t("✅ Подтверждаю", "✅ Confirm"), f"privacy:{choice}:{token_hex(8)}"),
                    (t("Отмена", "Cancel"), "privacy"),
                ]
            ]
            return title, detail[choice], rows, "privacy"
        body = [
            t("🔐 Приватный режим · ", "🔐 Private mode · ")
            + (t("вкл", "on") if state.private else t("выкл", "off")),
            t(
                "Приватный режим отключает учёт визитов и оповещения о входе. Чтобы запомнить выбор, храним Telegram ID.",
                "Private mode stops visit tracking and visit alerts. We keep your Telegram ID to remember this choice.",
            ),
            t(
                "Планы и обращения хранятся до 30 дней, заявка до отзыва. Общие счётчики кнопок без ID остаются. Для защиты от спама отметки об обращениях очищаются после 24 часов.",
                "Plans and tickets are retained for up to 30 days, requests until withdrawn. Anonymous click totals remain. Anti-spam markers are cleared after 24 hours.",
            ),
        ]
        rows = [
            [
                (t("Разрешить учёт визитов", "Allow analytics"), "privacy:allow")
                if state.private
                else (t("🔐 Включить приватный режим", "🔐 Enable private mode"), "privacy:hide")
            ],
            [(t("Удалить мои данные", "Delete my data"), "privacy:erase")],
        ]
        if notice:
            body.insert(0, notice)
        return title, "\n\n".join(body), rows, "settings"
    except sqlite3.Error:
        return (
            title,
            t(
                "Хранилище недоступно. Повторите через /privacy.",
                "Storage unavailable. Please try /privacy again.",
            ),
            [],
            "home",
        )
