from app.keyboards.main_kb import keyboard
from app.services.games import GAMES


def games_inline_keyboard(back="home"):
    return keyboard(
        [("👤 Сменить аккаунт", "select_target")],
        [("🔍 Поиск игры", "search_game"), ("⭐ Избранное", "favorites")],
        [("⏱ Таймер", "set_game_goal"), ("🛑 Стоп", "game_stop")],
        [("🎯 Цель в часах", "plan:goal"), ("🕒 Расписание", "plan:week")],
        [("📖 Мои планы", "plans:0"), ("Сценарий", "tools:sequence")],
        back=back,
    )


def favorites(add=False):
    items = [(title, "game_" + key) for key, (title, _) in GAMES.items() if key != "stop"]
    rows = [items[i : i + 2] for i in range(0, len(items), 2)]
    if add:
        rows.insert(0, [("➕ Добавить игру", "favadd")])
    return keyboard(*rows, back="selected_games")
