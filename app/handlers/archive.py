import html
import re
import time

from app.database import db
from app.handlers.common import render
from app.keyboards.main_kb import keyboard
from app.services import profiles
from app.services.releases import RETENTION

SIZE = 6


def show_archive(bot, uid, action, value):
    cutoff = int(time.time()) - RETENTION
    with db.connection() as conn:
        args = (uid, cutoff)
        if action == "read":
            item = conn.execute(
                "SELECT body FROM notice_archive WHERE chat_id=? AND created>? AND id=?",
                (*args, value),
            ).fetchone()
            page = (
                conn.execute(
                    "SELECT count(*) FROM notice_archive WHERE chat_id=? AND created>? AND id>?",
                    (*args, value),
                ).fetchone()[0]
                // SIZE
            )
        else:
            item = None
            page = value
        count = conn.execute(
            "SELECT count(*) FROM notice_archive WHERE chat_id=? AND created>?", args
        ).fetchone()[0]
        pages = max(1, (count + SIZE - 1) // SIZE)
        page = min(page, pages - 1)
        rows = conn.execute(
            "SELECT * FROM notice_archive WHERE chat_id=? AND created>? ORDER BY id DESC LIMIT ? OFFSET ?",
            (*args, SIZE, page * SIZE),
        ).fetchall()
    if item:
        return render(
            bot, uid, item["body"], keyboard(back=f"notify:archive:{page}"), banner="notify"
        )
    prefs = profiles.get(uid)
    buttons = []
    for row in rows:
        date = prefs.local(row["created"]).strftime("%d.%m %H:%M")
        label = html.unescape(re.sub(r"<[^>]*>", "", row["body"])).split("\n")[0][:36]
        buttons.append([(f"{date} · {label}", f"notify:read:{row['id']}")])
    if pages > 1:
        buttons.append(
            [
                ("←", f"notify:archive:{max(0, page - 1)}"),
                (f"{page + 1}/{pages}", "noop"),
                ("→", f"notify:archive:{min(pages - 1, page + 1)}"),
            ]
        )
    title = "📖 <b>Архив уведомлений · 30 дней</b>\n" + (
        f"Всего {count} · {prefs.zone}" if count else "Пока нет уведомлений."
    )
    return render(bot, uid, title, keyboard(*buttons, back="notifications"), banner="notify")
