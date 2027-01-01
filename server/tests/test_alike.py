"""G1: which photos count as alike, and which must not. `bursts.py` measures many more."""

import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache

import bursts
import pytest
import scenes
from bursts import EDITS, PLACES, Shot
from PIL import Image

from face import alike
from face.alike import FAR_APART, NO_TIME, RIGHT_AFTER, View

ALL_LIMITS = (RIGHT_AFTER, NO_TIME, FAR_APART)
# Not one of the places that the limits were chosen with.
NUMBER = 500


def view(image: Image.Image, kind: str = "JPEG", quality: int = 90) -> View:
    return alike.make_view(bursts.preview(image, kind, quality))


@lru_cache(20)
def first(kind: str) -> View:
    return view(bursts.take(Shot(kind, NUMBER)))


@pytest.mark.parametrize("kind", PLACES)
def test_the_shots_of_a_burst_are_alike(kind: str):
    shot = Shot(kind, NUMBER)
    for number in range(2):
        other = view(bursts.take(bursts.next_shot(shot, number)))
        assert alike.are_alike(first(kind), other, RIGHT_AFTER)
        assert alike.are_alike(other, first(kind), RIGHT_AFTER)
        assert alike.are_alike(first(kind), other, NO_TIME)


@pytest.mark.parametrize("kind", PLACES)
def test_copies_are_alike_at_any_time(kind: str):
    image = bursts.take(Shot(kind, NUMBER))
    others = {str(side): view(scenes.smaller(image, side)) for side in (1024, 640, 320)}
    others |= {"HEIC": view(image, "HEIF"), "WebP": view(image, "WEBP", 70)}
    others |= {"with a date": view(EDITS["with a date"](image))}
    for name, other in others.items():
        assert alike.are_alike(first(kind), other, FAR_APART), name


@pytest.mark.parametrize("kind", ["street", "beach", "room", "flower"])
@pytest.mark.parametrize(
    "edit", ["brighter", "more contrast", "stronger colours", "cropped by 4 percent"]
)
def test_edited_photos_keep_their_time_and_are_alike(kind: str, edit: str):
    edited = view(EDITS[edit](bursts.take(Shot(kind, NUMBER))))
    assert alike.are_alike(first(kind), edited, RIGHT_AFTER)


@pytest.mark.parametrize("kind", PLACES)
def test_other_places_of_the_same_kind_differ(kind: str):
    """Even right after each other: two streets, two pages of text, two screenshots of one app."""
    for number in range(1, 4):
        other = view(bursts.take(Shot(kind, NUMBER + number)))
        assert not any(alike.are_alike(first(kind), other, limits) for limits in ALL_LIMITS)


@pytest.mark.parametrize("kind", ["street", "beach", "forest", "room", "mountains", "flower"])
def test_the_same_place_on_another_day_differs(kind: str):
    for number in range(2):
        other = view(bursts.take(bursts.another_day(Shot(kind, NUMBER), number)))
        assert not alike.are_alike(first(kind), other, FAR_APART)


@pytest.mark.parametrize("make", [scenes.snow, scenes.night])
def test_plain_photos_only_match_nearly_the_same(make: Callable[[], Image.Image]):
    here = view(make())
    for side in (1024, 200):
        assert alike.are_alike(here, view(scenes.smaller(make(), side)), FAR_APART)
    assert not alike.are_alike(here, view(scenes.landscape()), RIGHT_AFTER)
    assert not alike.are_alike(view(scenes.snow()), view(scenes.night()), RIGHT_AFTER)


def test_a_bright_and_a_dark_wall_differ():
    dark, bright = (view(Image.new("RGB", (900, 600), (n, n, n))) for n in (60, 220))
    assert not alike.are_alike(dark, bright, RIGHT_AFTER)
    assert alike.are_alike(dark, dark, FAR_APART)


def test_small_photos_have_a_look_too():
    image = scenes.portrait()
    for side in (200, 100):
        assert alike.are_alike(view(image), view(scenes.smaller(image, side)), FAR_APART)
    assert not alike.are_alike(view(image), view(scenes.smaller(scenes.landscape(), 200)), NO_TIME)


@pytest.mark.parametrize("size", [(1, 1), (3000, 2), (2, 3000), (40, 1000)])
def test_strange_sizes_are_no_problem(size: tuple[int, int]):
    strange = view(Image.new("RGB", size, "red"))
    assert alike.are_alike(strange, strange, FAR_APART)
    assert not alike.are_alike(strange, first("street"), RIGHT_AFTER)
    assert not alike.are_alike(first("street"), strange, RIGHT_AFTER)


def test_the_time_between_two_photos_decides_how_strict_it_is():
    noon = datetime(2026, 7, 1, 12)
    assert alike.limits(noon, noon + timedelta(seconds=60)) is RIGHT_AFTER
    assert alike.limits(noon + timedelta(seconds=60), noon) is RIGHT_AFTER
    assert alike.limits(noon, noon + timedelta(seconds=61)) is FAR_APART
    assert alike.limits(noon, None) is alike.limits(None, None) is NO_TIME


def test_the_server_can_count_without_opencv():
    code = "import sys, face.lookalikes; sys.exit('cv2' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], check=True)
