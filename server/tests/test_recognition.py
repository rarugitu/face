"""Runs the real models. `make face-models` downloads them for this."""

import io
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageEnhance

from face.opencv_faces import EXPECTED_POINTS, best_fit
from face.recognition import FoundFace, Recognizer, load

SERVER = Path(__file__).parents[1]
MODELS = SERVER / ".models"

Box = tuple[float, float, float, float]  # left, top, right, bottom
FACE_IN_PORTRAIT: Box = (182, 62, 270, 176)  # in pixels of the fixture, which is 512 by 512


@pytest.fixture(scope="module")
def recognizer() -> Recognizer:
    assert MODELS.exists(), 'The face models are missing. Run "make face-models" first.'
    return load(MODELS)


@pytest.fixture(scope="module")
def portrait() -> Image.Image:
    with Image.open(SERVER / "tests/fixtures/astronaut.jpg") as image:
        return image.convert("RGB")


def resized(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    return image.resize(size)  # pyright: ignore[reportUnknownMemberType]


def similarity(a: FoundFace, b: FoundFace) -> float:
    return math.sumprod(a.vector, b.vector)


def shared(face: FoundFace, size: tuple[int, int], expected: Box) -> float:
    """The area shared by a face and the expected box in pixels, as a share of their total area."""
    width, height = size
    a = (face.left * width, face.top * height, face.right * width, face.bottom * height)
    across = min(a[2], expected[2]) - max(a[0], expected[0])
    down = min(a[3], expected[3]) - max(a[1], expected[1])
    both = max(across, 0) * max(down, 0)
    areas = [(box[2] - box[0]) * (box[3] - box[1]) for box in (a, expected)]
    return both / (sum(areas) - both)


def assert_can_be_stored(face: FoundFace) -> None:
    """The same rules as the checks in tables.py."""
    assert 0 <= face.left < face.right <= 1
    assert 0 <= face.top < face.bottom <= 1
    assert len(face.landmarks) == 10
    assert all(math.isfinite(value) for value in face.landmarks)
    assert 0 < face.confidence <= 1
    assert len(face.vector) == 128
    assert math.hypot(*face.vector) == pytest.approx(1)  # pyright: ignore[reportUnknownMemberType]


def test_finds_an_upright_face(recognizer: Recognizer, portrait: Image.Image) -> None:
    (face,) = recognizer.find(portrait)
    assert_can_be_stored(face)
    assert shared(face, portrait.size, FACE_IN_PORTRAIT) > 0.8
    eye, other_eye, nose, mouth, other_mouth = zip(
        face.landmarks[::2], face.landmarks[1::2], strict=True
    )
    assert face.left < eye[0] < nose[0] < other_eye[0] < face.right
    assert mouth[0] < other_mouth[0]
    assert face.top < max(eye[1], other_eye[1]) < nose[1] < min(mouth[1], other_mouth[1])
    assert recognizer.model == "sface_2021dec"


def test_finds_every_face_of_a_group(recognizer: Recognizer, portrait: Image.Image) -> None:
    group = Image.new("RGB", (4000, 3000), "gray")
    expected: list[Box] = []
    # The faces are between 35 and 530 pixels wide.
    for x, y, size in [
        *((0, 0, 200), (300, 0, 300), (700, 0, 400), (1200, 0, 500), (1800, 0, 800)),
        *((0, 900, 1200), (1300, 900, 600), (3000, 100, 250), (3500, 100, 350)),
        (1900, 900, 2048),
    ]:
        group.paste(resized(portrait, (size, size)), (x, y))
        left, top, right, bottom = (side * size / 512 for side in FACE_IN_PORTRAIT)
        expected.append((x + left, y + top, x + right, y + bottom))

    faces = recognizer.find(group)

    assert len(faces) == len(expected)
    for box in expected:
        (face,) = [face for face in faces if shared(face, group.size, box) > 0.6]
        assert_can_be_stored(face)


@pytest.mark.parametrize(
    ("side", "box"),
    [
        ("left", (215, 0, 512, 512)),
        ("top", (0, 95, 512, 512)),
        ("right", (0, 0, 240, 512)),
        ("bottom", (0, 0, 512, 155)),
    ],
)
def test_keeps_a_face_at_the_edge_inside_the_photo(
    recognizer: Recognizer, portrait: Image.Image, side: str, box: tuple[int, int, int, int]
) -> None:
    (face,) = recognizer.find(portrait.crop(box))
    assert_can_be_stored(face)
    edges = {"left": face.left, "top": face.top, "right": face.right, "bottom": face.bottom}
    assert edges[side] == (0 if side in {"left", "top"} else 1)


def test_other_versions_of_a_picture_give_similar_vectors(
    recognizer: Recognizer, portrait: Image.Image
) -> None:
    (face,) = recognizer.find(portrait)
    file = io.BytesIO()
    resized(portrait, (300, 300)).save(file, "JPEG", quality=50)
    versions = {
        "small": Image.open(file).convert("RGB"),
        "dark": ImageEnhance.Brightness(portrait).enhance(0.5),
        "turned": portrait.rotate(15),
    }
    for name, version in versions.items():
        (other,) = recognizer.find(version)
        assert similarity(face, other) > 0.8, name


def test_gives_the_same_result_as_the_prototype(
    recognizer: Recognizer, portrait: Image.Image
) -> None:
    """The matching limits come from the prototype. Swapped colours, for example, would look fine
    in every other test."""
    (face,) = recognizer.find(portrait)
    assert face.confidence == pytest.approx(0.9326, abs=0.002)  # pyright: ignore[reportUnknownMemberType]
    expected = (0.0100, -0.1241, 0.1190, 0.1505)
    assert face.vector[:4] == pytest.approx(expected, abs=0.005)  # pyright: ignore[reportUnknownMemberType]


def test_finds_nothing_without_faces(recognizer: Recognizer) -> None:
    noise = Image.effect_noise((900, 700), 60).convert("RGB")
    for picture in (noise, Image.new("RGB", (900, 700), "white"), Image.new("RGB", (900, 700))):
        assert recognizer.find(picture) == []


@pytest.mark.parametrize("size", [(1, 1), (2, 3), (1, 5000), (5000, 1), (40000, 20)])
def test_accepts_unusual_sizes(recognizer: Recognizer, size: tuple[int, int]) -> None:
    assert recognizer.find(Image.new("RGB", size, "gray")) == []


def test_finds_a_face_in_a_very_wide_picture(recognizer: Recognizer, portrait: Image.Image) -> None:
    panorama = Image.new("RGB", (36000, 2048), "gray")
    panorama.paste(resized(portrait, (2048, 2048)), (33900, 0))
    (face,) = recognizer.find(panorama)
    assert_can_be_stored(face)
    assert similarity(face, recognizer.find(portrait)[0]) > 0.5


def test_points_in_one_place_give_no_alignment() -> None:
    assert best_fit(np.full((5, 2), 7.0), EXPECTED_POINTS) is None


def test_says_which_model_is_missing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=r"yunet_2023mar\.onnx"):
        load(tmp_path)


@pytest.mark.parametrize("program", ["app", "scanner"])
def test_the_server_does_not_load_opencv_and_nobody_loads_ffmpeg(program: str) -> None:
    """Only the process that reads one movie does, without any rights."""
    code = f"import sys, face.{program}, face.recognition; "
    code += "sys.exit(bool({'cv2', 'av'} & sys.modules.keys()))"
    subprocess.run([sys.executable, "-c", code], check=True)
