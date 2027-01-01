"""Joins the faces in the pictures of a movie into moments (M5).

A moment is one face that stays in view for a while. The pictures come about one second apart, so
a face is followed by where it is and by what it looks like. Knows nothing about files, pictures
or the database.

The limits are first guesses that work with made-up movies. T56 measures them with real ones.
"""

import heapq
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from face.recognition import FoundFace

# In thousandths of a second. A head that turns away for this long does not end a moment. A little
# more than 3 seconds, because the pictures are not exactly one second apart.
LONGEST_GAP = 3200

# How alike two vectors have to be. The same person a second later is usually above 0.6, and two
# people are nearly always below 0.35.
ALIKE = 0.5  # then the face may have moved a good deal
A_LITTLE_ALIKE = 0.3  # such as while the head turns. Then the face has to be in the same place.
FARTHEST = 2.5  # faces, for each second. More than that is another scene, or somebody else.
LARGEST_CHANGE = 2.0  # of the size, in one step
SAME_PLACE = 0.3  # the shared area of two faces, as a part of what they cover together

MOST_AT_ONCE = 30  # faces in one picture. Of a crowd, the largest.
MOST_OPEN = 40  # moments that may go on. The worker holds a picture for each of them.
MOST_MOMENTS = 500  # in one movie. Of more, the best.
HOPELESS = 0.1  # the quality of a face that nobody could recognise

GOOD_SIZE = 160  # pixels. A larger face is not better any more.
SIDEWAYS = 0.6  # how far the nose is from the middle of the eyes in a profile, in eye distances


@dataclass(frozen=True)
class Seen:
    """A face in one picture, and from 0 to 1 how well it shows the person."""

    face: FoundFace
    quality: float


@dataclass(frozen=True)
class Moment:
    face: FoundFace  # in the best picture
    quality: float
    seen_from_ms: int
    seen_at_ms: int  # the best picture
    seen_to_ms: int


@dataclass
class Open:
    """A moment that may go on."""

    best: Seen
    best_at_ms: int
    last: FoundFace
    from_ms: int
    to_ms: int
    pictures: int = 1

    def add(self, at_ms: int, seen: Seen) -> None:
        self.last, self.to_ms = seen.face, at_ms
        self.pictures += 1
        if seen.quality > self.best.quality:
            self.best, self.best_at_ms = seen, at_ms

    def is_hopeless(self) -> bool:
        """Seen once, and so badly that it would only be a stranger to name."""
        return self.pictures == 1 and self.best.quality < HOPELESS

    def ended(self) -> Moment:
        return Moment(
            *(self.best.face, self.best.quality),
            *(self.from_ms, self.best_at_ms, self.to_ms),
        )


class Moments:
    """Takes the pictures of a movie in order, and gives each moment once it is over."""

    def __init__(self, width: int, height: int) -> None:
        self.shape = height / width  # because positions are parts of the width and the height
        self.open: list[Open] = []

    def add(self, at_ms: int, faces: Sequence[Seen]) -> list[Moment]:
        """The moments that this picture shows to be over."""
        over = [one for one in self.open if at_ms - one.to_ms > LONGEST_GAP]
        self.open = [one for one in self.open if at_ms - one.to_ms <= LONGEST_GAP]
        faces = sorted(faces, key=lambda seen: -area(seen.face))[:MOST_AT_ONCE]
        fits = [
            (fit, number, place)
            for number, one in enumerate(self.open)
            for place, seen in enumerate(faces)
            if (fit := self.fit(one, at_ms, seen.face)) is not None
        ]
        # The best pairs first, and nobody twice. So two faces in one picture are never joined.
        taken: set[int] = set()
        found: set[int] = set()
        for _, number, place in sorted(fits, reverse=True):
            if number not in taken and place not in found:
                taken.add(number)
                found.add(place)
                self.open[number].add(at_ms, faces[place])
        self.open += [
            Open(seen, at_ms, seen.face, at_ms, at_ms)
            for place, seen in enumerate(faces)
            if place not in found
        ]
        if len(self.open) > MOST_OPEN:
            self.open.sort(key=lambda one: (one.to_ms, one.best.quality), reverse=True)
            over += self.open[MOST_OPEN:]
            del self.open[MOST_OPEN:]
        return end(over)

    def end(self) -> list[Moment]:
        """What is left at the end of the movie."""
        over, self.open = self.open, []
        return end(over)

    def best_times(self) -> set[int]:
        """The pictures that are still needed."""
        return {one.best_at_ms for one in self.open}

    def fit(self, one: Open, at_ms: int, face: FoundFace) -> float | None:
        """How well a face continues a moment. None when it does not."""
        likeness = max(alike(one.last, face), alike(one.best.face, face))
        shared = overlap(one.last, face)
        if likeness < A_LITTLE_ALIKE or (likeness < ALIKE and shared < SAME_PLACE):
            return None
        before, now = self.size(one.last), self.size(face)
        seconds = max(1.0, (at_ms - one.to_ms) / 1000)
        if max(before, now) > min(before, now) * LARGEST_CHANGE * seconds:
            return None
        if self.distance(one.last, face) > FARTHEST * seconds * max(before, now):
            return None
        return likeness + shared

    def size(self, face: FoundFace) -> float:
        return max(face.right - face.left, (face.bottom - face.top) * self.shape)

    def distance(self, one: FoundFace, other: FoundFace) -> float:
        """Between the middles, as a part of the width of the movie."""
        x = (one.left + one.right - other.left - other.right) / 2
        y = (one.top + one.bottom - other.top - other.bottom) / 2
        return math.hypot(x, y * self.shape)


def end(over: list[Open]) -> list[Moment]:
    return [one.ended() for one in over if not one.is_hopeless()]


def alike(one: FoundFace, other: FoundFace) -> float:
    return sum(a * b for a, b in zip(one.vector, other.vector, strict=True))


def area(face: FoundFace) -> float:
    return (face.right - face.left) * (face.bottom - face.top)


def overlap(one: FoundFace, other: FoundFace) -> float:
    width = min(one.right, other.right) - max(one.left, other.left)
    height = min(one.bottom, other.bottom) - max(one.top, other.top)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / (area(one) + area(other) - shared)


def quality(face: FoundFace, width: int, height: int, sharpness: float) -> float:
    """How well a face shows the person: large, sharp, certain, and looking into the camera.

    `width` and `height` are those of the picture, and `sharpness` goes from 0 to 1. No part alone
    decides, because a large face in profile can be better than a tiny one from the front.
    """
    pixels = min((face.right - face.left) * width, (face.bottom - face.top) * height)
    parts = (min(1.0, pixels / GOOD_SIZE), sharpness, looks_into_camera(face, width, height))
    return face.confidence * math.prod(0.3 + 0.7 * part for part in parts)


def looks_into_camera(face: FoundFace, width: int, height: int) -> float:
    """From 0 for a profile to 1. Also right when the head is tilted."""
    points = [
        (face.landmarks[number] * width, face.landmarks[number + 1] * height)
        for number in range(0, 10, 2)
    ]
    (ax, ay), (bx, by), (x, y) = points[:3]  # both eyes and the nose
    across, down = bx - ax, by - ay
    length = across**2 + down**2
    if length < 1:  # one eye is behind the other
        return 0.0
    aside = ((x - (ax + bx) / 2) * across + (y - (ay + by) / 2) * down) / length
    return max(0.0, 1 - abs(aside) / SIDEWAYS)


@dataclass
class Best:
    """The best moments of a movie. Gives those that are left out to `leave_out`."""

    leave_out: Callable[[Moment], None]
    most: int = MOST_MOMENTS
    kept: list[tuple[float, int, Moment]] = field(default_factory=list[tuple[float, int, Moment]])
    count: int = 0

    def add(self, moment: Moment) -> None:
        self.count += 1  # so that two moments are never compared themselves
        entry = (moment.quality, -self.count, moment)
        if len(self.kept) < self.most:
            heapq.heappush(self.kept, entry)
        else:
            self.leave_out(heapq.heappushpop(self.kept, entry)[2])

    def moments(self) -> list[Moment]:
        """In the order in which people come into view."""
        return sorted(
            (moment for _, _, moment in self.kept),
            key=lambda one: (one.seen_from_ms, one.seen_at_ms, one.face.left),
        )
