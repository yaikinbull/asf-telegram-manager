"""Presentation layer for the PULSE • Motion 2 Telegram custom emoji set."""

import json
import re
from copy import deepcopy
from pathlib import Path

from telebot.apihelper import ApiTelegramException
from telebot.types import InlineKeyboardButton

from app import config
from app.database import db

_IDS = json.loads((Path(__file__).parent / "assets" / "emoji.json").read_text(encoding="utf-8"))
_LIME = json.loads(
    (Path(__file__).parent / "assets" / "emoji_lime.json").read_text(encoding="utf-8")
)
_ICONS = {key.rstrip("\ufe0f"): (key, value) for key, value in _IDS.items()}
for alias, original in {"♻": "🔄", "🛑": "⏹", "🚨": "⚠", "🆕": "➕", "✓": "✅"}.items():
    _ICONS[alias] = _ICONS[original]

# Only decorate UI markers, leaving formatted names and copyable codes intact.
_MARKER = re.compile(r"(^|[├└] |·\s+)([" + re.escape("".join(_ICONS)) + r"])\ufe0f?(?=\s|$)", re.M)
_LITERAL = re.compile(r"(<(?:code|pre)>.*?</(?:code|pre)>)", re.S)


def decorate(text, ids=_IDS):
    def tag(match):
        glyph, _ = _ICONS[match[2]]
        ident = ids[glyph]
        return f'{match[1]}<tg-emoji emoji-id="{ident}">{glyph}</tg-emoji>'

    parts = _LITERAL.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = _MARKER.sub(tag, parts[i])
    return "".join(parts)


class _PanelButton(InlineKeyboardButton):
    # Older pyTelegramBotAPI releases silently discard both presentation fields.
    def to_dict(self):
        data = super().to_dict()
        if self.icon_custom_emoji_id:
            data["icon_custom_emoji_id"] = self.icon_custom_emoji_id
        if self.style:
            data["style"] = self.style
        return data


def _style(button):
    action = button.callback_data
    if action.startswith(("demo:join:", "demo:post:")):
        return "success"
    if action.startswith(("demo:withdraw:", "demo:delete_ticket:")):
        return "danger"
    if action in ("demo:accounts", "demo:games", "demo:tariffs"):
        return "primary"
    if action == "demo:home" and button.text.startswith("🔄"):
        return "success"
    if (
        getattr(button, "danger", False)
        or action in {"ask_restart", "ask_reboot", "game_stop", "clear", "pwr_stop_ASF"}
        or action.startswith(("account:stop:", "account:disable:", "planstop:", "favdel:"))
    ):
        return "danger"
    if action.startswith("confirm_") and action != "confirm_cancel":
        return "success"
    if action in {
        "setup:done",
        "favadd",
        "pwr_start_ASF",
        "resume_all",
        "add",
        "set_game_goal",
    } or action.startswith(("account:start:", "account:enable:", "account:resume:")):
        return "success"
    if action.startswith(("notify:", "setup:")) and button.text.startswith("✅ "):
        return "success"
    if action.startswith(
        ("filter:", "sessions:", "emoji:", "fx:", "profile:", "palette:", "demo:theme:")
    ) and button.text.startswith("✓ "):
        return "primary"
    if action == "home" and button.text.startswith("🔄"):
        return "success"
    if action in {"view_status", "games", "search_game", "toggle_colors"} or action.startswith(
        "search:"
    ):
        return "primary"
    return None


_MOTION = json.loads(
    (Path(__file__).parent / "assets" / "motion_buttons.json").read_text(encoding="utf-8")
)
_ACTIONS = {
    "group": "groups",
    "new": "➕",
    "edit": "📝",
    "pause": "⏸",
    "resume": "▶",
    "cancel": "⏹",
}


_PACKS = {
    name: json.loads(
        (Path(__file__).parent / "assets" / f"emoji_{name}.json").read_text(encoding="utf-8")
    )
    for name in ("ice", "amber", "iris")
}


def pack_link(theme, english=False):
    if not config.PULSE_EMOJI:
        return ""
    pack = "Motion2" if theme == "lime" else theme.title()
    text = "Add emoji pack" if english else "Добавить набор эмодзи"
    return f'\n<a href="https://t.me/addemoji/Pulse{pack}_by_yaikigay">{text}</a>'


def motion_button(action, ids=_IDS):
    extras = _MOTION if ids is _IDS else ids
    parts = action.split(":")
    if parts[0] == "tools" and len(parts) > 1:
        key = _ACTIONS.get(parts[1], parts[1])
        icon = _ICONS.get(key)
        return ids[icon[0]] if icon else extras.get(key)
    if parts[0] == "fx" and parts[-1] in ("snow", "sparks"):
        return extras[parts[-1]]


def keyboard(markup, ids=_IDS, colors=True):
    if not markup:
        return None
    result = deepcopy(markup)
    for row in result.keyboard:
        for i, button in enumerate(row):
            if not button.callback_data:
                continue
            style = _style(button) if colors else None
            glyph, _, label = button.text.partition(" ")
            if button.text == "Вперёд ➡️":
                glyph, label = "➡", "Вперёд"
            icon = _ICONS.get(glyph.rstrip("\ufe0f"))
            ident = ids[icon[0]] if ids and icon and label.strip() else None
            if ids is not None and ids is not _LIME:
                custom = motion_button(button.callback_data, ids)
                if custom:
                    ident = custom
                    label = button.text
                    if label.startswith("➕ "):
                        label = label[2:]
            if not ident and not style:
                continue
            item = _PanelButton(label if ident else button.text, callback_data=button.callback_data)
            item.icon_custom_emoji_id = ident
            item.style = style
            row[i] = item
    return result


def deliver(send, text, markup=None, *, uid=None, theme="lime"):
    """Retry explicit presentation rejections only. A timeout may already have sent the message."""
    colors, mode = (
        db.appearance(uid) if uid is not None else (True, "motion" if theme == "lime" else theme)
    )
    ids = {"motion": _IDS, "lime": _LIME, **_PACKS}.get(mode) if config.PULSE_EMOJI else None
    if ids or (colors and markup):
        try:
            return send(decorate(text, ids) if ids else text, keyboard(markup, ids, colors))
        except ApiTelegramException as exc:
            detail = exc.description.lower()
            if exc.error_code != 400 or not any(
                word in detail
                for word in (
                    "emoji",
                    "premium",
                    "parse entities",
                    "entity_bounds_invalid",
                    "button_type_invalid",
                    "button_style",
                    "button style",
                    "document_invalid",
                )
            ):
                raise
    return send(text, markup)
