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
    if q.isascii() and q.isdigit():
        if len(q) > 10 or not 0 < int(q) <= 4294967295:
            return None, None
        return str(int(q)), f"AppID {int(q)}"
    try:
        return _lookup(q.casefold())
    except (
        requests.RequestException,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
    ):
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
    aid = int(item["id"])
    if not 0 < aid <= 4294967295:
        raise ValueError("Invalid AppID")
    return str(aid), str(item["name"])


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


def cover(app_id):
    """Only request Steam's public JPEG for a single valid AppID."""
    import time

    if not (
        app_id.isascii()
        and app_id.isdigit()
        and len(app_id) <= 10
        and 0 < int(app_id) <= 4294967295
    ):
        return None
    return _header(app_id, int(time.monotonic() // 300))


@lru_cache(maxsize=48)
def _header(app_id, period):
    url = f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{app_id}/header.jpg"
    try:
        response = requests.get(url, timeout=(2, 3), stream=True, allow_redirects=False)
        try:
            if (
                response.status_code != 200
                or response.headers.get("Content-Type", "").lower() != "image/jpeg"
            ):
                return None
            data = response.raw.read(512 * 1024 + 1)
            if (
                len(data) <= 512 * 1024
                and data.startswith(b"\xff\xd8\xff")
                and data.endswith(b"\xff\xd9")
            ):
                return data
        finally:
            response.close()
    except (
        requests.RequestException,
        OSError,
        requests.packages.urllib3.exceptions.HTTPError,
    ):
        return None
