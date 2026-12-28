def b(s):
    return "\x3cb\x3e" + str(s) + "\x3c/b\x3e"


def c(s):
    return "\x3ccode\x3e" + str(s) + "\x3c/code\x3e"


def it(s):
    return "\x3ci\x3e" + str(s) + "\x3c/i\x3e"


def escaped(value, limit):
    """Truncate plain text before escaping. Budget includes HTML entities."""
    import html

    text = str(value)
    if len(html.escape(text[: limit + 1])) <= limit:
        return html.escape(text)
    parts = []
    remaining = limit - 1
    for char in text:
        encoded = html.escape(char)
        if len(encoded) > remaining:
            break
        parts.append(encoded)
        remaining -= len(encoded)
    return "".join(parts) + "…"


def timer_remaining(goal):
    import time

    label = (
        "ожидает очистки Idle"
        if goal.get("waiting")
        else f"осталось {max(0, goal['end_ts'] - time.time()) / 3600:.1f} ч."
    )
    if goal["bot"] == "ASF" and goal.get("targets"):
        label += f" · аккаунтов {len(goal['targets'])}"
    return label
