"""Optional Steam data. Never forward the Web API key to the avatar CDN."""

from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
import json
import re
import time
from functools import lru_cache

import requests

from app import config


def steam_id(info):
    value = str(info.get("s_SteamID") or info.get("SteamID") or "")
    return value if re.fullmatch(r"765[0-9]{14}", value) else ""


def _api(path, **params):
    if not config.STEAM_WEB_API_KEY:
        return {}
    try:
        response = requests.get(
            "https://api.steampowered.com/" + path,
            params={"key": config.STEAM_WEB_API_KEY, **params},
            timeout=(2, 3),
            allow_redirects=False,
        )
        if response.status_code == 200:
            result = response.json().get("response")
            if isinstance(result, dict):
                return result
    except (requests.RequestException, ValueError, AttributeError):
        pass
    return {}


def hours(sid, aid):
    if not sid or not config.STEAM_WEB_API_KEY:
        return None
    result = _api(
        "IPlayerService/GetOwnedGames/v1/",
        input_json=json.dumps(
            {"steamid": sid, "include_played_free_games": True, "appids_filter": [int(aid)]}
        ),
    )
    if not isinstance(result.get("games"), list):
        return None
    for game in result["games"]:
        if isinstance(game, dict) and str(game.get("appid")) == aid:
            minutes = game.get("playtime_forever")
            if type(minutes) is int and 0 <= minutes < 60000000:
                return minutes / 60
    return None


@lru_cache(maxsize=256)
def _profile(sid, period):
    players = _api("ISteamUser/GetPlayerSummaries/v2/", steamids=sid).get("players")
    if not isinstance(players, list) or not players or not isinstance(players[0], dict):
        return {}, None
    level = _api("IPlayerService/GetSteamLevel/v1/", steamid=sid).get("player_level")
    return players[0], level if type(level) is int and level >= 0 else None


@lru_cache(maxsize=96)
def _avatar(digest, period):
    if not re.fullmatch("[a-fA-F0-9]{40}", digest) or digest == "0" * 40:
        return None
    try:
        with requests.get(
            f"https://avatars.steamstatic.com/{digest}_full.jpg",
            stream=True,
            timeout=(2, 3),
            allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                return None
            body = bytearray()
            for chunk in response.iter_content(16384):
                body.extend(chunk)
                if len(body) > 262144:
                    return None
            if body.startswith(b"\xff\xd8\xff"):
                return bytes(body)
    except (requests.RequestException, OSError, TypeError):
        pass
    return None


def profile(info, name):
    sid = steam_id(info)
    now = time.monotonic()
    player, level = (
        _profile(sid, int(now // 60)) if sid and config.STEAM_WEB_API_KEY else ({}, None)
    )
    digest = str(player.get("avatarhash") or info.get("AvatarHash") or "")
    return (
        str(player.get("personaname") or info.get("Nickname") or name)[:100],
        level,
        _avatar(digest, int(now // 300)),
        str(player.get("gameextrainfo") or "")[:100],
        str(player.get("gameid") or ""),
    )


# Bounded background requests populate existing LRU caches even after the UI timeout.


_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="steam")
_slots = BoundedSemaphore(4)


def background(fn, args, fallback):
    if not _slots.acquire(blocking=False):
        return fallback
    try:
        future = _pool.submit(fn, *args)
    except RuntimeError:
        _slots.release()
        return fallback
    future.add_done_callback(lambda _: _slots.release())
    try:
        return future.result(timeout=0.18)
    except Exception:
        return fallback
