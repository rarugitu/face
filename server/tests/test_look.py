"""A13: which photos count as the same picture, and which must not."""

import io
from collections.abc import Callable
from functools import cache

import numpy as np
import pytest
import scenes
from PIL import Image, ImageEnhance, ImageOps

from face import look, photos

Change = Callable[[Image.Image], Image.Image]
SCENES = {"landscape": scenes.landscape, "portrait": scenes.portrait}


def preview(data: bytes) -> Image.Image:
    """As the scanner stores it."""
    image = Image.open(io.BytesIO(photos.make_preview(photos.read(data).image)))
    image.load()
    return image


@cache
def scene(name: str) -> Image.Image:
    return scenes.another_shot(SCENES[name](), 2)


@cache
def original(name: str) -> Image.Image:
    return preview(scenes.save(scene(name), "HEIF"))


def distance(one: Image.Image, other: Image.Image) -> float:
    """Between their looks. More than any photo has when one of them has none."""
    looks = [look.make_look(image, image.info.get("icc_profile")).numbers for image in (one, other)]
    if None in looks:
        return 1000
    first, second = (np.frombuffer(numbers or b"", np.uint8).astype(float) for numbers in looks)
    return float(np.sqrt(((first - second) ** 2).mean()))


def is_same(one: Image.Image, other: Image.Image) -> bool:
    return distance(one, other) <= look.FURTHEST and look.compare(one, other).is_small()


@pytest.mark.parametrize("name", SCENES)
@pytest.mark.parametrize(
    ("long_side", "kind", "quality"),
    [
        *[(None, "JPEG", 90), (None, "JPEG", 60), (None, "WEBP", 80)],
        *[(1600, "JPEG", 75), (1280, "JPEG", 80), (1024, "JPEG", 80), (800, "JPEG", 85)],
    ],
)
def test_copies_in_other_sizes_and_formats(
    name: str, long_side: int | None, kind: str, quality: int
):
    image = scene(name)
    copy = preview(scenes.save(scenes.smaller(image, long_side or max(image.size)), kind, quality))
    assert is_same(original(name), copy)
    assert is_same(copy, original(name))


DIFFERENT: dict[str, Change] = {
    "a burst with movement": lambda image: scenes.another_shot(scenes.moved(image, 3)),
    "a camera that turned": lambda image: scenes.another_shot(image.rotate(0.4)),
    "cropped by 2 percent": lambda image: scenes.cropped(image, 0.02),
    "cropped by a tenth": lambda image: scenes.cropped(image, 0.1),
    "black and white": lambda image: ImageOps.grayscale(image).convert("RGB"),
    "with a date": scenes.with_date,
    "a little brighter": lambda image: ImageEnhance.Brightness(image).enhance(1.05),
    "more contrast": lambda image: ImageEnhance.Contrast(image).enhance(1.1),
    "stronger colours": lambda image: ImageEnhance.Color(image).enhance(1.3),
}


@pytest.mark.parametrize("name", SCENES)
@pytest.mark.parametrize("change", DIFFERENT)
def test_almost_the_same_is_not_the_same(name: str, change: str):
    changed = DIFFERENT[change](scene(name))
    for long_side in (max(changed.size), 1024):
        copy = preview(scenes.save(scenes.smaller(changed, long_side)))
        assert not is_same(original(name), copy), long_side


@pytest.mark.parametrize("make", [scenes.snow, scenes.night, lambda: Image.new("RGB", (900, 900))])
def test_plain_pictures_and_small_ones_are_never_compared(make: Callable[[], Image.Image]):
    assert look.make_look(make(), None).numbers is None
    small = scenes.smaller(scenes.landscape(), look.SMALLEST - 1)
    assert look.make_look(small, None).numbers is None


def test_two_shots_differ_even_when_nothing_moved():
    image = scenes.landscape()
    one, again = preview(scenes.save(scene("landscape"))), preview(scenes.save(scene("landscape")))
    assert look.compare(one, again).is_nothing()
    other = preview(scenes.save(scenes.another_shot(image, 8)))
    assert look.compare(one, other).is_small()
    assert not look.compare(one, other).is_nothing()


def test_photos_of_an_iphone_have_copies_in_the_usual_colours():
    wide = scenes.wide_colours()
    image = scene("portrait")
    here = preview(scenes.save(image, "HEIF", profile=wide))
    copy = preview(scenes.save(scenes.smaller(scenes.converted(image, wide), 1600), quality=80))
    assert is_same(here, copy)
    assert not is_same(here, original("portrait")), "the same numbers are other colours here"


def test_a_damaged_colour_profile_is_no_problem():
    image = scene("portrait")
    damaged = scenes.save(image, profile=b"not a profile")
    assert is_same(preview(damaged), preview(scenes.save(image)))
