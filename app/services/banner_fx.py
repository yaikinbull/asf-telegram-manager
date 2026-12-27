"""Looping particle layers for Telegram animations, using a single shared palette."""

import math
import sqlite3
import time
from contextlib import suppress
from app.database import db
import random
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from threading import BoundedSemaphore

try:
    from PIL import Image, ImageDraw, ImageChops
except ImportError:
    Image = None

MODES = {"off": "Выкл", "snow": "Снег", "sparks": "Искры"}
_slot = BoundedSemaphore(1)
TIMING = {"snow": (150, 40), "sparks": (48, 80)}


def rejected_media(exc):
    """Only explicit media errors justify a new upload. Never retry a timeout."""
    return exc.error_code == 400 and any(
        word in exc.description.lower()
        for word in (
            "wrong file",
            "invalid file",
            "file_id_invalid",
            "file reference",
            "file_reference",
            "file is too big",
            "file must be non-empty",
            "photo_invalid",
            "photo_ext",
            "animation_invalid",
            "image_process",
            "media_empty",
            "media_invalid",
            "failed to get http url content",
        )
    )


def missing_panel(exc):
    return exc.error_code == 400 and any(
        word in exc.description.lower()
        for word in (
            "message to edit not found",
            "message can't be edited",
            "message_id_invalid",
            "no media in the message",
            "no text in the message",
            "no caption in the message",
            "message is not a media message",
        )
    )


class Animation(bytes):
    name = "pulse.gif"


def _particles(snow, dense):
    rng = random.Random(731)
    for _ in range((78 if dense else 36) if snow else (41 if dense else 19)):
        depth = rng.random()
        yield rng.random(), rng.random(), depth, rng.uniform(0, math.tau)


def _frame(base, particles, snow, t):
    image = base.copy()
    d = ImageDraw.Draw(image)
    w, h = image.size
    for x, y, depth, phase in particles:
        near = depth > 0.84
        if snow:
            # A single traversal with periodic wind and velocity, including at the seam.
            angle = math.tau * t + phase
            cy = (y + t + 0.024 * math.sin(angle)) % 1
            cx = (x + (0.009 + 0.012 * depth) * math.sin(angle) + 0.04 * cy) % 1
        else:
            cy = (y - t) % 1
            cx = (x + 0.19 * (1 - cy) + 0.012 * math.sin(math.tau * t + phase)) % 1
        fade = min(1, cy * 10, (1 - cy) * 10)
        glow = 0.55 + 0.45 * math.sin(math.tau * 2 * t + phase)
        color = int((2 + depth * 3 + glow * 2) * fade)
        if not color:
            continue
        px, py = int(cx * w), int(cy * h)
        if snow:
            r = 2 if near else int(depth > 0.35)
            if r:
                d.ellipse((px - r, py - r, px + r, py + r), fill=248 + color)
            else:
                d.point((px, py), fill=248 + color)
        else:
            length = int(4 + depth * 12)
            for k in range(length):
                d.point((px - k // 2, py + k), fill=248 + max(1, int(color * (1 - k / length))))
            d.line((px - 1, py, px + 1, py), fill=248 + color)
    return image


@lru_cache(maxsize=12)
def _encode(data, mode, dense):
    with Image.open(BytesIO(data), formats=["JPEG"]) as pic:
        if max(pic.size) > 2048:
            return None
        pic.thumbnail((768, 360))
        base = pic.convert("RGB").quantize(248, method=Image.Quantize.FASTOCTREE)
    snow = mode == "snow"
    frames_count, delay = TIMING[mode]
    palette = base.getpalette()[:744]
    palette.extend([0] * (744 - len(palette)))
    target = (238, 250, 255) if snow else (195, 255, 78)
    for i in range(8):
        palette.extend(int(c * (0.19 + 0.115 * i)) for c in target)
    base.putpalette(palette)
    particles = list(_particles(snow, dense))

    def deltas():
        previous = None
        for i in range(frames_count):
            current = _frame(base, particles, snow, i / frames_count)
            if previous is None:
                yield current
            else:
                changed = ImageChops.difference(previous, current).point(
                    [0] + [255] * 255, mode="L"
                )
                delta = Image.new("P", base.size, 248)
                delta.putpalette(palette)
                delta.paste(current, (0, 0), changed)
                yield delta
            previous = current

    frames = deltas()
    out = BytesIO()
    next(frames).save(
        out,
        "GIF",
        save_all=True,
        append_images=frames,
        loop=0,
        duration=delay,
        optimize=False,
        disposal=1,
        transparency=248,
    )
    return Animation(out.getvalue())


def animate(source, mode, dense):
    if Image is None or mode not in ("snow", "sparks") or not _slot.acquire(blocking=False):
        return None
    try:
        data = source if isinstance(source, bytes) else source.read_bytes()
        return _encode(data, mode, dense)
    except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
        return None
    finally:
        _slot.release()


class MenuMedia:
    """Persist only reusable Telegram file IDs, scoped to a bot and exact rendering."""

    def __init__(self, bot, source, mode="photo", dense=0):
        self.source = source
        self.media = None
        self.cached = False
        self.options = (mode, dense)
        self.key = None
        if mode not in ("photo", "snow", "sparks") or not source:
            return
        try:
            self.data = source if isinstance(source, bytes) else source.read_bytes()
        except OSError:
            return
        token = getattr(bot, "token", None)
        owner = token.partition(":")[0] if isinstance(token, str) else None
        if owner and owner.isdecimal():
            self.key = f"v1:{owner}:{mode}:{int(dense)}:{sha256(self.data).hexdigest()}"
            with suppress(sqlite3.Error), db.connection() as conn:
                row = conn.execute(
                    "SELECT file_id FROM media_cache WHERE cache_key=?", (self.key,)
                ).fetchone()
                if row:
                    self.media = row[0]
                    self.cached = True
                    return
        self.build()

    def build(self):
        self.media = (
            self.source if self.options[0] == "photo" else animate(self.data, *self.options)
        )

    def refresh(self):
        if self.key:
            with suppress(sqlite3.Error), db.connection() as conn:
                conn.execute(
                    "DELETE FROM media_cache WHERE cache_key=? AND file_id=?",
                    (self.key, self.media),
                )
        self.cached = False
        self.build()

    def remember(self, message):
        if not self.key or self.cached:
            return
        photos = getattr(message, "photo", None)
        media = (
            photos[-1]
            if self.options[0] == "photo" and isinstance(photos, (list, tuple)) and photos
            else getattr(message, "animation", None)
        )
        ident = getattr(media, "file_id", None)
        if isinstance(ident, str) and ident:
            with suppress(sqlite3.Error), db.connection() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO media_cache VALUES(?,?,?)",
                    (self.key, ident, time.time_ns()),
                )
                conn.execute(
                    "DELETE FROM media_cache WHERE cache_key IN (SELECT cache_key FROM media_cache ORDER BY created DESC LIMIT -1 OFFSET 256)"
                )


class MenuAnimation(MenuMedia):
    pass
