from functools import lru_cache

import requests

GAMES = {
    "ron": ("Ready or Not", "1144200"),
    "dbd": ("Dead by Daylight", "381210"),
    "dota": ("Dota 2", "570"),
    "subnautica": ("Subnautica", "264710"),
    "phasma": ("Phasmophobia", "739630"),
    "all": ("Все 5 игр сразу", "1144200,381210,570,264710,739630"),
    "stop": ("Остановка игры", "0"),
}


def search_steam_app(query):
    q = query.strip()
    if q.isascii() and q.isdigit() and len(q) <= 10:
        return q, f"AppID {q}"
    try:
        return _lookup(q.casefold())
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None, None


@lru_cache(maxsize=512)
def _lookup(query):
    response = requests.get(
        "https://store.steampowered.com/api/storesearch/",
        params={"term": query, "l": "english", "cc": "KZ"},
        timeout=10,
    )
    response.raise_for_status()
    item = response.json()["items"][0]
    return str(int(item["id"])), str(item["name"])


@lru_cache(maxsize=256)
def app_title(app_id):
    """Look up one unknown title only when its account card is opened."""
    response = requests.get(
        "https://store.steampowered.com/api/appdetails",
        params={"appids": app_id, "filters": "basic"},
        timeout=2,
    )
    response.raise_for_status()
    return str(response.json()[app_id]["data"]["name"])
