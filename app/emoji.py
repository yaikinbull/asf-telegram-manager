"""Presentation layer for the PULSE • Motion Telegram custom emoji set."""

import json
import re
from copy import deepcopy
from pathlib import Path

from telebot.apihelper import ApiTelegramException
from telebot.types import InlineKeyboardButton

from app import config

_IDS = json.loads((Path(__file__).parent / "assets" / "emoji.json").read_text(encoding="utf-8"))
_ICONS = {key.rstrip("\ufe0f"): (key, value) for key, value in _IDS.items()}
for alias, original in {"♻": "🔄", "🛑": "⏹", "🚨": "⚠", "🆕": "➕", "✓": "✅"}.items():
    _ICONS[alias] = _ICONS[original]

# Only decorate UI markers, leaving formatted names and copyable codes intact.
_MARKER = re.compile(r"(^|[├└] |·\s+)([" + re.escape("".join(_ICONS)) + r"])\ufe0f?(?=\s|$)", re.M)
_LITERAL = re.compile(r"(<(?:code|pre)>.*?</(?:code|pre)>)", re.S)


def decorate(text):
    def tag(match):
        glyph, ident = _ICONS[match[2]]
        return f'{match[1]}<tg-emoji emoji-id="{ident}">{glyph}</tg-emoji>'

    parts = _LITERAL.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = _MARKER.sub(tag, parts[i])
    return "".join(parts)


class _IconButton(InlineKeyboardButton):
    # Older pyTelegramBotAPI releases silently discard icon_custom_emoji_id.
    def to_dict(self):
        return dict(super().to_dict(), icon_custom_emoji_id=self.icon_custom_emoji_id)


def keyboard(markup):
    if not markup:
        return None
    result = deepcopy(markup)
    for row in result.keyboard:
        for i, button in enumerate(row):
            glyph, _, label = button.text.partition(" ")
            if button.text == "Вперёд ➡️":
                glyph, label = "➡", "Вперёд"
            icon = _ICONS.get(glyph.rstrip("\ufe0f"))
            if not icon or not label.strip() or not button.callback_data:
                continue
            item = _IconButton(label, callback_data=button.callback_data)
            item.icon_custom_emoji_id = icon[1]
            row[i] = item
    return result


def deliver(send, text, markup=None):
    """Retry only explicit Telegram rejections, never ambiguous network failures."""
    if config.PULSE_EMOJI:
        try:
            return send(decorate(text), keyboard(markup))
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
                    "document_invalid",
                )
            ):
                raise
    return send(text, markup)
