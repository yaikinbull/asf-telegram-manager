import datetime
import json
from pathlib import Path

from app.config import ASF_CONFIG_DIR
from app.formatting import b, c, escaped, it
from app.services.games import GAMES
from app.services import presence

SIZE = 10
TITLES = {aid: title for title, aid in GAMES.values() if aid != "0" and "," not in aid}


def occupied(info):
    """ASF exposes IsPlayingPossible. Older bridges also report PlayingBlocked."""
    return bool(
        presence.online(info)
        and (info.get("IsPlayingPossible") is False or info.get("PlayingBlocked"))
    )


def flags(info):
    farmer = info.get("CardsFarmer") or {}
    online = presence.online(info)
    paused = online and bool(
        farmer.get("Paused") or farmer.get("IsPaused") or info.get("Paused") or occupied(info)
    )
    farming = online and not paused and bool(farmer.get("NowFarming"))
    return online, farming, paused


def matches(name, info, query):
    if not query:
        return True
    needle = query.casefold()
    login = (info.get("BotConfig") or {}).get("SteamLogin") or info.get("SteamLogin")
    if needle in name.casefold() or needle in str(login or "").casefold():
        return True
    path = Path(ASF_CONFIG_DIR) / f"{name}.json"
    if path.parent != Path(ASF_CONFIG_DIR) or path.is_symlink():
        return False
    try:
        return (
            needle
            in str(json.loads(path.read_text(encoding="utf-8")).get("SteamLogin") or "").casefold()
        )
    except (OSError, ValueError, AttributeError):
        return False


def page_of(items, page):
    count = max(1, (len(items) + SIZE - 1) // SIZE)
    page = max(0, min(page, count - 1))
    return items[page * SIZE : (page + 1) * SIZE], page, count


def select(result, mode, page, query=""):
    names = []
    for name, info in result.items():
        online, farming, paused = flags(info)
        if mode == "farm" and not farming:
            continue
        if mode == "paused" and online and not paused:
            continue
        if matches(name, info, query):
            names.append(name)
    return page_of(sorted(names, key=str.casefold), page)


def status(result, names, compact):
    states = [flags(info) for info in result.values()]
    online, farming, paused = map(sum, zip(*states)) if states else (0, 0, 0)
    stamp = datetime.datetime.now().strftime("%H:%M:%S")
    header = (
        f"📊 <b>Статус ботов ASF</b> <i>({stamp})</i>\n"
        f"Всего ботов: {len(result)} | Онлайн: {online}\nФармят: {farming} | На паузе: {paused}"
    )
    lines = [header]
    if not names:
        lines.append(
            "Нет подходящих аккаунтов."
            if result
            else "⚠️ <b>Боты не найдены</b> в конфигурации ASF."
        )
    for name in names:
        info = result[name]
        online, farming, paused = flags(info)
        farmer = info.get("CardsFarmer") or {}
        cards = sum(
            g.get("CardsRemaining", 0) for g in farmer.get("GamesToFarm") or []
        ) or farmer.get("CardsRemaining", 0)
        label = b(escaped(name, 70))
        if not online and info.get("KeepRunning") is True:
            lines.append("⏳ " + label + " — Подключение к Steam")
        elif not online:
            lines.append("🔴 " + label + ("" if compact else " — Не в сети (оффлайн / ждёт код)"))
        elif occupied(info):
            lines.append("⏸ " + label + " — Библиотека занята")
        elif paused:
            lines.append("⏸ " + label + " — Пауза")
        elif compact:
            lines.append(("🃏 " if farming else "🟢 ") + label + " · 🃏 " + escaped(cards, 12))
        elif farming:
            games = ", ".join(
                str(g.get("GameName") or g.get("AppID", ""))
                for g in farmer.get("CurrentGamesFarming") or []
            )
            lines.append(
                f"🟢 {label} — В сети\n├ 🃏 Режим: <b>Фарм карточек</b> (осталось: {b(escaped(cards, 12))})\n└ 🎮 Играет в: "
                + it(escaped(games or "—", 90))
            )
        else:
            ids = (info.get("BotConfig") or {}).get("GamesPlayedWhileIdle") or []
            games = ", ".join(TITLES.get(str(x), str(x)) for x in ids)
            lines.append(
                f"🟢 {label} — В сети\n├ ⏳ Режим: <b>Ожидание / Накрутка часов</b>\n└ 🎯 Игры простоя: "
                + c(escaped(games or "нет", 90))
            )
    return ("\n" if compact else "\n\n").join(lines)


def idle_title(app_id, lookup=False):
    from requests import RequestException

    from app.services.games import app_title

    aid = str(app_id)
    if lookup and aid.isdecimal() and aid not in TITLES:
        try:
            TITLES[aid] = app_title(aid)
        except (RequestException, KeyError, ValueError, TypeError):
            pass
    return TITLES.get(aid, aid)
