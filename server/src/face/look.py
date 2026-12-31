"""Whether two photos are the same picture in another size or format (A13).

Joining two different photos hides one of them, which is worse than showing a picture twice. So in
every doubt the answer is no. The owner has accepted that a photo that is almost the same, with a
small face that blinks or a tiny retouched place, is sometimes taken for a copy: making a photo
smaller can change more of it than that. Two steps:

- **A look** is the picture in 8 by 8 squares. It is made during the scan, and Postgres finds
  photos with a similar one quickly. That proves nothing.
- **`compare`** then puts the previews on top of each other.

The limits were measured with made-up pictures. "The same picture" in docs/ARCHITECTURE.md has the
results, and tests/test_look.py checks them.
"""

import io
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageCms

SQUARES = 8  # in each direction
LOOK_SIZE = SQUARES * SQUARES * 3  # numbers in a look
# On average, how far the numbers of two looks may be apart, from 0 to 255. Copies: up to 1.4.
FURTHEST = 2.0

# Pixels on the long side. In a smaller copy, something that moved a little looks like the traces of
# saving a JPEG.
SMALLEST = 800
# A picture needs detail in this part of its squares. Snow and night sky all look the same.
LEAST_DETAIL = 0.25

USUAL_COLOURS: Any = ImageCms.createProfile("sRGB")  # pyright: ignore

Pixels = NDArray[np.float32]


@dataclass(frozen=True)
class Look:
    """`numbers` is empty for photos that are too small or too plain to be compared."""

    numbers: bytes | None


@dataclass(frozen=True)
class Difference:
    """Between two pictures, in steps from 0 to 255. The largest one of all squares counts."""

    light: float  # of the whole picture
    colour: float
    fine: float  # light in squares of 4 pixels
    coarse: float  # light in squares of 8 pixels
    tint: float  # colour in squares of 16 pixels
    rough: float  # single pixels in squares of 8 pixels

    def is_small(self) -> bool:
        return (
            self.light <= 0.9
            and self.colour <= 0.7
            and self.fine <= 4.7
            and self.coarse <= 2.2
            and self.tint <= 2.8
            and self.rough <= 5.4
        )

    def is_nothing(self) -> bool:
        """Two shots differ by more, even when nothing moved, because of the noise of the camera."""
        return self.is_small() and self.fine <= 1 and self.rough <= 1


def make_look(preview: Image.Image, profile: bytes | None) -> Look:
    if max(preview.size) < SMALLEST:
        return Look(None)
    small = in_same_colours(resize(preview, scaled(preview.size, 320)), profile)
    light = pixels(small.convert("L"))
    if float((squares(light, 16).std(axis=(1, 3)) > 4).mean()) < LEAST_DETAIL:
        return Look(None)
    box = Image.Resampling.BOX
    return Look(resize(small, (SQUARES, SQUARES), box).tobytes())


def warm_up() -> None:
    """Loads everything that the first look needs, for processes that may not open files later."""
    noise = np.random.default_rng(1).integers(0, 255, (SMALLEST, SMALLEST, 3), dtype=np.uint8)
    profile = ImageCms.ImageCmsProfile(USUAL_COLOURS).tobytes()
    make_look(Image.fromarray(noise), profile)


def compare(one: Image.Image, other: Image.Image) -> Difference:
    """Takes two previews. They have to have the same proportions."""
    # Before anything gets smaller, as in a program that converts photos. Otherwise vivid colours,
    # which the other profile does not have, would come out differently.
    images = (in_same_colours(image, image.info.get("icc_profile")) for image in (one, other))
    small, large = sorted(images, key=lambda image: max(image.size))
    # Both have to lose the same detail on the way to the same size.
    if large.size != small.size:
        large = resize(large, small.size, Image.Resampling.LANCZOS)
    size = scaled(small.size, min(640, max(small.size) // 2))
    first, second = (pixels(resize(image, size).convert("YCbCr")) for image in (small, large))
    difference = first - second
    light, colour = difference[..., 0], difference[..., 1:]
    return Difference(
        light=float(abs(light.mean())),
        colour=float(np.abs(colour.mean(axis=(0, 1))).max()),
        fine=largest(light, 4),
        coarse=largest(light, 8),
        tint=max(largest(colour[..., 0], 16), largest(colour[..., 1], 16)),
        rough=math.sqrt(float(squares(light * light, 8).mean(axis=(1, 3)).max())),
    )


def scaled(size: tuple[int, int], long_side: int) -> tuple[int, int]:
    scale = long_side / max(size)
    return max(1, round(size[0] * scale)), max(1, round(size[1] * scale))


def resize(
    image: Image.Image,
    size: tuple[int, int],
    how: Image.Resampling = Image.Resampling.HAMMING,
) -> Image.Image:
    return image.resize(size, how)  # pyright: ignore[reportUnknownMemberType]


def in_same_colours(image: Image.Image, profile: bytes | None) -> Image.Image:
    """iPhones save colours in another way than most programs that convert their photos."""
    if not profile:
        return image
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        converted = ImageCms.profileToProfile(image, source, USUAL_COLOURS)
    except ImageCms.PyCMSError, OSError, ValueError, TypeError:  # damaged, or for other colours
        return image
    return converted or image


def pixels(image: Image.Image) -> Pixels:
    return np.asarray(image, dtype=np.float32)


def squares(values: Pixels, side: int) -> NDArray[Any]:
    rows, columns = values.shape[0] // side, values.shape[1] // side
    return values[: rows * side, : columns * side].reshape(rows, side, columns, side)


def largest(values: Pixels, side: int) -> float:
    return float(np.abs(squares(values, side).mean(axis=(1, 3))).max(initial=0))
