import contextlib
import hashlib
import io
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import ExifTags, Image, ImageCms

from face import movies, photos
from face.photos import SkippedPhoto, SkipReason, load, make_preview, read, sort_names

FORMATS = ["JPEG", "PNG", "WEBP", "HEIF"]
UPRIGHT_SIZE = (128, 64)


def upright_picture() -> Image.Image:
    """Blue, with a red corner at the top left."""
    picture = Image.new("RGB", UPRIGHT_SIZE, "blue")
    picture.paste("red", (0, 0, 64, 32))
    return picture


def is_upright(picture: Image.Image) -> bool:
    def is_red(x: int, y: int) -> bool:
        color = picture.getpixel((x, y))
        assert isinstance(color, tuple)
        return color[0] > 200 and color[2] < 60

    corners = [is_red(x, y) for y in (16, 48) for x in (32, 96)]
    return picture.size == UPRIGHT_SIZE and corners == [True, False, False, False]


def save(picture: Image.Image, format: str, exif: Image.Exif | None = None, **options: object):
    file = io.BytesIO()
    details = {"exif": exif.tobytes()} if exif else {}
    picture.save(file, format, **details, **options)
    return file.getvalue()


def details(
    *,
    rotation: int = 1,
    taken: str | None = None,
    edited: str | None = None,
    gps: dict[int, object] | None = None,
) -> Image.Exif:
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = rotation
    if edited:
        exif[ExifTags.Base.DateTime] = edited
    if taken:
        exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = taken
    if gps:
        exif.get_ifd(ExifTags.IFD.GPSInfo).update(gps)
    return exif


def reason_for(data: bytes) -> SkipReason:
    with pytest.raises(SkippedPhoto) as skipped:
        read(data)
    return skipped.value.reason


# A3: formats


@pytest.mark.parametrize("format", FORMATS)
def test_reads_each_format(format: str):
    data = save(upright_picture(), format)
    photo = read(data)
    assert photo.image.mode == "RGB"
    assert is_upright(photo.image)
    assert photo.content_hash == hashlib.sha256(data).digest()


def test_reads_jpegs_that_hold_a_second_picture():
    """Many phones store these, for example with a depth image."""
    picture = upright_picture()
    assert is_upright(read(save(picture, "MPO", save_all=True, append_images=[picture])).image)


def test_transparent_parts_become_white():
    picture = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    assert read(save(picture, "PNG")).image.getpixel((0, 0)) == (255, 255, 255)


def all_at_once(picture: Image.Image) -> Image.Image:
    """What `put_on_white` does in strips."""
    white = Image.new("RGBA", picture.size, "white")
    return Image.alpha_composite(white, picture.convert("RGBA")).convert("RGB")


@pytest.mark.parametrize("mode", ["RGBA", "LA", "PA", "P", "P with one color", "RGB", "L", "1"])
def test_removing_transparency_in_strips_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, mode: str
):
    # Every color meets every transparency somewhere.
    colors = [Image.linear_gradient("L").rotate(90 * turn) for turn in range(3)]
    picture = Image.merge("RGBA", (*colors, Image.radial_gradient("L")))
    if mode == "P":
        picture = picture.quantize(200)
    elif mode == "P with one color":
        picture = picture.convert("RGB").quantize(200)
        picture.info["transparency"] = 3
    elif mode != "RGBA":
        picture = picture.convert(mode)
        if mode in {"RGB", "L", "1"}:  # one color that stands for transparent
            picture.info["transparency"] = picture.getpixel((100, 100))
    expected = all_at_once(picture).tobytes()
    for strip in (1, 256 * 7, 256 * 1000):
        monkeypatch.setattr(photos, "STRIP", strip)
        assert photos.put_on_white(picture).tobytes() == expected


@pytest.mark.skipif(sys.platform != "linux", reason="Docker runs Linux")
def test_removing_transparency_takes_little_memory():
    """The picture and its result, with 4 bytes for a pixel each. It once took 5 of these."""
    code = (
        "import io\n"
        "from pathlib import Path\n"
        "from PIL import Image\n"
        "from face import photos\n"
        "file = io.BytesIO()\n"
        "Image.new('LA', (5000, 4000)).save(file, 'PNG', compress_level=1)\n"
        "def most():\n"
        "    lines = Path('/proc/self/status').read_text().splitlines()\n"
        "    return next(int(line.split()[1]) * 1024 for line in lines if 'VmHWM' in line)\n"
        "before = most()\n"
        "photos.read(file.getvalue())\n"
        "print((most() - before) / 20_000_000)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, check=True)
    assert 3 < float(result.stdout) < 10


def test_photos_with_16_bits_per_color_keep_their_brightness():
    picture = Image.new("I;16", (8, 8), 128 * 256)
    assert read(save(picture, "PNG")).image.getpixel((0, 0)) == (128, 128, 128)


def test_reads_photos_with_print_colors():
    picture = upright_picture().convert("CMYK")
    assert is_upright(read(save(picture, "JPEG")).image)


# A4: rotation

# What the file holds, for each rotation, so that the photo is upright after turning it.
STORED = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}


@pytest.mark.parametrize("rotation", STORED)
@pytest.mark.parametrize("format", FORMATS)
def test_turns_photos_upright(format: str, rotation: int):
    turn = STORED[rotation]
    stored = upright_picture() if turn is None else upright_picture().transpose(turn)
    assert is_upright(read(save(stored, format, details(rotation=rotation))).image)


# Date and place


@pytest.mark.parametrize("format", FORMATS)
def test_reads_when_and_where_a_photo_was_taken(format: str):
    exif = details(
        taken="2023:07:01 12:30:05",
        gps={1: "N", 2: (50.0, 3.0, 41.148), 3: "E", 4: (19.0, 56.0, 11.688)},
    )
    photo = read(save(upright_picture(), format, exif))
    assert photo.taken_at == datetime(2023, 7, 1, 12, 30, 5)
    assert photo.coordinates == pytest.approx((50.06143, 19.93658), abs=1e-5)


def test_south_and_west_are_negative():
    exif = details(gps={1: "S", 2: (22.0, 54.0, 0.0), 3: "W", 4: (43.0, 12.0, 0.0)})
    assert read(save(upright_picture(), "JPEG", exif)).coordinates == pytest.approx((-22.9, -43.2))


@pytest.mark.parametrize("taken", [None, "0000:00:00 00:00:00", "    :  :     :  :  ", "2023"])
def test_a_missing_date_is_not_guessed(taken: str | None):
    exif = details(taken=taken, edited="2024:01:01 10:00:00")
    assert read(save(upright_picture(), "JPEG", exif)).taken_at is None


@pytest.mark.parametrize(
    "gps",
    [
        {},
        {1: "N", 2: (50.0, 3.0, 0.0)},
        {1: "N", 2: (0.0, 0.0, 0.0), 3: "E", 4: (0.0, 0.0, 0.0)},
        {1: "N", 2: (95.0, 0.0, 0.0), 3: "E", 4: (19.0, 0.0, 0.0)},
        {1: "N", 2: (50.0, 0.0), 3: "E", 4: (19.0, 0.0)},
    ],
)
def test_missing_or_impossible_places_are_left_out(gps: dict[int, object]):
    assert read(save(upright_picture(), "JPEG", details(gps=gps))).coordinates is None


def test_damaged_details_do_not_hide_the_photo():
    good = save(upright_picture(), "JPEG", details(taken="2023:07:01 12:30:05"))
    start = good.index(b"Exif\0\0") + 6
    photo = read(good[:start] + b"\xff" * 20 + good[start + 20 :])
    assert is_upright(photo.image)
    assert photo.taken_at is None


# A5: skipped files


@pytest.mark.parametrize("format", FORMATS)
def test_cut_off_photos_are_damaged(format: str):
    noise = Image.effect_noise((200, 200), 80).convert("RGB")
    data = save(noise, format)
    assert reason_for(data[: len(data) // 2]) == SkipReason.DAMAGED


@pytest.mark.parametrize("data", [b"", bytes(1000)])
def test_empty_files_are_damaged(data: bytes):
    assert reason_for(data) == SkipReason.DAMAGED


@pytest.mark.parametrize("data", [b"<html>not a photo</html>", save(upright_picture(), "GIF")])
def test_other_files_with_the_name_of_a_photo_are_unsupported(data: bytes):
    assert reason_for(data) == SkipReason.UNSUPPORTED


def test_enormous_photos_are_refused_before_reading_them(monkeypatch: pytest.MonkeyPatch):
    data = save(upright_picture(), "PNG")
    monkeypatch.setattr(photos, "MAX_PIXELS", 128 * 64 - 1)
    assert reason_for(data) == SkipReason.TOO_LARGE


@pytest.mark.filterwarnings("ignore::UserWarning")  # Pillow remarks on the damage
@pytest.mark.parametrize("format", FORMATS)
def test_random_damage_never_stops_the_scanner(format: str):
    good = save(upright_picture(), format, details(rotation=6, taken="2023:07:01 12:30:05"))
    chance = random.Random(1)
    for _ in range(150):
        data = bytearray(good)
        for _ in range(chance.randint(1, 20)):
            data[chance.randrange(len(data))] = chance.randrange(256)
        with contextlib.suppress(SkippedPhoto):
            read(bytes(data))


def test_loads_a_file(tmp_path: Path):
    (tmp_path / "a.jpg").write_bytes(b"content")
    assert load(tmp_path / "a.jpg") == b"content"


def test_files_that_may_not_be_opened(tmp_path: Path):
    path = tmp_path / "a.jpg"
    path.touch(mode=0)
    with pytest.raises(SkippedPhoto) as skipped:
        load(path)
    assert skipped.value.reason == SkipReason.NO_ACCESS


def test_files_that_are_too_large(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(photos, "MAX_BYTES", 10)
    (tmp_path / "a.jpg").write_bytes(bytes(11))
    with pytest.raises(SkippedPhoto) as skipped:
        load(tmp_path / "a.jpg")
    assert skipped.value.reason == SkipReason.TOO_LARGE


def test_a_vanished_file_is_not_the_photos_fault(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load(tmp_path / "gone.jpg")


def test_the_video_half_of_a_live_photo_is_left_out():
    names = ["IMG_1.HEIC", "IMG_1.MOV", "IMG_2.jpg", "img_2.mov", "IMG_3.MOV"]
    assert sort_names(names) == (["IMG_1.HEIC", "IMG_2.jpg", "IMG_3.MOV"], [])


def test_movies_are_found_by_their_names():
    names = ["a.mov", "b.MP4", "c.m4v", "d.avi", "e.mkv"]
    assert sort_names(names) == (["a.mov", "b.MP4", "c.m4v"], ["d.avi", "e.mkv"])
    assert photos.MOVIE_ENDINGS == movies.MOVIE_ENDINGS  # written down twice, see photos.py


def test_helper_files_are_left_out_and_unsupported_files_are_listed():
    names = [".DS_Store", "._a.jpg", "Thumbs.db", "a.AAE", "a.JPEG", "b.webp", "c.CR2", "notes.txt"]
    assert sort_names(names) == (["a.JPEG", "b.webp"], ["c.CR2", "notes.txt"])


# Previews


@pytest.mark.parametrize(
    ("size", "expected"),
    [((4032, 3024), (1280, 960)), ((300, 3000), (128, 1280)), ((640, 480), (640, 480))],
)
def test_previews_are_small_and_never_enlarged(size: tuple[int, int], expected: tuple[int, int]):
    with Image.open(io.BytesIO(make_preview(Image.new("RGB", size)))) as preview:
        assert (preview.format, preview.size) == ("JPEG", expected)


def test_previews_hold_no_date_or_place():
    exif = details(rotation=6, taken="2023:07:01 12:30:05", gps={1: "N", 2: (50.0, 3.0, 0.0)})
    with Image.open(
        io.BytesIO(make_preview(read(save(upright_picture(), "JPEG", exif)).image))
    ) as preview:
        assert dict(preview.getexif()) == {}


def test_previews_keep_the_color_profile():
    srgb = ImageCms.createProfile("sRGB")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    profile = ImageCms.ImageCmsProfile(srgb).tobytes()  # pyright: ignore[reportUnknownArgumentType]
    photo = read(save(upright_picture(), "JPEG", icc_profile=profile))
    with Image.open(io.BytesIO(make_preview(photo.image))) as preview:
        assert preview.info["icc_profile"] == profile


@pytest.mark.parametrize("more", [{}, {"lossless": True}, {"exif": b"Exif\0\0II*\0\x08\0\0\0\0\0"}])
def test_the_size_of_a_webp_is_known_before_it_is_opened(more: dict[str, Any]):
    file = io.BytesIO()
    Image.new("RGB", (301, 47), "blue").save(file, "WEBP", **more)
    assert photos.pixels_of_webp(file.getvalue()) == 301 * 47
    assert photos.pixels_of_webp(file.getvalue()[:20]) == 0
