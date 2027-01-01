"""M5: faces that follow each other in a movie become one moment, with its best picture."""

import math
from collections.abc import Sequence

import pytest

from face.moments import (
    LONGEST_GAP,
    MOST_AT_ONCE,
    MOST_OPEN,
    Best,
    Moment,
    Moments,
    Seen,
    looks_into_camera,
    quality,
)
from face.recognition import FoundFace

WIDTH, HEIGHT = 1920, 1080
ANNA, TOM = 0.0, 90.0  # degrees between two vectors. 60 degrees are a likeness of 0.5.
FRONT = (0.4, 0.4, 0.6, 0.4, 0.5, 0.5, 0.42, 0.6, 0.58, 0.6)  # in parts of the face


def face(
    who: float = ANNA, x: float = 0.5, y: float = 0.5, size: float = 0.1, sideways: float = 0
) -> FoundFace:
    """`size` is a part of the width of the movie, and the face is as wide as high."""
    high = size * WIDTH / HEIGHT
    left, top = x - size / 2, y - high / 2
    places = list(FRONT)
    places[4] += sideways
    return FoundFace(
        *(left, top, left + size, top + high),
        tuple(
            (left + part * size) if number % 2 == 0 else (top + part * high)
            for number, part in enumerate(places)
        ),
        confidence=0.9,
        vector=(math.cos(math.radians(who)), math.sin(math.radians(who))),
    )


def follow(pictures: Sequence[tuple[float, Sequence[FoundFace | Seen]]]) -> list[Moment]:
    """The pictures come with their time in seconds."""
    moments = Moments(WIDTH, HEIGHT)
    found: list[Moment] = []
    for seconds, faces in pictures:
        seen = [one if isinstance(one, Seen) else Seen(one, 0.5) for one in faces]
        found += moments.add(round(seconds * 1000), seen)
    return sorted(found + moments.end(), key=lambda one: (one.seen_from_ms, one.face.left))


def times(moments: list[Moment]) -> list[tuple[int, int]]:
    return [(one.seen_from_ms, one.seen_to_ms) for one in moments]


def test_a_face_that_stays_in_view_is_one_moment():
    pictures = [(second, [face(x=0.3 + 0.03 * second)]) for second in range(12)]
    assert times(follow(pictures)) == [(0, 11000)]


def test_a_moment_keeps_its_best_picture():
    good = Seen(face(x=0.52), 0.8)
    [moment] = follow([(0, [face()]), (1.1, [good]), (2, [face()])])
    assert (moment.seen_at_ms, moment.quality, moment.face) == (1100, 0.8, good.face)


def test_a_turned_head_does_not_end_a_moment():
    assert times(follow([(0, [face()]), (1, []), (2, []), (3, [face()])])) == [(0, 3000)]
    # The vector says little while the head turns, but the face is still in the same place.
    turned = [(0, [face()]), (1, [face(ANNA + 65)]), (2, [face()])]
    assert times(follow(turned)) == [(0, 2000)]


def test_a_face_that_was_away_for_longer_starts_a_new_moment():
    back = LONGEST_GAP / 1000 + 0.1
    assert times(follow([(0, [face()]), (back, [face()])])) == [(0, 0), (3300, 3300)]


def test_moments_end_while_the_movie_goes_on():
    moments = Moments(WIDTH, HEIGHT)
    assert moments.add(0, [Seen(face(), 0.5)]) == []
    assert moments.best_times() == {0}
    assert moments.add(3000, []) == []
    assert len(moments.add(4000, [])) == 1
    assert (moments.best_times(), moments.end()) == (set(), [])


def test_two_people_get_moments_of_their_own():
    pictures = [(second, [face(ANNA, 0.3), face(TOM, 0.6)]) for second in range(3)]
    assert times(follow(pictures)) == [(0, 2000), (0, 2000)]


def test_two_faces_in_one_picture_are_never_joined():
    """Not even twins, or a face and its picture in a mirror."""
    twins = [(second, [face(x=0.3), face(x=0.45)]) for second in range(3)]
    found = follow(twins)
    assert times(found) == [(0, 2000), (0, 2000)]
    assert [round(one.face.left, 2) for one in found] == [0.25, 0.4], "each stays the same one"


def test_people_who_pass_each_other_are_not_mixed_up():
    pictures = [
        (second, [face(ANNA, 0.3 + 0.1 * second), face(TOM, 0.7 - 0.1 * second)])
        for second in range(5)
    ]
    found = follow(pictures)
    assert times(found) == [(0, 4000), (0, 4000)]
    assert {one.face.vector[0] > 0.9 for one in found} == {True, False}


@pytest.mark.parametrize(
    "after",
    [face(TOM), face(ANNA, x=0.05), face(ANNA, size=0.4), face(ANNA + 65, x=0.7)],
    ids=["somebody else there", "far away", "much closer", "hardly alike and elsewhere"],
)
def test_another_scene_ends_a_moment(after: FoundFace):
    small = 0.05 if after.right - after.left > 0.3 else 0.1
    before = face(size=small)
    if after.left < 0.1:
        before = face(x=0.9)
    assert times(follow([(0, [before]), (1, [after])])) == [(0, 0), (1000, 1000)]


def test_only_hopeless_faces_that_were_seen_once_are_left_out():
    bad = Seen(face(), 0.05)
    assert follow([(0, [bad])]) == []
    assert len(follow([(0, [bad]), (1, [bad])])) == 1
    assert len(follow([(0, [Seen(face(), 0.15)])])) == 1


def test_a_crowd_does_not_fill_the_memory():
    """Each moment that may go on holds a picture."""
    moments = Moments(WIDTH, HEIGHT)
    found: list[Moment] = []
    for second in range(4):  # everybody is a new face
        crowd = [
            Seen(face(ANNA + 90 * (second % 2), 0.02 * n + 0.01, 0.2 + 0.2 * second, 0.01), 0.5)
            for n in range(45)
        ]
        found += moments.add(second * 1000, crowd)
        assert len(moments.open) <= MOST_OPEN
    assert len(found) + len(moments.open) == 4 * MOST_AT_ONCE


def test_a_movie_keeps_its_best_moments():
    left_out: list[Moment] = []
    best = Best(left_out.append, most=3)
    everyone = [Moment(face(), number / 10, number, number, number) for number in (5, 1, 9, 3, 7)]
    for moment in everyone:
        best.add(moment)
    assert [one.seen_at_ms for one in best.moments()] == [5, 7, 9]
    assert [one.seen_at_ms for one in left_out] == [1, 3]


def test_the_best_picture_is_large_sharp_and_from_the_front():
    def rate(found: FoundFace, sharpness: float = 0.8) -> float:
        return quality(found, WIDTH, HEIGHT, sharpness)

    assert rate(face()) > rate(face(size=0.03))
    assert rate(face()) > rate(face(), sharpness=0.1)
    assert rate(face()) > rate(face(sideways=0.1)) > rate(face(sideways=0.2))
    assert 0 < rate(face(size=0.005, sideways=0.3), sharpness=0) < 0.1 < rate(face(size=0.02))
    assert rate(face(size=0.5), sharpness=1) <= 1


def test_a_tilted_head_still_looks_into_the_camera():
    """Lying on the side, the eyes are above each other."""
    upright = face()
    lying = FoundFace(
        *(upright.left, upright.top, upright.right, upright.bottom),
        (0.5, 0.4, 0.5, 0.6, 0.45, 0.5, 0.4, 0.42, 0.4, 0.58),
        *(upright.confidence, upright.vector),
    )
    assert looks_into_camera(lying, 100, 100) == pytest.approx(1)  # pyright: ignore[reportUnknownMemberType]
    assert looks_into_camera(face(sideways=0.2), WIDTH, HEIGHT) == 0
