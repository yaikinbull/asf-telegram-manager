"""Session-local public demo. No real accounts, secrets or system commands."""

from dataclasses import dataclass, field
from math import ceil
from typing import Optional

from app import config
from app.emoji import pack_link
from app.handlers.studio import Editor
from app.services.progress import THEMES

NAMES = ("Nova", "Orbit", "Vega")
GAMES = ("Dota 2", "Subnautica", "Portal 2", "Stardew Valley")
DURATIONS = {"minute": 60, "hour": 3600, "night": 28800}


@dataclass
class Session:
    last: float = 0
    mid: int = 0
    attached: tuple = ()
    allowed: set = field(default_factory=set)
    theme: str = "lime"
    language: str = "ru"
    private: bool = False
    selected: int = 0
    games: list = field(default_factory=lambda: [0, 1, 2])
    playing: list = field(default_factory=lambda: [True, True, False])
    timers: list = field(default_factory=lambda: [0, 0, 0])
    alerts: bool = True
    composing: bool = False
    draft: str = field(default="", repr=False)
    parent: int = 0
    editor: Optional[Editor] = field(default=None, repr=False)
    entry: str = field(default="", repr=False)
    next_export: float = 0
    studio_step: int = 0
    tour_step: int = 0
    tour_account: int = 0
    tour_game: int = 0

    def tr(self, ru, en):
        return en if self.language == "en" else ru

    def reset(self):
        self.theme = "lime"
        self.selected = self.parent = self.tour_account = self.tour_game = 0
        self.games = [0, 1, 2]
        self.playing = [True, True, False]
        self.timers = [0, 0, 0]
        self.composing = False
        self.draft = self.entry = ""
        self.alerts = True
        self.editor = None

    def expire(self, now):
        finished = []
        for i, end in enumerate(self.timers):
            if end and end <= now:
                self.playing[i] = False
                self.timers[i] = 0
                finished.append(NAMES[i])
        return finished

    def status(self, i):
        return "🟢 " + GAMES[self.games[i]] if self.playing[i] else self.tr("⏸ Пауза", "⏸ Paused")


def tour(state, action, now):
    t = state.tr
    title = t("Демо за минуту", "One-minute tour")
    key, _, arg = action.partition(":")[2].partition(":")
    if key == "account":
        state.tour_account = int(arg)
    i = state.tour_account
    name = NAMES[i]
    if key == "account":
        state.tour_step = 2
        buttons = [(game, f"tour:game:{n}") for n, game in enumerate(GAMES)]
        return (
            title,
            t(f"2/3 · Выберите игру для {name}.", f"2/3 · Choose a game for {name}."),
            [buttons[:2], buttons[2:]],
            "tour",
        )
    if key == "game":
        state.tour_step = 3
        state.tour_game = int(arg)
        text = f"3/3 · <b>{name}</b> · {GAMES[state.tour_game]}\n\n"
        text += t(
            "Запустить игру на 60 секунд в демо? Это заменит текущую игру учебного профиля.",
            "Start a 60-second demo session? This replaces the practice profile's current game.",
        )
        return (
            title,
            text,
            [[(t("▶️ Запустить на минуту", "▶️ Start for a minute"), "tour:start")]],
            f"tour:account:{i}",
        )
    if key == "start" and not state.timers[i]:
        state.selected = i
        state.games[i] = state.tour_game
        state.playing[i] = True
        state.timers[i] = now + 60
    if key in ("start", "watch", "finish"):
        if key == "finish":
            state.timers[i] = 0
            state.playing[i] = False
        text = f"<b>{name}</b> · {GAMES[state.games[i]]}\n\n"
        if state.timers[i]:
            state.tour_step = 4
            left = ceil(state.timers[i] - now)
            text += t(
                f"Осталось {left} сек. Нажмите «Обновить», чтобы увидеть результат, или завершите раньше.",
                f"{left} sec left. Tap Refresh to check the result, or finish early.",
            )
            rows = [
                [
                    (t("🔄 Обновить", "🔄 Refresh"), "tour:watch"),
                    (t("⏹ Завершить", "⏹ Finish"), "tour:finish"),
                ]
            ]
        else:
            state.tour_step = 5
            text += t(
                "✅ Готово. Учебная игра остановлена. Теперь можно собрать собственный план на неделю.",
                "✅ Done. The practice game has stopped. Create your own weekly plan next.",
            )
            rows = [
                [
                    (t("📆 Мой план", "📆 My plan"), "studio"),
                    (t("⭐ Тарифы", "⭐ Plans"), "tariffs"),
                ],
                [(t("📖 Поддержка", "📖 Support"), "support")],
            ]
        return title, text, rows, "home"
    state.tour_step = 1
    rows = [
        [(f"🤖 {name} · {state.status(i)}", f"tour:account:{i}")]
        for i, name in enumerate(NAMES)
        if not state.timers[i]
    ]
    if not rows:
        return (
            title,
            t(
                "У всех трёх уже есть таймер. Дождитесь окончания или отмените один в «Таймерах».",
                "All three already have timers. Wait for one to end or cancel one in Timers.",
            ),
            [[(t("⏱ Таймеры", "⏱ Timers"), "timers")]],
            "home",
        )
    return (
        title,
        t(
            "1/3 · Выберите учебный аккаунт без таймера. Настоящие игры и Steam не затрагиваются.",
            "1/3 · Pick a practice account without a timer. No changes to real games or Steam.",
        ),
        rows,
        "home",
    )


def _main(state, welcome):
    t = state.tr
    apps = [(t("🤖 Аккаунты", "🤖 Accounts"), "accounts"), (t("🎮 Игры", "🎮 Games"), "games")]
    cabinet = [(t("👤 Кабинет", "👤 Account"), "cabinet"), (t("⭐ Тарифы", "⭐ Plans"), "tariffs")]
    start = [
        (t("📆 Мой план", "📆 My plan"), "studio"),
        (t("⏱ Демо за минуту", "⏱ Quick tour"), "tour"),
    ]
    if welcome:
        body = t(
            "Три учебных аккаунта. Пароль Steam не нужен. Попробуйте таймер за минуту или соберите план игр на неделю.",
            "Three practice accounts. No Steam password needed. Try a one-minute timer or build a weekly gaming plan.",
        )
        if state.private:
            body += t("\n\n🔐 Приватный режим включён.", "\n\n🔐 Private mode is on.")
        else:
            if config.DEMO_ANALYTICS:
                body += t(
                    "\n\nСчитаем визиты и интерес к разделам. Тема и язык сохраняются 30 дней.",
                    "\n\nWe count visits and feature usage. Theme and language are kept for 30 days.",
                )
            if config.DEMO_VISIT_ALERTS:
                body += t(
                    "\nПри первом входе владелец видит имя, @username и Telegram ID.",
                    "\nThe owner sees your name, @username and Telegram ID on your first visit.",
                )
        themes = _themes(state, "pick")
        rows = [
            start,
            themes[:2],
            themes[2:],
            apps,
            [(t("⏱ Таймеры", "⏱ Timers"), "timers"), (t("📊 Статистика", "📊 Stats"), "stats")],
            cabinet,
            [("RU / EN", "language"), (t("🔐 Мои данные", "🔐 My data"), "privacy")],
            [(t("Пропустить → Главная", "Skip → Home"), "home")],
        ]
        return t("Быстрый старт", "Quick start"), body, rows, "home"
    active = sum(state.playing)
    timers = sum(bool(v) for v in state.timers)
    body = t(
        f"🟢 В игре {active} из 3  ·  ⏱ Таймеров {timers}\n\nВсе аккаунты вымышлены. Пароль Steam не нужен.",
        f"🟢 Playing {active} of 3  ·  ⏱ Timers {timers}\n\nAll accounts are simulated. No Steam password needed.",
    )
    rows = [
        start,
        apps,
        [("🔐 Guard", "guard"), (t("⏱ Таймеры", "⏱ Timers"), "timers")],
        [(t("📊 Статистика", "📊 Stats"), "stats"), (t("🖥 Сервер", "🖥 Server"), "server")],
        [(t("👤 Профиль", "👤 Profile"), "profile"), (t("🎨 Стиль", "🎨 Theme"), "style")],
        cabinet,
        [(t("⚙️ Настройки", "⚙️ Settings"), "settings"), (t("🔄 Обновить", "🔄 Refresh"), "home")],
    ]
    return t("Моя ферма", "My farm"), body, rows, "home"


def _themes(state, action):
    return [
        (("✓ " if k == state.theme else "") + state.tr(ru, en), action + ":" + k)
        for k, (_, ru, en) in THEMES.items()
    ]


def screen(state, action, now):
    key, _, arg = action.partition(":")
    t = state.tr
    if key == "select":
        state.selected = int(arg)
        action = "account"
    i = state.selected
    if key == "play":
        state.games[i] = int(arg)
        state.playing[i] = True
        state.timers[i] = 0
        action = "account"
    elif action == "toggle":
        state.playing[i] = not state.playing[i]
        state.timers[i] = 0
        action = "account"
    elif key == "duration":
        state.timers[i] = now + DURATIONS[arg]
        state.playing[i] = True
        action = "timers"
    elif action == "cancel":
        state.timers[i] = 0
        action = "timers"
    elif action == "alerts":
        state.alerts = not state.alerts
        action = "settings"
    elif key in ("theme", "pick"):
        state.theme = arg
        action = "welcome" if key == "pick" else "style"
    elif key == "lang":
        state.language = arg
        action = "settings"
    if action in ("home", "welcome"):
        return _main(state, action == "welcome")
    back = "home"
    accounts = (t("🤖 Аккаунты", "🤖 Accounts"), "accounts")
    stats = (t("📊 Статистика", "📊 Stats"), "stats")
    if action == "accounts":
        title = t("Аккаунты", "Accounts")
        body = t(
            "Выберите аккаунт. Игры и таймеры у каждого свои.",
            "Select an account. Each has its own game and timer.",
        )
        rows = [
            [(f"🤖 {name} · {state.status(idx)}", f"select:{idx}")]
            for idx, name in enumerate(NAMES)
        ]
    elif action == "account":
        title, back = NAMES[i], "accounts"
        body = (
            state.status(i)
            + "\n"
            + (
                t("⏱ Таймер включён", "⏱ Timer active")
                if state.timers[i]
                else t("⏱ Без таймера", "⏱ No timer")
            )
        )
        rows = [
            [
                (
                    (t("⏸ Пауза", "⏸ Pause") if state.playing[i] else t("▶️ Запустить", "▶️ Start")),
                    "toggle",
                )
            ],
            [(t("🎮 Игры", "🎮 Games"), "games"), (t("⏱ Таймер", "⏱ Timer"), "timers")],
        ]
    elif action == "games":
        title, back = t("Игры", "Games"), "account"
        body = f"👤 {NAMES[i]} · {state.status(i)}\n" + t(
            "Выбор игры перезапустит демосессию этого аккаунта и сбросит его таймер.",
            "Choosing a game restarts this practice session and clears its timer.",
        )
        buttons = [(game, f"play:{j}") for j, game in enumerate(GAMES)]
        rows = [
            buttons[:2],
            buttons[2:],
            [(t("👥 Сменить аккаунт", "👥 Switch account"), "accounts")],
        ]
    elif action == "timers":
        title, back = t("Таймеры", "Timers"), "account"
        game = GAMES[state.games[i]]
        body = f"👤 {NAMES[i]} · {state.status(i)}\n" + t(
            f"Запустить {game} и поставить на паузу через…\n", f"Start {game} and pause after…\n"
        )
        for j, end in enumerate(state.timers):
            if end:
                m, s = divmod(ceil(end - now), 60)
                body += f"\n⏱ {NAMES[j]} · {m:02}:{s:02}"
        rows = [
            [
                (t("1 мин", "1 min"), "duration:minute"),
                (t("1 час", "1 hour"), "duration:hour"),
                (t("8 часов", "8 hours"), "duration:night"),
            ],
            [(t("🔄 Обновить", "🔄 Refresh"), "timers"), accounts],
        ]
        if state.timers[i]:
            rows.append([(t("❌ Отменить · ", "❌ Cancel · ") + NAMES[i], "cancel")])
    elif action == "guard":
        title = "Steam Guard"
        body = t(
            "🔐 Коды скрыты в демо. Не присылайте логины, пароли и коды Steam.",
            "🔐 Codes are hidden in the demo. Never send Steam logins, passwords or codes.",
        )
        rows = [[accounts]]
    elif action == "server":
        title = t("Сервер", "Server")
        body = (
            t("🖥 Пример показателей", "🖥 Sample readings")
            + "\n\nCPU  ▰▰▱▱▱▱▱▱  25%\nRAM  ▰▰▰▰▱▱▱▱  50%\nSSD  ▰▰▰▱▱▱▱▱  38%\n\n"
            + t("Управление сервером в демо закрыто.", "Server controls are disabled in the demo.")
        )
        rows = [[stats]]
    elif action == "stats":
        title = t("Статистика", "Stats")
        body = (
            t(
                "📈 Пример за неделю\n<code>▂▅▆▃▇█▅</code>  96 часов на трёх аккаунтах\n⭐ Лидер · Nova · 42 ч\n\nСейчас в игре · ",
                "📈 Sample week\n<code>▂▅▆▃▇█▅</code>  96 hours on three accounts\n⭐ Leader · Nova · 42 h\n\nPlaying now · ",
            )
            + f"{sum(state.playing)}/3"
        )
        rows = [[accounts, (t("👤 Профиль", "👤 Profile"), "profile")]]
    elif action == "profile":
        title = t("Профиль", "Profile")
        body = t(
            "👤 Гость · пример профиля\n⭐ Уровень 4 · 375 XP · 5 значков\n🎨 Стиль · ",
            "👤 Guest · sample profile\n⭐ Level 4 · 375 XP · 5 badges\n🎨 Theme · ",
        ) + t(*THEMES[state.theme][1:])
        rows = [
            [(t("🎨 Выбрать стиль", "🎨 Pick a theme"), "style"), stats],
            [(t("📆 Мой план", "📆 My plan"), "studio")],
        ]
    elif action == "style":
        title, back = t("Оформление", "Appearance"), "profile"
        body = (
            t("🎨 Стиль · ", "🎨 Theme · ")
            + t(*THEMES[state.theme][1:])
            + t(
                "\nВыберите цвет для баннеров и кнопок.", "\nPick a colour for banners and buttons."
            )
            + pack_link(state.theme, state.language == "en")
        )
        buttons = _themes(state, "theme")
        rows = [buttons[:2], buttons[2:]]
    elif action == "settings":
        title = t("Настройки", "Settings")
        body = t(
            "Оповещения показывают завершённые таймеры при следующем переходе в демо. Сброс демо не удалит сохранённый план.",
            "Alerts show finished timers on your next demo action. Resetting the demo keeps your saved plan.",
        )
        rows = [
            [
                (
                    t("🔔 Оповещения · ", "🔔 Alerts · ")
                    + (t("вкл", "on") if state.alerts else t("выкл", "off")),
                    "alerts",
                )
            ],
            [(t("🎨 Стиль", "🎨 Theme"), "style"), (t("📖 Помощь", "📖 Help"), "help")],
            [("RU / EN", "language"), (t("🔐 Мои данные", "🔐 My data"), "privacy")],
            [
                (t("🎛 Быстрый старт", "🎛 Quick start"), "welcome"),
                (t("🔄 Сбросить демо", "🔄 Reset demo"), "reset"),
            ],
        ]
    elif action == "language":
        title, body, back = (
            t("Язык", "Language"),
            t("Выберите язык демо.", "Choose a demo language."),
            "settings",
        )
        rows = [
            [
                (("✓ " if key == state.language else "") + label, "lang:" + key)
                for key, label in (("ru", "Русский"), ("en", "English"))
            ]
        ]
    elif action == "help":
        title = t("Как попробовать", "Getting started")
        body = t(
            "Откройте /tour для тренировки или /studio для расчёта расписания. Учебные игры сбрасываются после 30 минут бездействия или перезапуска.\n\n/cabinet — ваша заявка\n/tariffs — сравнение тарифов\n/privacy — управление данными",
            "Open /tour for a walkthrough or /studio to plan a week. Practice games reset after 30 minutes of inactivity or a restart.\n\n/cabinet — your request\n/tariffs — compare plans\n/privacy — manage data",
        )
        rows = [
            [
                (t("⏱ Демо за минуту", "⏱ Quick tour"), "tour"),
                (t("📆 Мой план", "📆 My plan"), "studio"),
            ],
            [accounts, (t("📖 Поддержка", "📖 Support"), "support")],
        ]
    else:
        raise ValueError("Invalid demo action")
    return title, body, rows, back
