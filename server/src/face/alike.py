"""Whether two photos look alike, such as the shots of a burst (G1).

Not the same as `look.py`, which has to be certain that two photos are one picture. Here the camera
and the people may have moved a little. Three steps:

- **A look** is the picture in 8 by 8 squares, as if all photos were equally bright. Every photo
  has one, also a small or plain one. Postgres finds photos with a similar one quickly.
- **Fitting.** OpenCV finds the same corners and spots in both previews, and how one picture has to
  be moved, turned and enlarged to lie on the other.
- **Agreeing.** In most places, the two pictures then have to show the same.

Fog or a white wall has nothing to fit. Such pictures have to be nearly the same as they are.

How much has to agree depends on the time between the photos. The limits were measured with made-up
pictures: "Similar photos" in docs/ARCHITECTURE.md has the results, and `tests/bursts.py` measures
them again. After changing anything here, change `KEY` in `lookalikes.py`.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from face import look

LONG_SIDE = 480  # pixels of what is compared
MOST_SPOTS = 800  # to look for in each picture
FEW_SPOTS = 40  # a picture with fewer is plain
NARROWEST = 64  # pixels. OpenCV fails for pictures that are only a line, which count as plain.
SAME_SPOT = 5  # pixels between two spots that lie on each other
CELL = 31  # pixels. Each of these squares agrees or does not.
MOST_BRIGHTER = 2.5  # times. Otherwise, the noise in a black picture would count.

Floats = NDArray[np.float32]


@dataclass(frozen=True)
class Limits:
    look: float  # the most that two looks may be apart, on average, from 0 to 255
    spots: int  # the fewest that have to fit
    part: float  # the smallest part of all spots that has to fit
    agreement: float  # the smallest part of the picture that has to be the same
    plain: float  # the most that the looks of two plain pictures may be apart


# A wrong clock is possible. So photos from different times still belong together if one is a copy
# of the other, or was made from it.
FAR_APART = Limits(look=16, spots=60, part=0.3, agreement=0.97, plain=1.5)
NO_TIME = Limits(look=18, spots=25, part=0.1, agreement=0.9, plain=2.5)
RIGHT_AFTER = Limits(look=35, spots=15, part=0, agreement=0.75, plain=3)
SHORTLY = timedelta(minutes=1)


def limits(one: datetime | None, other: datetime | None) -> Limits:
    """For two photos that were taken at these times."""
    if one is None or other is None:
        return NO_TIME
    return RIGHT_AFTER if abs(one - other) <= SHORTLY else FAR_APART


@dataclass(frozen=True)
class View:
    """What is left of a preview for comparing. Less than 300 KB."""

    look: Floats
    brightness: float
    light: NDArray[np.uint8]
    places: Floats  # of the spots: x and y
    spots: NDArray[np.uint8] | None  # what they look like


@dataclass(frozen=True)
class Likeness:
    look: float  # as in `Limits`
    brightness: float  # the difference, from 0 to 255
    is_plain: bool
    spots: int = 0
    part: float = 0
    agreement: float = 0

    def is_within(self, limits: Limits) -> bool:
        if self.look > limits.look:
            return False
        if self.is_plain:
            return self.look <= limits.plain and self.brightness <= 25 and self.agreement >= 0.95
        return (
            self.spots >= limits.spots
            and self.part >= limits.part
            and self.agreement >= limits.agreement
        )


def make_view(preview: Image.Image) -> View:
    # Only here, so that the server does not load OpenCV.
    import cv2

    image = look.in_same_colours(preview.convert("RGB"), preview.info.get("icc_profile"))
    small = look.resize(image, look.scaled(image.size, LONG_SIDE))
    squares = look.resize(small, (look.SQUARES, look.SQUARES), Image.Resampling.BOX)
    numbers = np.asarray(squares, dtype=np.float32)
    brightness = float(numbers.mean())
    light: Any = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    found: Any = ()
    spots: Any = None
    if min(small.size) >= NARROWEST:
        finder: Any = cv2.ORB.create(nfeatures=MOST_SPOTS, fastThreshold=7, edgeThreshold=15)
        found, spots = finder.detectAndCompute(light, None)
    return View(
        look=(numbers * min(MOST_BRIGHTER, 128 / max(1.0, brightness))).ravel(),
        brightness=brightness,
        light=light,
        places=np.array([spot.pt for spot in found], np.float32).reshape(-1, 2),
        spots=spots if len(found) else None,
    )


def are_alike(one: View, other: View, limits: Limits) -> bool:
    if distance(one.look, other.look) > limits.look:
        return False  # without the slow part
    return compare(one, other).is_within(limits)


def distance(one: Floats, other: Floats) -> float:
    return float(np.sqrt(np.mean((one - other) ** 2)))


def compare(one: View, other: View) -> Likeness:
    apart = distance(one.look, other.look)
    brightness = abs(one.brightness - other.brightness)
    fewest = min(len(one.places), len(other.places))
    if max(len(one.places), len(other.places)) < FEW_SPOTS:
        return Likeness(
            apart, brightness, True, agreement=agreement(one, other, stretch(one, other))
        )
    way, spots = fit(one, other)
    if way is None:
        return Likeness(apart, brightness, False, spots)
    return Likeness(
        *(apart, brightness, False, spots, spots / fewest), agreement=agreement(one, other, way)
    )


def stretch(one: View, other: View) -> NDArray[np.float64] | None:
    """Puts two whole pictures on each other, if they have about the same proportions."""
    (height, width), (high, wide) = one.light.shape, other.light.shape
    across, down = width / wide, height / high
    if not 0.97 < across / down < 1.03:
        return None
    return np.array([[across, 0, 0], [0, down, 0]], np.float64)


def fit(one: View, other: View) -> tuple[NDArray[np.float64] | None, int]:
    """How to move the other picture so that it lies on this one, and how many spots then fit.

    None when they do not fit, or only in a way that no burst and no crop would explain.
    """
    import cv2

    if one.spots is None or other.spots is None or min(len(one.spots), len(other.spots)) < 8:
        return None, 0
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(other.spots, one.spots, k=2)
    # A spot that looks like two others says nothing.
    good = [
        best
        for best, second in pairs
        if best.distance < 64 and best.distance < 0.8 * second.distance
    ]
    if len(good) < 8:
        return None, 0
    there = other.places[[pair.queryIdx for pair in good]]
    here = one.places[[pair.trainIdx for pair in good]]
    cv2.setRNGSeed(1)  # the same answer every time
    found: Any = cv2.estimateAffinePartial2D(
        there, here, method=cv2.RANSAC, ransacReprojThreshold=SAME_SPOT, maxIters=1000
    )
    way, fitting = found
    if way is None:
        return None, 0
    spots = int(fitting.sum())
    zoom, turn = math.hypot(way[0, 0], way[1, 0]), math.atan2(way[1, 0], way[0, 0])
    (height, width), (high, wide) = one.light.shape, other.light.shape
    middle = way @ np.array([wide / 2, high / 2, 1])
    moved = math.hypot(middle[0] - width / 2, middle[1] - height / 2)
    if not 0.75 < zoom < 1.33 or abs(turn) > math.radians(8) or moved > 0.2 * LONG_SIDE:
        return None, spots
    return way, spots


def agreement(one: View, other: View, way: NDArray[np.float64] | None) -> float:
    """In which part of the picture both show the same, where they lie on each other."""
    import cv2

    if way is None:
        return 0
    size = (one.light.shape[1], one.light.shape[0])
    here, there = (
        cv2.GaussianBlur(view.light, (0, 0), 2).astype(np.float32) for view in (one, other)
    )

    def cells(values: Any) -> Floats:
        """The average of each."""
        rows, columns = (min(CELL, side) // 2 for side in values.shape)
        blurred = cv2.blur(np.asarray(values, np.float32), (CELL, CELL)).astype(np.float32)
        return blurred[rows :: CELL // 2, columns :: CELL // 2]

    whole = cv2.warpAffine(np.ones_like(there), way, size, flags=cv2.INTER_NEAREST)
    covered = cells(whole) > 0.98
    if covered.mean() < 0.4:
        return 0
    light, detail = cells(here), cells(here * here)
    detail -= light * light
    alike = np.full(light.shape, -1, np.float32)
    their_light, their_detail = light, detail
    # Near things move more than far ones, so each square may lie a little beside its place.
    for x, y in [(0, 0), *((x, y) for x in (-5, 0, 5) for y in (-5, 0, 5) if x or y)]:
        moved = way + np.array([[0, 0, x], [0, 0, y]])
        beside = cv2.warpAffine(there, moved, size, borderMode=cv2.BORDER_REPLICATE)
        its_light, its_detail = cells(beside), cells(beside * beside)
        its_detail -= its_light * its_light
        if not x and not y:
            their_light, their_detail = its_light, its_detail
        both = cells(here * beside) - light * its_light
        alike = np.maximum(alike, both / np.sqrt((detail + 4) * (its_detail + 4)))
    # In the sky or on a wall, only the light can be compared. One picture can be brighter.
    brighter = light - their_light
    same_light = np.abs(brighter - np.median(brighter[covered])) < 10
    has_detail = np.maximum(detail, their_detail) > 30
    return float(np.where(has_detail, alike > 0.6, same_light)[covered].mean())
