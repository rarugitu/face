"""Made-up places and people, photographed several times. For tests of photos that look alike (G1).

Every place is painted in layers. Near ones move more than far ones when the camera moves, as in
real photos, and people move by themselves. The same number always gives the same place. Run as a
program, this measures `alike.py` with all of them, see `measure`.
"""

import argparse
import io
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from functools import lru_cache

import cv2
import numpy as np
import scenes
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from face import alike, photos

type Floats = NDArray[np.float32]
type Painter = Callable[[np.random.Generator], list["Layer"]]
type Colour = tuple[int, ...]

WIDTH, HEIGHT = 1280, 960  # of a shot
EDGE = 240  # how much more of a place there is on each side
WHOLE = (WIDTH + 2 * EDGE, HEIGHT + 2 * EDGE)
GROUND = 620 + EDGE  # where the ground begins


@dataclass(frozen=True)
class Layer:
    picture: Image.Image  # with transparent parts, as large as WHOLE
    nearness: float  # how much it moves with the camera: 0 is the sky


@dataclass(frozen=True)
class Shot:
    """One photo of a place."""

    kind: str
    number: int
    people: int = 0  # another number shows other people
    right: float = 0  # of the camera, as a part of the width
    down: float = 0
    turn: float = 0  # in degrees
    zoom: float = 1
    light: tuple[float, float, float] = (1, 1, 1)
    contrast: float = 1
    weather: int = 0  # another number gives other clouds and shadows
    steps: tuple[float, ...] = (0,) * 8  # how far each person has moved, as a part of the width
    noise: int = 1


def spots(random: np.random.Generator, *layers: tuple[int, float]) -> Floats:
    """Like `scenes.noise`, in the size of a place."""
    total = np.zeros((WHOLE[1], WHOLE[0], 3), np.float32)
    for size, strength in layers:
        small = random.normal(0, strength, (WHOLE[1] // size + 2, WHOLE[0] // size + 2, 3))
        total += cv2.resize(small.astype(np.float32), WHOLE, interpolation=cv2.INTER_CUBIC)
    return total


def painted(values: Floats, mask: Image.Image | None = None) -> Image.Image:
    image = Image.fromarray(values.clip(0, 255).astype(np.uint8))
    image.putalpha(mask or Image.new("L", image.size, 255))
    return image


def one_of_many(random: np.random.Generator, low: int = 30, high: int = 220) -> Colour:
    return tuple(int(value) for value in random.integers(low, high, 3))


def sky(random: np.random.Generator) -> Layer:
    down = np.linspace(float(random.uniform(90, 200)), 225, WHOLE[1], dtype=np.float32)
    blue = np.array([random.uniform(0.6, 1), 0.9, 1.1], np.float32)
    return Layer(painted(down[:, None, None] * blue + spots(random, (300, 22), (90, 9))), 0)


def ground(random: np.random.Generator, colour: Colour, rough: float = 14) -> Layer:
    mask = Image.new("L", WHOLE, 0)
    ImageDraw.Draw(mask).rectangle((0, GROUND, *WHOLE), fill=255)
    values = np.array(colour, np.float32) + spots(random, (200, 10), (24, rough), (6, rough))
    return Layer(painted(values, mask), 0.9)


def hills(random: np.random.Generator, top: int, colour: Colour, nearness: float) -> Layer:
    x = np.arange(0, WHOLE[0], 12)
    waves = [
        size * np.sin(x / size / random.uniform(1.5, 4) + random.uniform(0, 6))
        for size in (120, 50, 18)
    ]
    line = top + np.sum(waves, axis=0)
    mask = Image.new("L", WHOLE, 0)
    outline = list(zip(x.tolist(), line.tolist(), strict=True))
    ImageDraw.Draw(mask).polygon([(0, WHOLE[1]), *outline, WHOLE], fill=255)
    values = np.array(colour, np.float32) + spots(random, (150, 16), (30, 14), (8, 10))
    return Layer(painted(values, mask), nearness)


def houses(random: np.random.Generator) -> Layer:
    image = Image.new("RGBA", WHOLE)
    draw, x = ImageDraw.Draw(image), -40
    while x < WHOLE[0]:
        width, top = int(random.integers(150, 380)), int(random.integers(200, 560))
        draw.rectangle((x, top, x + width, GROUND + 20), fill=one_of_many(random, 90, 230))
        glass, step = one_of_many(random, 20, 120), int(random.integers(42, 80))
        tall = float(random.uniform(0.4, 0.8))
        for wx in range(x + 14, x + width - step // 2, step):
            for wy in range(top + 16, GROUND - step, step):
                lit = one_of_many(random, 150, 250) if random.random() < 0.15 else glass
                draw.rectangle((wx, wy, wx + step * 0.5, wy + step * tall), fill=lit)
        x += width + int(random.integers(0, 30))
    return Layer(image, 0.5)


def trees(random: np.random.Generator, many: int = 9) -> Layer:
    mask = Image.new("L", WHOLE, 0)
    draw = ImageDraw.Draw(mask)
    for _ in range(many):
        x, top = int(random.integers(0, WHOLE[0])), int(random.integers(200, 600))
        draw.rectangle((x - 12, top, x + 12, GROUND + 60), fill=255)
        for _ in range(25):
            a, b = random.normal(0, 60, 2)
            size = random.uniform(15, 50)
            draw.ellipse((x + a - size, top + b - size, x + a + size, top + b + size), fill=255)
    green = np.array([50, random.uniform(70, 120), 40], np.float32)
    return Layer(painted(green + spots(random, (40, 18), (12, 26), (5, 14)), mask), 0.7)


def room(random: np.random.Generator) -> list[Layer]:
    wall = np.array(one_of_many(random, 130, 230), np.float32) + spots(random, (400, 9), (5, 2))
    image = painted(wall)
    draw = ImageDraw.Draw(image)
    for _ in range(7):  # pictures, shelves and a window
        x, y = int(random.integers(0, WHOLE[0] - 200)), int(random.integers(60, 600))
        w, h = (int(size) for size in random.integers(90, 330, 2))
        draw.rectangle(
            (x, y, x + w, y + h), fill=one_of_many(random), outline=(40, 30, 20), width=8
        )
        for _ in range(8):
            a, b = x + int(random.integers(10, w)) - 5, y + int(random.integers(10, h)) - 5
            draw.ellipse((a - 14, b - 14, a + 14, b + 14), fill=one_of_many(random))
    table = Image.new("RGBA", WHOLE)
    draw = ImageDraw.Draw(table)
    draw.rectangle((0, GROUND + 120, *WHOLE), fill=one_of_many(random, 60, 170))
    for _ in range(14):
        x, y = int(random.integers(0, WHOLE[0])), int(random.integers(GROUND + 60, WHOLE[1] - 60))
        size = int(random.integers(20, 70))
        draw.ellipse((x - size, y - size // 2, x + size, y + size // 2), fill=one_of_many(random))
        draw.ellipse(
            (x - size // 2, y - size // 3, x + size // 2, y + size // 3), fill=one_of_many(random)
        )
    return [Layer(image, 0.5), Layer(table, 1)]


def text_page(random: np.random.Generator) -> list[Layer]:
    image = Image.new("RGBA", WHOLE, (244, 243, 238, 255))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(24)
    for y in range(EDGE + 70, WHOLE[1] - EDGE - 60, 36):
        if random.random() < 0.12:
            continue
        words = (
            "".join(chr(97 + int(c)) for c in random.integers(0, 26, int(n)))
            for n in random.integers(2, 10, 12)
        )
        draw.text((EDGE + 110, y), " ".join(words)[:82], fill=(35, 35, 40), font=font)
    return [Layer(image, 1)]


def chat(random: np.random.Generator) -> list[Layer]:
    """Screenshots of one program have the same frame, and other words."""
    image = Image.new("RGBA", WHOLE, (238, 240, 244, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WHOLE[0], EDGE + 90), fill=(30, 90, 160))
    draw.text((EDGE + 40, EDGE + 30), "Messages", fill="white", font=ImageFont.load_default(34))
    y = EDGE + 120
    while y < WHOLE[1] - EDGE:
        mine, high = random.random() < 0.5, int(random.integers(50, 150))
        x, wide = (EDGE + 600 if mine else EDGE + 40), int(random.integers(260, 620))
        draw.rounded_rectangle(
            (x, y, x + wide, y + high), 18, fill=(190, 225, 190) if mine else "white"
        )
        for line in range(y + 12, y + high - 20, 28):
            words = "".join(chr(97 + int(c)) for c in random.integers(0, 26, wide // 15))
            draw.text((x + 16, line), words, fill=(40, 40, 40), font=ImageFont.load_default(20))
        y += high + 24
    return [Layer(image, 0)]


def flower(random: np.random.Generator) -> list[Layer]:
    """Something small from near, in front of a blurred background."""
    back = np.array(one_of_many(random, 60, 160), np.float32) + spots(random, (220, 34), (110, 20))
    front = Image.new("RGBA", WHOLE)
    draw = ImageDraw.Draw(front)
    x, y = WHOLE[0] / 2 + random.normal(0, 90), WHOLE[1] / 2 + random.normal(0, 60)
    colour = np.array(one_of_many(random, 90, 250))
    many, long = int(random.integers(7, 15)), random.uniform(190, 300)
    for petal in range(many * 2):
        way = np.pi * petal / many + random.normal(0, 0.06)
        for part in np.linspace(0.3, 1, 14):
            a, b, size = x + np.cos(way) * long * part, y + np.sin(way) * long * part, 42 * part
            shade = tuple(
                int(c) for c in (colour * (0.55 + part / 2 + random.normal(0, 0.05))).clip(0, 255)
            )
            draw.ellipse((a - size, b - size, a + size, b + size), fill=shade)
    for _ in range(160):
        a, b = x + random.normal(0, 30), y + random.normal(0, 30)
        draw.ellipse((a - 6, b - 6, a + 6, b + 6), fill=one_of_many(random, 60, 200))
    return [Layer(painted(back), 0.2), Layer(front, 1)]


def lights(random: np.random.Generator) -> list[Layer]:
    image = painted(12 + spots(random, (400, 5)))
    draw = ImageDraw.Draw(image)
    for _ in range(45):
        x, y = int(random.integers(0, WHOLE[0])), int(random.normal(WHOLE[1] * 0.6, 90))
        size = int(random.integers(2, 9))
        draw.ellipse((x - size, y - size, x + size, y + size), fill=one_of_many(random, 120, 255))
    return [Layer(image, 0.4)]


PLACES: dict[str, Painter] = {
    "street": lambda r: [houses(r), ground(r, (120, 118, 115))],
    "beach": lambda r: [hills(r, GROUND - 60, (40, 100, 140), 0.3), ground(r, (205, 185, 145), 5)],
    "forest": lambda r: [trees(r, 14), ground(r, (80, 95, 50))],
    "mountains": lambda r: [hills(r, 420, (110, 120, 140), 0.1), hills(r, 660, (60, 90, 50), 0.5)],
    "room": room,
    "flower": flower,
    "page": text_page,
    "chat": chat,
    "fog": lambda r: [Layer(painted(205 + spots(r, (500, 9), (200, 4))), 0.3)],
    "lights": lights,
}
UNDER_THE_SKY = {"street", "beach", "forest", "mountains"}
WITH_PEOPLE = {"street", "beach", "forest", "room"}


@lru_cache(3)  # each needs up to 30 MB
def place(kind: str, number: int) -> list[Layer]:
    return PLACES[kind](np.random.default_rng([number, *kind.encode()]))


@lru_cache(3)  # each needs up to 30 MB
def clouds(kind: str, number: int, weather: int) -> Layer:
    return sky(np.random.default_rng([number, weather, 5, *kind.encode()]))


@lru_cache(20)
def person(number: int) -> Image.Image:
    random = np.random.default_rng([number, 99])
    image = Image.new("RGBA", (260, 620))
    draw = ImageDraw.Draw(image)
    skin = tuple(int(c * random.uniform(0.5, 1)) for c in (235, 195, 170))
    shirt, other = one_of_many(random), one_of_many(random)
    draw.rectangle((75, 380, 125, 610), fill=other)
    draw.rectangle((135, 380, 185, 610), fill=other)
    draw.rounded_rectangle((50, 150, 210, 400), 40, fill=shirt)
    for y in range(170, 390, int(random.integers(18, 60))):
        draw.line((52, y, 208, y), fill=one_of_many(random), width=6)
    draw.ellipse((75, 10, 185, 150), fill=skin)
    draw.pieslice((70, 0, 190, 130), 180, 360, fill=one_of_many(random, 10, 150))
    for x in (108, 152):
        draw.ellipse((x - 7, 74, x + 7, 86), fill=(25, 25, 25))
    draw.arc((105, 90, 155, 125), 20, 160, fill=(150, 50, 50), width=5)
    return image


def crowd(shot: Shot) -> Layer:
    random = np.random.default_rng([shot.number, shot.people, 7])
    image = Image.new("RGBA", WHOLE)
    many = int(random.integers(1, 5))
    size = float(random.uniform(0.7, 1.4)) if many < 3 else float(random.uniform(0.6, 0.9))
    left = EDGE + WIDTH / 2 - many * 125 * size + random.normal(0, 120)
    for index in range(many):
        one = person(int(random.integers(1, 10**6)))
        one = one.resize((round(260 * size), round(620 * size)))
        x = left + index * 250 * size + shot.steps[index] * WIDTH
        y = WHOLE[1] - EDGE - 560 * size + shot.steps[-1 - index] * WIDTH / 3
        image.alpha_composite(one, (max(0, round(x)), max(0, round(y))))
    return Layer(image, 1)


def take(shot: Shot) -> Image.Image:
    layers = list(place(shot.kind, shot.number))
    if shot.kind in UNDER_THE_SKY:
        layers.insert(0, clouds(shot.kind, shot.number, shot.weather))
    if shot.kind in WITH_PEOPLE:
        layers.append(crowd(shot))
    result = np.zeros((HEIGHT, WIDTH, 3), np.float32)
    middle = (WHOLE[0] / 2, WHOLE[1] / 2)
    for layer in layers:
        # Most of a camera's movement is turning it, which moves everything.
        moves = 0.75 + 0.25 * layer.nearness
        way = cv2.getRotationMatrix2D(middle, shot.turn, shot.zoom)
        way[:, 2] -= (EDGE + shot.right * WIDTH * moves, EDGE + shot.down * WIDTH * moves)
        seen = cv2.warpAffine(
            np.asarray(layer.picture), way, (WIDTH, HEIGHT), flags=cv2.INTER_LINEAR
        ).astype(np.float32)
        part = seen[..., 3:] / 255
        result = result * (1 - part) + seen[..., :3] * part
    random = np.random.default_rng([shot.noise, shot.number])
    if shot.weather:  # the shadows fall elsewhere
        shadows = np.random.default_rng([shot.weather, shot.number, 8])
        shade = cv2.resize(shadows.uniform(0.6, 1.25, (4, 5)).astype(np.float32), (WIDTH, HEIGHT))
        result *= shade[..., None]
    result = (result - 128) * shot.contrast + 128
    result = result * np.array(shot.light, np.float32) + random.normal(0, 3, result.shape)
    return Image.fromarray(result.clip(0, 255).astype(np.uint8))


def next_shot(shot: Shot, number: int, much: float = 1) -> Shot:
    """Taken right afterwards. With `much` at 1 as in a burst, and with more up to a minute later:
    the camera and the people have moved a little, and the camera chose another brightness."""
    random = np.random.default_rng([shot.number, number, 3, *shot.kind.encode()])
    return replace(
        shot,
        right=shot.right + random.normal(0, 0.012) * much,
        down=shot.down + random.normal(0, 0.008) * much,
        turn=shot.turn + random.normal(0, 0.5) * much,
        zoom=shot.zoom * float(np.exp(random.normal(0, 0.012) * much)),
        light=tuple(random.normal(1, 0.012, 3) * random.normal(1, 0.025 * much)),
        steps=tuple(random.normal(0, 0.012 * much, 8)),
        noise=number + 2,
    )


def another_day(shot: Shot, number: int) -> Shot:
    """From nearly the same spot, with other people, clouds and light."""
    random = np.random.default_rng([shot.number, number, 4])
    return replace(
        shot,
        people=number + 1,
        right=shot.right + random.normal(0, 0.05),
        down=shot.down + random.normal(0, 0.025),
        turn=shot.turn + random.normal(0, 1),
        zoom=shot.zoom * float(np.exp(random.normal(0, 0.07))),
        light=tuple(random.normal(1, 0.05, 3) * random.uniform(0.75, 1.25)),
        contrast=float(random.uniform(0.8, 1.15)),
        weather=number + 1,
        noise=number + 50,
    )


def preview(image: Image.Image, kind: str = "JPEG", quality: int = 90) -> Image.Image:
    """As the scanner stores it."""
    data = photos.make_preview(photos.read(scenes.save(image, kind, quality)).image)
    made = Image.open(io.BytesIO(data))
    made.load()
    return made


EDITS: dict[str, Callable[[Image.Image], Image.Image]] = {
    "1024 pixels": lambda i: scenes.smaller(i, 1024),
    "640 pixels": lambda i: scenes.smaller(i, 640),
    "320 pixels": lambda i: scenes.smaller(i, 320),
    "brighter": lambda i: ImageEnhance.Brightness(i).enhance(1.12),
    "more contrast": lambda i: ImageEnhance.Contrast(i).enhance(1.2),
    "stronger colours": lambda i: ImageEnhance.Color(i).enhance(1.4),
    "black and white": lambda i: ImageOps.grayscale(i).convert("RGB"),
    "cropped by 4 percent": lambda i: scenes.cropped(i, 0.04),
    "cropped by a tenth": lambda i: scenes.cropped(i, 0.1),
    "with a date": scenes.with_date,
}


# Measuring

type Case = tuple[str, str, bool | None, alike.Likeness]  # what, the place, and the right answer


def cases(kind: str, number: int) -> Iterator[Case]:
    """Everything that can happen to one photo, as it is and as it should be."""
    first = Shot(kind, number)
    image = take(first)
    here = alike.make_view(preview(image))

    def against(what: str, other: Image.Image, **saved: object) -> Case:
        return what, kind, None, alike.compare(here, alike.make_view(preview(other, **saved)))  # type: ignore[arg-type]

    for one in range(3):
        yield against("burst", take(next_shot(first, one)))
        yield against("a minute", take(next_shot(first, one + 10, 3)))
    for name, edit in EDITS.items():
        yield against(name, edit(image))
    yield against("HEIC", image, kind="HEIF")
    yield against("WebP", image, kind="WEBP", quality=70)
    for one in range(1, 7):
        yield against("another place", take(Shot(kind, number + 1000 * one)))
    if kind in UNDER_THE_SKY | {"room", "flower", "fog", "lights"}:
        for one in range(3):
            yield against("another day", take(another_day(first, one)))


def measure(start: int, places: int) -> None:
    """Prints how many pairs of each kind are taken for alike, with each of the three limits."""
    from concurrent.futures import ProcessPoolExecutor

    began = time.monotonic()
    with ProcessPoolExecutor(2) as pool:
        jobs = [
            pool.submit(all_cases, kind, number)
            for kind in PLACES
            for number in range(start, start + places)
        ]
        found = [case for job in jobs for case in job.result()]
    for name in dict.fromkeys(case[0] for case in found):
        rows = [case for case in found if case[0] == name]
        print(f"{name:22}{len(rows):4}", end="")
        for limits in (alike.RIGHT_AFTER, alike.NO_TIME, alike.FAR_APART):
            yes = Counter(kind for _, kind, _, one in rows if one.is_within(limits))
            no = Counter(kind for _, kind, _, one in rows if not one.is_within(limits))
            fewer = min(yes, no, key=lambda count: count.total())
            print(f" | {yes.total():4} {'yes' if fewer is yes else 'no'}: {dict(fewer)}", end="")
        print()
    print(f"{time.monotonic() - began:.0f} seconds")


def all_cases(kind: str, number: int) -> list[Case]:
    cv2.setNumThreads(1)
    return list(cases(kind, number))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Measures alike.py with made-up pictures.")
    parser.add_argument("--start", type=int, default=100, help="the number of the first place")
    parser.add_argument("--places", type=int, default=5, help="how many of each kind")
    measure(**vars(parser.parse_args()))
