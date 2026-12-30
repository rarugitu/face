from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from face_prototype.photos import UNREADABLE, find_photos, read_photo

RED, BLUE = (255, 0, 0), (0, 0, 255)

# How the upright picture has to be stored for each orientation value to turn it back upright.
STORED_AS = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}


def upright_picture() -> Image.Image:
    """Wide, and red only in the top left corner, so any wrong turn or mirroring shows."""
    picture = Image.new("RGB", (80, 40), BLUE)
    picture.paste(RED, (0, 0, 40, 20))
    return picture


def is_red(pixel: np.ndarray) -> bool:
    blue, _, red = (int(value) for value in pixel)
    return red > 200 and blue < 60


@pytest.mark.parametrize("orientation", STORED_AS)
def test_photos_are_turned_upright(tmp_path: Path, orientation: int):
    picture = upright_picture()
    if (change := STORED_AS[orientation]) is not None:
        picture = picture.transpose(change)
    exif = Image.Exif()
    exif[0x0112] = orientation
    picture.save(tmp_path / "photo.jpg", exif=exif, quality=95)

    photo = read_photo(tmp_path / "photo.jpg")
    assert photo.shape == (40, 80, 3)
    assert is_red(photo[5, 10])
    assert not any(is_red(photo[y, x]) for y, x in [(5, 70), (35, 10), (35, 70)])


@pytest.mark.parametrize("name", ["a.jpg", "a.png", "a.webp", "a.heic"])
def test_every_format_can_be_read(tmp_path: Path, name: str):
    upright_picture().save(tmp_path / name)
    photo = read_photo(tmp_path / name)
    assert photo.shape == (40, 80, 3)
    assert is_red(photo[5, 10])


def test_see_through_pictures_can_be_read(tmp_path: Path):
    Image.new("RGBA", (20, 10), (255, 0, 0, 128)).save(tmp_path / "a.png")
    assert read_photo(tmp_path / "a.png").shape == (10, 20, 3)


@pytest.mark.parametrize("content", [b"", b"not a photo", b"\x89PNG\r\n\x1a\nbroken"])
def test_damaged_files_are_reported_as_unreadable(tmp_path: Path, content: bytes):
    (tmp_path / "a.png").write_bytes(content)
    with pytest.raises(UNREADABLE):
        read_photo(tmp_path / "a.png")


def test_unreasonably_large_photos_are_reported_as_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    upright_picture().save(tmp_path / "a.png")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(UNREADABLE):
        read_photo(tmp_path / "a.png")


def test_finds_only_supported_photos_outside_system_folders(tmp_path: Path):
    wanted = ["IMG_1.HEIC", "trip/b.jpg", "trip/day 2/c.webp"]
    other = [
        "notes.txt",
        "clip.mov",
        ".hidden/d.jpg",
        "@eaDir/e.jpg",
        "#recycle/f.jpg",
        "trip/.g.jpg",
    ]
    for name in wanted + other:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert {str(p.relative_to(tmp_path)) for p in find_photos(tmp_path)} == set(wanted)
