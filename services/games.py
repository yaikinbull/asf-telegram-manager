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
    if q.isdigit():
        return q, f"AppID {q}"
    try:
        host = "store.steampowered" + ".com"
        r = requests.get(
            f"https://{host}/api/storesearch/",
            params={"term": q, "l": "english", "cc": "KZ"},
            timeout=10,
        )
        items = r.json().get("items", [])
        if items:
            return str(items[0]["id"]), items[0]["name"]
    except Exception:
        pass
    return None, None
