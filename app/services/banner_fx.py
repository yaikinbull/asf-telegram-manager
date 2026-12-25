"""Looping particle layers for Telegram animations, using a single shared palette."""

import math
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


class _Upload:
    """Only keep Telegram's reusable identifier, never the source or caption."""

    file_id = None


@lru_cache(maxsize=128)
def _upload(bot, digest, mode, dense):
    return _Upload()


class MenuAnimation:
    def __init__(self, bot, source, mode, dense):
        self.media = None
        self.cached = False
        if mode not in ("snow", "sparks"):
            return
        try:
            self.data = source if isinstance(source, bytes) else source.read_bytes()
        except OSError:
            return
        self.options = mode, dense
        self.upload = _upload(bot, sha256(self.data).digest(), mode, dense)
        self.media = self.upload.file_id
        self.cached = bool(self.media)
        if not self.cached:
            self.media = animate(self.data, *self.options)

    def refresh(self):
        self.upload.file_id = None
        self.cached = False
        self.media = animate(self.data, *self.options)

    def remember(self, message):
        file_id = getattr(getattr(message, "animation", None), "file_id", None)
        if isinstance(file_id, str) and file_id:
            self.upload.file_id = file_id
