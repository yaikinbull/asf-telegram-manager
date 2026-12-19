import os, re, json, time, html, shutil, datetime, threading, subprocess, requests, telebot
from telebot import types

BASE_DIR = "/root/asf-tg"
SECRETS_FILE = os.path.join(BASE_DIR, "secrets.json")
START_TIME_FILE = os.path.join(BASE_DIR, "farm_start.txt")
GOALS_FILE = os.path.join(BASE_DIR, "game_goals.json")
ASF_CONFIG_DIR = "/root/asf/config"

with open(SECRETS_FILE, "r", encoding="utf-8") as f:
    SECRETS = json.load(f)

TG_TOKEN = SECRETS["TG_TOKEN"]
OWNER_ID = int(SECRETS["OWNER_ID"])
ASF_PASS = SECRETS["ASF_PASS"]

ASF_PORT = 1242
ASF_CMD_URL = f"http://127.0.0.1:{ASF_PORT}/Api/Command"
ASF_BOT_URL = f"http://127.0.0.1:{ASF_PORT}/Api/Bot/ASF"

bot = telebot.TeleBot(TG_TOKEN, parse_mode="HTML")
USER_WIZARD = {}
TARGET_BOT = {}

if not os.path.exists(START_TIME_FILE):
    with open(START_TIME_FILE, "w", encoding="utf-8") as f:
        f.write(str(time.time()))

QUICK_COMMANDS = {
    "⏸ Пауза фарма": "pause ASF",
    "▶️ Возобновить фарм": "resume ASF"
}

GAMES = {
    "ron": ("Ready or Not", "1144200"),
    "dbd": ("Dead by Daylight", "381210"),
    "dota": ("Dota 2", "570"),
    "subnautica": ("Subnautica", "264710"),
    "phasma": ("Phasmophobia", "739630"),
    "all": ("Все 5 игр сразу", "1144200,381210,570,264710,739630"),
    "stop": ("Остановка игры", "0")
}

def b(s):
    return "\x3cb\x3e" + str(s) + "\x3c/b\x3e"

def c(s):
    return "\x3ccode\x3e" + str(s) + "\x3c/code\x3e"

def it(s):
    return "\x3ci\x3e" + str(s) + "\x3c/i\x3e"

def get_bot_names():
    if not os.path.exists(ASF_CONFIG_DIR):
        return []
    return [fn[:-5] for fn in sorted(os.listdir(ASF_CONFIG_DIR)) if fn.endswith(".json") and fn != "ASF.json"]

def load_goals():
    if os.path.exists(GOALS_FILE):
        try:
            with open(GOALS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def save_goals(goals):
    with open(GOALS_FILE, "w", encoding="utf-8") as f:
        json.dump(goals, f, indent=2, ensure_ascii=False)

def update_idle_config(bot_name, app_ids_str, mode="set"):
    targets = get_bot_names() if bot_name == "ASF" else [bot_name]
    new_ids = [int(x.strip()) for x in str(app_ids_str).split(",") if x.strip().isdigit() and int(x.strip()) > 0]
    for name in targets:
        cfg_path = os.path.join(ASF_CONFIG_DIR, f"{name}.json")
        if not os.path.exists(cfg_path):
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if mode == "set":
                cfg["GamesPlayedWhileIdle"] = new_ids
            elif mode == "remove":
                current = cfg.get("GamesPlayedWhileIdle", [])
                cfg["GamesPlayedWhileIdle"] = [x for x in current if x not in new_ids]
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

def main_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add(
        types.KeyboardButton("📊 Панель управления"),
        types.KeyboardButton("🔐 Код 2FA"),
        types.KeyboardButton("⏸ Пауза фарма"),
        types.KeyboardButton("▶️ Возобновить фарм"),
        types.KeyboardButton("➕ Добавить бота"),
        types.KeyboardButton("📦 Бэкап конфигов")
    )
    return kb

def dashboard_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("🔄 Статус ботов", callback_data="view_status"),
        types.InlineKeyboardButton("📈 Сводка", callback_data="view_summary"),
        types.InlineKeyboardButton("🎮 Выбрать игру", callback_data="select_target"),
        types.InlineKeyboardButton("🖥 Нагрузка сервера", callback_data="view_server"),
        types.InlineKeyboardButton("⚙️ Управление / Система", callback_data="view_sys")
    )
    return ikb

def target_bot_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(types.InlineKeyboardButton("👥 Все боты (ASF)", callback_data="target_ASF"))
    for name in get_bot_names():
        ikb.add(types.InlineKeyboardButton(f"🤖 {name}", callback_data=f"target_{name}"))
    ikb.add(types.InlineKeyboardButton("⬅️ Назад в панель", callback_data="view_status"))
    return ikb

def games_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("🔫 Ready or Not", callback_data="game_ron"),
        types.InlineKeyboardButton("🪝 Dead by Daylight", callback_data="game_dbd"),
        types.InlineKeyboardButton("⚔️ Dota 2", callback_data="game_dota"),
        types.InlineKeyboardButton("🌊 Subnautica", callback_data="game_subnautica"),
        types.InlineKeyboardButton("👻 Phasmophobia", callback_data="game_phasma"),
        types.InlineKeyboardButton("🔥 Крутить всё сразу", callback_data="game_all"),
        types.InlineKeyboardButton("🔍 Поиск по названию", callback_data="search_game"),
        types.InlineKeyboardButton("⏱ Стоп-таймер на игру", callback_data="set_game_goal"),
        types.InlineKeyboardButton("🛑 Остановить игру", callback_data="game_stop"),
        types.InlineKeyboardButton("🔄 Сменить аккаунт", callback_data="select_target"),
        types.InlineKeyboardButton("⬅️ В панель", callback_data="view_status")
    )
    return ikb


def sys_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("▶️ Старт / ⏹ Стоп бота", callback_data="bot_power_menu"),
        types.InlineKeyboardButton("👻 Невидимка / Сеть", callback_data="stealth_menu"),
        types.InlineKeyboardButton("🔄 Перезапустить ASF", callback_data="ask_restart"),
        types.InlineKeyboardButton("🖥 Ребут дедика", callback_data="ask_reboot"),
        types.InlineKeyboardButton("⬅️ Назад в панель", callback_data="view_status")
    )
    return ikb
def bot_power_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("▶️ Старт ВСЕХ", callback_data="pwr_start_ASF"),
        types.InlineKeyboardButton("⏹ Стоп ВСЕХ", callback_data="pwr_stop_ASF")
    )
    for name in get_bot_names():
        ikb.add(
            types.InlineKeyboardButton(f"▶️ {name}", callback_data=f"pwr_start_{name}"),
            types.InlineKeyboardButton(f"⏹ {name}", callback_data=f"pwr_stop_{name}")
        )
    ikb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="view_sys"))
    return ikb
def stealth_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("👻 Невидимка (ВСЕ)", callback_data="st_ASF_Invisible"),
        types.InlineKeyboardButton("🟢 В сети (ВСЕ)", callback_data="st_ASF_Online")
    )
    for name in get_bot_names():
        ikb.add(
            types.InlineKeyboardButton(f"👻 {name}", callback_data=f"st_{name}_Invisible"),
            types.InlineKeyboardButton(f"🟢 {name}", callback_data=f"st_{name}_Online")
        )
    ikb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="view_sys"))
    return ikb
def twofa_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("🔄 Новый код", callback_data="2fa_refresh"),
        types.InlineKeyboardButton("✅ Принять трейды", callback_data="2fa_ok")
    )
    return ikb
def confirm_keyboard(action_key):
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("✅ Да, выполнить", callback_data=f"confirm_{action_key}"),
        types.InlineKeyboardButton("❌ Отмена", callback_data="confirm_cancel")
    )
    return ikb
def cancel_wizard_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton("❌ Отмена"))
    return kb
def send_asf_command(cmd):
    try:
        r = requests.post(ASF_CMD_URL, headers={"Authentication": ASF_PASS}, json={"Command": cmd}, timeout=15)
        data = r.json()
        raw = data.get("Result") or data.get("Message") or str(data)
        return html.escape(raw.strip())
    except Exception as e:
        return f"Ошибка связи с ASF: {html.escape(str(e))}"
def search_steam_app(query):
    q = query.strip()
    if q.isdigit():
        return q, f"AppID {q}"
    try:
        host = "store.steampowered" + ".com"
        r = requests.get(f"https://{host}/api/storesearch/", params={"term": q, "l": "english", "cc": "KZ"}, timeout=10)
        items = r.json().get("items", [])
        if items:
            return str(items[0]["id"]), items[0]["name"]
    except Exception:
        pass
    return None, None
def format_bots_status():
    try:
        r = requests.get(ASF_BOT_URL, headers={"Authentication": ASF_PASS}, timeout=10)
        if r.status_code != 200:
            return "❌ " + b("ASF не отвечает") + " (ошибка API)"
        result = r.json().get("Result", {})
        if not result:
            return "⚠️ " + b("Боты не найдены") + " в конфигурации ASF."
        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        id_to_name = {v[1]: v[0] for v in GAMES.values() if v[1] != "0" and "," not in v[1]}
        lines = ["📊 " + b("Статус ботов ASF") + " " + it(f"({now_str})") + "\n"]
        for name, info in result.items():
            sname = html.escape(name)
            is_conn = info.get("IsConnectedAndLoggedOn", False)
            cf = info.get("CardsFarmer", {})
            now_farming = cf.get("NowFarming", False)
            games_to_farm = cf.get("GamesToFarm", [])
            cards_left = sum(g.get("CardsRemaining", 0) for g in games_to_farm) or cf.get("CardsRemaining", 0)
            current_games = cf.get("CurrentGamesFarming", [])
            if not is_conn:
                lines.append("🔴 " + b(sname) + " — Не в сети (оффлайн / ждёт код)")
                continue
            if now_farming and current_games:
                gnames = ", ".join(html.escape(g.get("GameName", str(g.get("AppID", "")))) for g in current_games)
                lines.append("🟢 " + b(sname) + " — В сети\n├ 🃏 Режим: " + b("Фарм карточек") + " (осталось: " + b(cards_left) + ")\n└ 🎮 Играет в: " + it(gnames))
            else:
                idle_games = info.get("BotConfig", {}).get("GamesPlayedWhileIdle", [])
                idle_str = ", ".join(f"{id_to_name.get(str(x), str(x))}" for x in idle_games) if idle_games else "нет"
                lines.append("🟢 " + b(sname) + " — В сети\n├ ⏳ Режим: " + b("Ожидание / Накрутка часов") + "\n└ 🎯 Игры простоя: " + c(html.escape(idle_str)))
        return "\n\n".join(lines)
    except Exception as e:
        return "🚨 " + b("Ошибка подключения к ASF:") + "\n" + c(html.escape(str(e)))
def get_server_stats():
    try:
        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        uptime = subprocess.check_output(["uptime", "-p"], text=True).strip()
        load = subprocess.check_output("cat /proc/loadavg | awk '{print $1, $2, $3}'", shell=True, text=True).strip()
        mem = subprocess.check_output("free -m | awk 'NR==2{printf \"%s / %s МБ (%.1f%%)\", $3, $2, $3*100/$2}'", shell=True, text=True).strip()
        disk = subprocess.check_output("df -h / | awk 'NR==2{printf \"%s / %s (%s)\", $3, $2, $5}'", shell=True, text=True).strip()
        return "🖥 " + b("Состояние сервера") + " " + it(f"({now_str})") + "\n\n⏱ " + b("Аптайм:") + " " + c(html.escape(uptime)) + "\n⚙️ " + b("CPU:") + " " + c(html.escape(load)) + "\n🧠 " + b("ОЗУ:") + " " + c(html.escape(mem)) + "\n💾 " + b("Диск:") + " " + c(html.escape(disk))
    except Exception as e:
        return "❌ Не удалось получить данные сервера: " + html.escape(str(e))
def build_daily_summary():
    try:
        with open(START_TIME_FILE, "r", encoding="utf-8") as f:
            start_ts = float(f.read().strip())
    except Exception:
        start_ts = time.time()
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    elapsed_hours = max(0.0, (time.time() - start_ts) / 3600.0)
    elapsed_days = elapsed_hours / 24.0
    goals = load_goals()
    timers_block = ""
    if goals:
        t_lines = [f"• {html.escape(g['bot'])}: {html.escape(g['title'])} (осталось {max(0.0, (g['end_ts'] - time.time()) / 3600.0):.1f} ч.)" for g in goals if "end_ts" in g]
        if t_lines:
            timers_block = "\n\n⏱ " + b("Активные таймеры:") + "\n" + "\n".join(t_lines)
    return "📈 " + b("Сводка работы") + " " + it(f"({now_str})") + "\n\n⏳ " + b("Общее время накрутки:") + f" {elapsed_hours:.1f} ч. (~{elapsed_days:.1f} дн.)" + timers_block + "\n\n" + format_bots_status()
def send_config_backup(chat_id):
    bot.send_chat_action(chat_id, "upload_document")
    try:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
        archive_base = f"/tmp/asf_config_backup_{timestamp}"
        zip_path = shutil.make_archive(archive_base, "zip", ASF_CONFIG_DIR)
        with open(zip_path, "rb") as f:
            bot.send_document(chat_id, f, caption="📦 " + b("Резервная копия конфигов ASF") + "\n🕒 Дата: " + c(timestamp))
        os.remove(zip_path)
    except Exception as e:
        bot.send_message(chat_id, "❌ Ошибка при создании бэкапа: " + c(html.escape(str(e))))
def get_master_steamid():
    try:
        for fname in os.listdir(ASF_CONFIG_DIR):
            if fname.endswith(".json") and fname != "ASF.json":
                with open(os.path.join(ASF_CONFIG_DIR, fname), "r", encoding="utf-8") as f:
                    data = json.load(f)
                for sid, lvl in data.get("SteamUserPermissions", {}).items():
                    if lvl == 3:
                        return sid
    except Exception:
        pass
    return None
def monitor_asf():
    bot_states = {}
    asf_alive = True
    last_report_date = None
    while True:
        time.sleep(60)
        now = datetime.datetime.now()
        try:
            goals = load_goals()
            if goals:
                active_goals, changed = [], False
                for g in goals:
                    if "end_ts" in g and time.time() >= g["end_ts"]:
                        b_name, a_id, g_title = g["bot"], str(g["app_id"]), g["title"]
                        update_idle_config(b_name, a_id, mode="remove")
                        send_asf_command(f"play {b_name} 0")
                        bot.send_message(OWNER_ID, "🏁 " + b("Таймер игры сработал!") + "\n👤 Аккаунт: " + c(html.escape(b_name)) + "\n🎮 Игра: " + b(html.escape(g_title)) + f" ({c(a_id)})\n🛑 Игра остановлена и убрана из Idle.")
                        changed = True
                    else:
                        active_goals.append(g)
                if changed:
                    save_goals(active_goals)
        except Exception:
            pass
        if now.hour == 21 and now.minute == 0 and last_report_date != now.date():
            last_report_date = now.date()
            try:
                bot.send_message(OWNER_ID, build_daily_summary(), reply_markup=dashboard_inline_keyboard())
            except Exception:
                pass
        if now.minute % 3 != 0:
            continue
        try:
            r = requests.get(ASF_BOT_URL, headers={"Authentication": ASF_PASS}, timeout=10)
            if r.status_code != 200:
                continue
            if not asf_alive:
                asf_alive = True
                bot.send_message(OWNER_ID, "✅ " + b("Связь с ASF восстановлена!"))
            result = r.json().get("Result", {})
            for name, info in result.items():
                is_connected = info.get("IsConnectedAndLoggedOn", False)
                cf = info.get("CardsFarmer", {})
                cards_left = sum(g.get("CardsRemaining", 0) for g in cf.get("GamesToFarm", [])) or cf.get("CardsRemaining", 0)
                now_farming = cf.get("NowFarming", False)
                prev = bot_states.get(name)
                if prev is not None:
                    if prev["connected"] and not is_connected:
                        bot.send_message(OWNER_ID, "⚠️ " + b(f"Бот [{html.escape(name)}] отключился от Steam!"))
                    elif not prev["connected"] and is_connected:
                        bot.send_message(OWNER_ID, "✅ " + b(f"Бот [{html.escape(name)}] снова в сети Steam."))
                    if (prev["farming"] or prev["cards"] > 0) and not now_farming and cards_left == 0 and is_connected:
                        bot.send_message(OWNER_ID, "🎉 " + b(f"Бот [{html.escape(name)}] закончил фармить карточки") + " и перешёл в режим накрутки часов!")
                bot_states[name] = {"connected": is_connected, "cards": cards_left, "farming": now_farming}
        except Exception:
            if asf_alive:
                asf_alive = False
                bot.send_message(OWNER_ID, "🚨 " + b("ASF не отвечает!") + " Возможно, служба перезапускается.")
def safe_edit(chat_id, message_id, text, reply_markup=None):
    try:
        bot.edit_message_text(text=text, chat_id=chat_id, message_id=message_id, reply_markup=reply_markup)
    except Exception:
        pass

@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    if call.from_user.id != OWNER_ID:
        return
    chat_id, msg_id, data = call.message.chat.id, call.message.message_id, call.data
    try:
        if data == "view_status":
            bot.answer_callback_query(call.id, "Обновляю статус...")
            safe_edit(chat_id, msg_id, format_bots_status(), dashboard_inline_keyboard())
        elif data == "view_summary":
            bot.answer_callback_query(call.id, "Считаю сводку...")
            safe_edit(chat_id, msg_id, build_daily_summary(), dashboard_inline_keyboard())
        elif data == "view_server":
            bot.answer_callback_query(call.id, "Проверяю сервер...")
            safe_edit(chat_id, msg_id, get_server_stats(), dashboard_inline_keyboard())
        elif data == "view_sys":
            bot.answer_callback_query(call.id)
            safe_edit(chat_id, msg_id, "⚙️ " + b("Системное меню:"), sys_inline_keyboard())
        elif data == "bot_power_menu":
            bot.answer_callback_query(call.id)
            safe_edit(chat_id, msg_id, "🔌 " + b("Управление ботами:"), bot_power_keyboard())
        elif data.startswith("pwr_"):
            _, act, target_b = data.split("_", 2)
            bot.answer_callback_query(call.id, f"{act} {target_b}...")
            res = send_asf_command(f"{act} {target_b}")
            safe_edit(chat_id, msg_id, "🔌 " + b(f"{act.upper()} [{html.escape(target_b)}]:") + "\n" + c(res), bot_power_keyboard())
        elif data == "stealth_menu":
            bot.answer_callback_query(call.id)
            safe_edit(chat_id, msg_id, "👻 " + b("Невидимка / Сеть:"), stealth_inline_keyboard())
        elif data.startswith("st_"):
            _, target_b, mode = data.split("_", 2)
            label = "Невидимка" if mode == "Invisible" else "В сети"
            bot.answer_callback_query(call.id, f"{target_b}: {label}")
            res = send_asf_command(f"status {target_b} {mode}")
            safe_edit(chat_id, msg_id, "👻 " + b(f"Статус [{html.escape(target_b)}] → {label}:") + "\n" + c(res), stealth_inline_keyboard())
        elif data == "ask_restart":
            bot.answer_callback_query(call.id)
            safe_edit(chat_id, msg_id, "⚠️ " + b("Точно перезапустить ASF?"), confirm_keyboard("restart"))
        elif data == "ask_reboot":
            bot.answer_callback_query(call.id)
            safe_edit(chat_id, msg_id, "🚨 " + b("Перезагрузить дедик (VPS)?"), confirm_keyboard("reboot_vps"))
        elif data == "select_target":
            bot.answer_callback_query(call.id)
            safe_edit(chat_id, msg_id, "👤 " + b("Выберите аккаунт:"), target_bot_keyboard())
        elif data.startswith("target_"):
            t_bot = data.replace("target_", "")
            TARGET_BOT[OWNER_ID] = t_bot
            bot.answer_callback_query(call.id, f"Выбрано: {t_bot}")
            safe_edit(chat_id, msg_id, "🎮 " + b("Выбор игры") + " для: " + c(html.escape(t_bot)), games_inline_keyboard())
        elif data == "search_game":
            bot.answer_callback_query(call.id)
            t_bot = TARGET_BOT.get(OWNER_ID, "ASF")
            USER_WIZARD[OWNER_ID] = {"mode": "game_search", "target": t_bot}
            bot.send_message(chat_id, "🔍 Напишите игры " + b("через запятую") + " (например: " + c("Rust, Portal 2") + "):", reply_markup=cancel_wizard_keyboard())
        elif data == "set_game_goal":
            bot.answer_callback_query(call.id)
            t_bot = TARGET_BOT.get(OWNER_ID, "ASF")
            USER_WIZARD[OWNER_ID] = {"mode": "game_goal", "step": "game", "target": t_bot}
            bot.send_message(chat_id, "⏱ Шаг 1/2: Напишите " + b("игру или AppID") + " для " + c(html.escape(t_bot)) + ":", reply_markup=cancel_wizard_keyboard())
        elif data.startswith("game_"):
            key = data.replace("game_", "")
            if key in GAMES:
                title, app_id = GAMES[key]
                t_bot = TARGET_BOT.get(OWNER_ID, "ASF")
                bot.answer_callback_query(call.id, f"Запускаю: {title}...")
                update_idle_config(t_bot, app_id, mode="set")
                res = send_asf_command(f"play {t_bot} {app_id}")
                safe_edit(chat_id, msg_id, "🎮 " + b(html.escape(title)) + " [" + c(html.escape(t_bot)) + "]\n" + c(res), games_inline_keyboard())
        elif data == "2fa_refresh":
            bot.answer_callback_query(call.id, "Получаю код...")
            res = send_asf_command("2fa ASF")
            safe_edit(chat_id, msg_id, "🔐 " + b("Коды Steam Guard:") + "\n" + c(res), twofa_inline_keyboard())
        elif data == "2fa_ok":
            bot.answer_callback_query(call.id, "Подтверждаю...")
            res = send_asf_command("2faok ASF")
            safe_edit(chat_id, msg_id, "✅ " + b("Подтверждение:") + "\n" + c(res), twofa_inline_keyboard())
        elif data.startswith("confirm_"):
            action = data.replace("confirm_", "")
            if action == "cancel":
                bot.answer_callback_query(call.id, "Отменено")
                safe_edit(chat_id, msg_id, "❌ " + b("Отменено."))
            elif action == "restart":
                bot.answer_callback_query(call.id, "Перезапуск...")
                res = send_asf_command("restart")
                safe_edit(chat_id, msg_id, "🔄 " + b("Перезапуск ASF:") + "\n" + c(res))
            elif action == "reboot_vps":
                bot.answer_callback_query(call.id, "Ребут...")
                safe_edit(chat_id, msg_id, "🖥 " + b("Дедик перезагружается..."))
                subprocess.Popen(["reboot"])
            elif action == "reset_timer":
                with open(START_TIME_FILE, "w", encoding="utf-8") as f:
                    f.write(str(time.time()))
                bot.answer_callback_query(call.id, "Сброшено")
                safe_edit(chat_id, msg_id, "⏱ " + b("Счётчик времени сброшен!"))
    except Exception as e:
        try:
            bot.answer_callback_query(call.id, "Ошибка")
        except Exception:
            pass
        bot.send_message(chat_id, "❌ " + b("Ошибка:") + "\n" + c(html.escape(str(e))))

def process_wizard(message):
    chat_id, text = message.chat.id, message.text.strip()
    if text == "❌ Отмена":
        USER_WIZARD.pop(OWNER_ID, None)
        bot.send_message(chat_id, "❌ Действие отменено.", reply_markup=main_keyboard())
        return
    state = USER_WIZARD[OWNER_ID]
    mode = state.get("mode", "add_bot")
    if mode == "game_goal":
        step = state.get("step")
        if step == "game":
            bot.send_chat_action(chat_id, "typing")
            aid, title = search_steam_app(text)
            if not aid:
                bot.send_message(chat_id, "❌ Игра не найдена. Введите точное название или цифровой AppID:")
                return
            state["app_id"], state["title"], state["step"] = aid, title, "hours"
            bot.send_message(chat_id, f"✅ Найдено: " + b(html.escape(title)) + f" ({c(aid)})\n\nШаг 2/2: Через сколько " + b("часов") + " остановить и убрать из Idle? (например: " + c("+33") + " или " + c("33") + "):")
            return
        elif step == "hours":
            raw_v = text.strip().replace(",", ".").lstrip("+")
            try:
                hrs = float(raw_v)
                if hrs <= 0:
                    raise ValueError()
            except ValueError:
                bot.send_message(chat_id, "⚠️ Введите число часов (например: " + c("+33") + " или " + c("33") + "):")
                return
            t_bot, aid, title = state.get("target", "ASF"), state["app_id"], state["title"]
            end_ts = time.time() + hrs * 3600.0
            goals = [g for g in load_goals() if not (g["bot"] == t_bot and str(g["app_id"]) == str(aid))]
            goals.append({"bot": t_bot, "app_id": aid, "title": title, "end_ts": end_ts})
            save_goals(goals)
            USER_WIZARD.pop(OWNER_ID, None)
            update_idle_config(t_bot, aid, mode="set")
            send_asf_command(f"play {t_bot} {aid}")
            end_dt = datetime.datetime.fromtimestamp(end_ts).strftime("%d.%m %H:%M")
            bot.send_message(chat_id, "⏱ " + b("Таймер установлен!") + "\n👤 Аккаунт: " + c(html.escape(t_bot)) + "\n🎮 Игра: " + b(html.escape(title)) + f" ({c(aid)})\n⏳ Остановка через: " + b(f"{hrs:g} ч.") + f" ({c(end_dt)})\n\nИгра запущена. По истечении времени я остановлю её и уберу из Idle.", reply_markup=main_keyboard())
            return
    if mode == "game_search":
        bot.send_chat_action(chat_id, "typing")
        t_bot = state.get("target", "ASF")
        queries = [q.strip() for q in text.split(",") if q.strip()]
        found_ids, found_names, not_found = [], [], []
        for q in queries[:32]:
            aid, title = search_steam_app(q)
            if aid:
                found_ids.append(aid)
                found_names.append(f"• {html.escape(title)} ({c(aid)})")
            else:
                not_found.append(html.escape(q))
        USER_WIZARD.pop(OWNER_ID, None)
        if not found_ids:
            bot.send_message(chat_id, "❌ Ни одной игры не найдено. Попробуйте написать название точнее или указать AppID.", reply_markup=main_keyboard())
            return
        ids_csv = ",".join(found_ids)
        update_idle_config(t_bot, ids_csv, mode="set")
        res = send_asf_command(f"play {t_bot} {ids_csv}")
        msg = "🎮 " + b("Запущено и сохранено в Idle для ") + c(html.escape(t_bot)) + ":\n" + "\n".join(found_names)
        if not_found:
            msg += "\n\n⚠️ Не найдены: " + ", ".join(not_found)
        msg += "\n\n" + c(res)
        bot.send_message(chat_id, msg, reply_markup=main_keyboard())
        return
    step = state["step"]
    if step == "name":
        clean_name = "".join(ch for ch in text if ch.isalnum() or ch in "_-")
        if not clean_name or clean_name.upper() == "ASF":
            bot.send_message(chat_id, "⚠️ Недопустимое имя. Используйте только латинские буквы, цифры и _ (например: " + c("twink1") + "):")
            return
        if os.path.exists(os.path.join(ASF_CONFIG_DIR, f"{clean_name}.json")):
            bot.send_message(chat_id, "⚠️ Бот с таким именем уже существует. Введите другое имя:")
            return
        state["name"], state["step"] = clean_name, "login"
        bot.send_message(chat_id, "👤 Шаг 2/4: Введите " + b("логин Steam") + ":")
    elif step == "login":
        state["login"], state["step"] = text, "password"
        bot.send_message(chat_id, "🔑 Шаг 3/4: Введите " + b("пароль Steam") + ":")
    elif step == "password":
        state["password"], state["step"] = text, "proxy"
        try:
            bot.delete_message(chat_id, message.message_id)
        except Exception:
            pass
        bot.send_message(chat_id, "🌐 Шаг 4/4: Отправьте " + b("прокси") + " (формат " + c("http://user:pass@ip:port") + " или " + c("socks5://...") + ")\nИли отправьте " + c("-") + " если прокси не нужен:")
    elif step == "proxy":
        proxy = "" if text == "-" else text
        bname = state["name"]
        cfg = {"Enabled": True, "SteamLogin": state["login"], "SteamPassword": state["password"], "UseLoginKeys": True, "TradingPreferences": 1}
        if proxy:
            cfg["WebProxy"] = proxy
        master_id = get_master_steamid()
        if master_id:
            cfg["SteamUserPermissions"] = {master_id: 3}
        with open(os.path.join(ASF_CONFIG_DIR, f"{bname}.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        USER_WIZARD.pop(OWNER_ID, None)
        bot.send_message(chat_id, "✅ " + b(f"Бот [{bname}] создан!") + "\n\nASF подхватит его через 3–5 секунд.\nДля ввода кода Steam Guard используйте:\n" + c(f"input {bname} TwoFactorAuthentication КОД") + "\nили (если код с почты):\n" + c(f"input {bname} SteamGuard КОД"), reply_markup=main_keyboard())
@bot.message_handler(func=lambda m: True)
def handle_message(message):
    if message.from_user.id != OWNER_ID:
        return
    if OWNER_ID in USER_WIZARD:
        process_wizard(message)
        return
    text = message.text.strip()
    if text == "📊 Панель управления":
        bot.send_chat_action(message.chat.id, "typing")
        bot.send_message(message.chat.id, format_bots_status(), reply_markup=dashboard_inline_keyboard())
    elif text == "➕ Добавить бота":
        USER_WIZARD[OWNER_ID] = {"mode": "add_bot", "step": "name"}
        bot.send_message(message.chat.id, "🆕 " + b("Добавление нового бота в ASF") + "\n\n📝 Шаг 1/4: Придумайте имя файла бота на латинице (например: " + c("twink1") + "):", reply_markup=cancel_wizard_keyboard())
    elif text == "🔐 Код 2FA":
        bot.send_chat_action(message.chat.id, "typing")
        res = send_asf_command("2fa ASF")
        bot.send_message(message.chat.id, "🔐 " + b("Коды Steam Guard:") + "\n" + c(res), reply_markup=twofa_inline_keyboard())
    elif text == "📦 Бэкап конфигов":
        send_config_backup(message.chat.id)
    else:
        bot.send_chat_action(message.chat.id, "typing")
        cmd = QUICK_COMMANDS.get(text, text.lstrip("!/"))
        reply = send_asf_command(cmd)
        bot.reply_to(message, c(reply[:3900]), reply_markup=main_keyboard())
try:
    bot.set_my_commands([
        types.BotCommand("start", "Главное меню и панель управления"),
        types.BotCommand("summary", "Сводка работы и активные таймеры"),
        types.BotCommand("backup", "Скачать бэкап конфигов ASF"),
        types.BotCommand("clear_timers", "Удалить все таймеры игр"),
        types.BotCommand("reset_timer", "Сбросить общий счётчик времени")
    ])
except Exception:
    pass
threading.Thread(target=monitor_asf, daemon=True).start()
while True:
    try:
        bot.infinity_polling(timeout=30, long_polling_timeout=30)
    except Exception:
        time.sleep(5)
