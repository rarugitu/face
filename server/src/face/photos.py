"""Reads photos: the upright picture, when and where it was taken, and a small preview.

Works on the bytes of a file and never writes to it. Damaged photos are expected here, and lead to
a SkippedPhoto that says why.
"""

import hashlib
import io
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePath

from PIL import ExifTags, Image, MpoImagePlugin, UnidentifiedImageError, WebPImagePlugin
from pillow_heif import register_heif_opener  # pyright: ignore[reportUnknownVariableType]

register_heif_opener()
# Pillow would load these when a photo first needs them. For WebP and HEIC, it would then load all
# of its many other decoders too.
assert MpoImagePlugin and WebPImagePlugin  # noqa: S101

PHOTO_ENDINGS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
# The same as in movies.py, which the server cannot ask, because that would load FFmpeg into it.
MOVIE_ENDINGS = {".mov", ".mp4", ".m4v"}
# The movie half of a Live Photo takes about 3 seconds and a few megabytes. Anything beyond these is
# a movie that only has the name of a photo, because cameras start counting again.
LONGEST_HALF = 5000  # thousandths of a second
LARGEST_HALF = 20 * 1024**2  # bytes, for movies that nobody has opened yet
# Files that come with photos but were never meant to be looked at.
HELPER_FILES = {"thumbs.db", "desktop.ini"}
HELPER_ENDINGS = {".aae", ".xmp"}

# Only these decoders are used, whatever the file claims to be. Every other one is a needless risk.
FORMATS = ("JPEG", "PNG", "WEBP", "HEIF")

MAX_BYTES = 300 * 1024**2
MAX_PIXELS = 200_000_000  # the largest phone cameras
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

STRIP = 1_000_000  # pixels to put on a white background at once
PREVIEW_SIZE = 1280
FACE_SIZE = 256  # the largest picture of one face, enough for lists on sharp screens
FACE_MARGIN = 0.3  # of the face, on each side

# How to turn a photo upright, for each rotation that EXIF can store. 1 is upright already.
TURNS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


class SkipReason(StrEnum):
    """Stored in the database. The web interface turns these into sentences."""

    UNSUPPORTED = "unsupported"
    DAMAGED = "damaged"
    TOO_LARGE = "too large"
    NO_ACCESS = "no access"
    FAILED = "failed"  # several times, for a reason that nobody foresaw, such as too little memory


class SkippedPhoto(Exception):  # noqa: N818  # not an error, but a normal outcome
    def __init__(self, reason: SkipReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True)
class Photo:
    content_hash: bytes
    image: Image.Image  # upright, in RGB
    taken_at: datetime | None  # what the camera's clock showed, without a time zone
    coordinates: tuple[float, float] | None  # latitude and longitude


def sort_names(names: Iterable[str]) -> tuple[list[str], list[str]]:
    """Splits the file names of one folder into photos and movies, and unsupported files.

    Leaves out what nobody would call a skipped photo: hidden files, helper files, and the movie
    halves of Live Photos.
    """
    visible = sorted(name for name in names if not name.startswith("."))
    halves = live_halves(visible)
    supported: list[str] = []
    unsupported: list[str] = []
    for name in visible:
        path = PurePath(name.lower())
        if path.suffix in PHOTO_ENDINGS | MOVIE_ENDINGS:
            if name not in halves:
                supported.append(name)
        elif path.name not in HELPER_FILES and path.suffix not in HELPER_ENDINGS:
            unsupported.append(name)
    return supported, unsupported


def live_halves(names: Iterable[str]) -> set[str]:
    """What can be the movie halves of Apple's Live Photos in one folder. Each is called like its
    photo. Whoever calls this has to leave out those that are too large."""
    paths = {name: PurePath(name.lower()) for name in names if not name.startswith(".")}
    photos = {path.stem for path in paths.values() if path.suffix in PHOTO_ENDINGS}
    return {name for name, path in paths.items() if path.suffix == ".mov" and path.stem in photos}


def load(path: Path) -> bytes:
    """The bytes of a file. Other errors, such as a NAS that is off, are not the photo's fault."""
    try:
        with path.open("rb") as file:
            data = file.read(MAX_BYTES + 1)
    except PermissionError as error:
        raise SkippedPhoto(SkipReason.NO_ACCESS) from error
    if len(data) > MAX_BYTES:
        raise SkippedPhoto(SkipReason.TOO_LARGE)
    return data


def read(data: bytes) -> Photo:
    pixels = pixels_of_webp(data)
    try:
        if pixels > MAX_PIXELS:
            raise SkippedPhoto(SkipReason.TOO_LARGE)
        with Image.open(io.BytesIO(data), formats=FORMATS) as image:
            pixels = image.width * image.height
            if pixels > MAX_PIXELS:
                raise SkippedPhoto(SkipReason.TOO_LARGE)
            image.load()
            exif = read_exif(image)
            rgb = to_rgb(image)
        # Otherwise there are three copies of the picture while it is turned.
        del image
        upright = turn_upright(rgb, exif)
    except SkippedPhoto, MemoryError:
        raise
    except Image.DecompressionBombError as error:
        raise SkippedPhoto(SkipReason.TOO_LARGE) from error
    except UnidentifiedImageError as error:
        raise SkippedPhoto(why_unidentified(data)) from error
    except Exception as error:  # decoders fail in many different ways on damaged files
        # Not all of them say so when there was too little memory. Then there is none for this. The
        # one for WebP keeps the whole picture twice.
        bytes((8 if pixels_of_webp(data) else 4) * pixels)
        raise SkippedPhoto(SkipReason.DAMAGED) from error
    return Photo(
        content_hash=hashlib.sha256(data).digest(),
        image=upright,
        taken_at=read_date(exif),
        coordinates=read_coordinates(exif),
    )


def memory_needed(data: bytes) -> int:
    """About how many bytes it takes to scan this photo, without decoding it.

    Measured with photos of 12 to 200 megapixels, and then rounded up.
    """
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as image:
            pixels = image.width * image.height
            each = 16 if image.format == "WEBP" else 11
    except Exception:
        return 0  # reading it gives the reason
    return 0 if pixels > MAX_PIXELS else 100 * 1024**2 + len(data) + each * pixels


def warm_up() -> None:
    """Loads all that Pillow and Python otherwise load when a photo first needs it.

    For processes that may not open any file, not even their own, once a photo has arrived.
    """
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = "2000:01:01 00:00:00"
    exif.get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSLatitude] = (1.0, 1.0, 1.0)
    for mode, format in (("RGB", "JPEG"), ("P", "PNG"), ("RGBA", "WEBP")):
        file = io.BytesIO()
        Image.new(mode, (8, 8)).save(file, format, exif=exif.tobytes())
        make_preview(read(file.getvalue()).image)


def make_preview(image: Image.Image) -> bytes:
    """A small JPEG without the date, place or camera of the original."""
    return save_preview(shrink(image), image.info.get("icc_profile"))


def preview_size(width: int, height: int) -> tuple[int, int]:
    scale = min(1, PREVIEW_SIZE / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def shrink(image: Image.Image) -> Image.Image:
    resize = image.resize  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    return resize(preview_size(*image.size), Image.Resampling.LANCZOS, reducing_gap=2)


def save_preview(preview: Image.Image, colour_profile: bytes | None) -> bytes:
    file = io.BytesIO()
    preview.save(file, "JPEG", quality=82, icc_profile=colour_profile)
    return file.getvalue()


def make_face_picture(preview: Path, face: tuple[float, float, float, float]) -> bytes:
    """A small square JPEG around a face, given as left, top, right and bottom from 0 to 1.

    At the edge of the photo, the square moves inwards instead of getting an empty border. A small
    face gives a small picture, because making it larger here would not make it any clearer.
    """
    with Image.open(preview, formats=("JPEG",)) as image:
        left, top, right, bottom = (
            part * size for part, size in zip(face, image.size * 2, strict=True)
        )
        side = max(right - left, bottom - top) * (1 + 2 * FACE_MARGIN)
        side = min(max(1, round(side)), *image.size)
        x = min(max(0, round((left + right - side) / 2)), image.width - side)
        y = min(max(0, round((top + bottom - side) / 2)), image.height - side)
        square = image.crop((x, y, x + side, y + side))
        square.thumbnail((FACE_SIZE, FACE_SIZE), Image.Resampling.LANCZOS)
        file = io.BytesIO()
        square.save(file, "JPEG", quality=85, icc_profile=image.info.get("icc_profile"))
    return file.getvalue()


def pixels_of_webp(data: bytes) -> int:
    """From its first bytes, because without enough memory it cannot even be opened. Otherwise 0."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP" or len(data) < 30:
        return 0
    match data[12:16]:
        case b"VP8X":
            width, height = (1 + int.from_bytes(data[at : at + 3], "little") for at in (24, 27))
        case b"VP8L":
            sides = int.from_bytes(data[21:25], "little")
            width, height = 1 + (sides & 0x3FFF), 1 + (sides >> 14 & 0x3FFF)
        case b"VP8 ":
            width, height = (
                int.from_bytes(data[at : at + 2], "little") & 0x3FFF for at in (26, 28)
            )
        case _:
            return 0
    return width * height


def why_unidentified(data: bytes) -> SkipReason:
    """Tells a damaged photo from something else that has the name of a photo."""
    starts_like_a_photo = (
        data.startswith((b"\xff\xd8", b"\x89PNG"))
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or (data[4:8] == b"ftyp" and data[8:12] in {b"heic", b"heix", b"mif1", b"msf1"})
    )
    is_blank = not data.strip(b"\0")
    return SkipReason.DAMAGED if starts_like_a_photo or is_blank else SkipReason.UNSUPPORTED


def to_rgb(image: Image.Image) -> Image.Image:
    # The colour profile describes the original colours, so it only stays when those are kept.
    profile = image.info.get("icc_profile") if image.mode in {"RGB", "RGBA"} else None
    if image.mode.startswith("I;16"):
        brightness = image.point(lambda value: value / 256)  # pyright: ignore[reportUnknownMemberType]
        image = brightness.convert("L")
    has_transparency = image.has_transparency_data
    converted = put_on_white(image) if has_transparency else image.convert("RGB")
    converted.info = {"icc_profile": profile} if profile else {}
    return converted


def put_on_white(image: Image.Image) -> Image.Image:
    """In strips, because doing all at once takes three more copies of the whole picture."""
    result = Image.new("RGB", image.size)
    rows = max(1, STRIP // image.width)
    for top in range(0, image.height, rows):
        box = (0, top, image.width, min(top + rows, image.height))
        strip = image.crop(box).convert("RGBA")
        white = Image.new("RGBA", strip.size, "white")
        result.paste(Image.alpha_composite(white, strip).convert("RGB"), box)
    return result


def read_exif(image: Image.Image) -> Image.Exif:
    """Damaged details are no reason to skip a photo that can be seen."""
    try:
        return image.getexif()
    except Exception:
        return Image.Exif()


def read_part(exif: Image.Exif, part: ExifTags.IFD) -> dict[int, object]:
    try:
        return dict(exif.get_ifd(part))
    except Exception:
        return {}


def turn_upright(image: Image.Image, exif: Image.Exif) -> Image.Image:
    turn = TURNS.get(exif.get(ExifTags.Base.Orientation, 1))
    return image if turn is None else image.transpose(turn)


def read_date(exif: Image.Exif) -> datetime | None:
    """Only the moment the photo was taken. Never the date it was edited, scanned or copied."""
    value = read_part(exif, ExifTags.IFD.Exif).get(ExifTags.Base.DateTimeOriginal)
    parts = re.match(r"(\d{4})\D(\d\d)\D(\d\d)\D(\d\d)\D(\d\d)\D(\d\d)", str(value), re.ASCII)
    try:
        return datetime.strptime("".join(parts.groups()), "%Y%m%d%H%M%S") if parts else None
    except ValueError:  # such as 0000:00:00 00:00:00
        return None


def read_coordinates(exif: Image.Exif) -> tuple[float, float] | None:
    gps = read_part(exif, ExifTags.IFD.GPSInfo)
    latitude = to_degrees(gps.get(ExifTags.GPS.GPSLatitude), gps.get(ExifTags.GPS.GPSLatitudeRef))
    longitude = to_degrees(
        gps.get(ExifTags.GPS.GPSLongitude), gps.get(ExifTags.GPS.GPSLongitudeRef)
    )
    if latitude is None or longitude is None:
        return None
    if abs(latitude) > 90 or abs(longitude) > 180:
        return None
    if latitude == longitude == 0:  # what cameras write when they do not know
        return None
    return latitude, longitude


def to_degrees(value: object, direction: object) -> float | None:
    try:
        degrees, minutes, seconds = (float(part) for part in value)  # type: ignore[union-attr]
    except TypeError, ValueError, ZeroDivisionError:
        return None
    result = degrees + minutes / 60 + seconds / 3600
    if not math.isfinite(result):
        return None
    return -result if str(direction).strip("\0 ").upper() in {"S", "W"} else result
