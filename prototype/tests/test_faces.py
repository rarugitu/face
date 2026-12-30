import numpy as np
import pytest

from face_prototype.faces import (
    EXPECTED_POINTS,
    FACE_SIZE,
    Face,
    align,
    best_fit,
    crop,
    overlap,
    remove_repeats,
)


def face(left: float, top: float, size: float, confidence: float = 0.9) -> Face:
    points = EXPECTED_POINTS / FACE_SIZE * size + [left, top]
    return Face((left, top, size, size), points, confidence)


def apply(change: np.ndarray, points: np.ndarray) -> np.ndarray:
    return points @ change[:, :2].T + change[:, 2]


@pytest.mark.parametrize("degrees", [0, 30, 90, 180, -120])
def test_best_fit_undoes_turning_scaling_and_moving(degrees: float):
    angle = np.radians(degrees)
    turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    changed = 3.5 * EXPECTED_POINTS @ turn.T + [400, -20]
    np.testing.assert_allclose(
        apply(best_fit(changed, EXPECTED_POINTS), changed), EXPECTED_POINTS, atol=1e-6
    )


def test_best_fit_never_mirrors():
    mirrored = EXPECTED_POINTS * [-1, 1]
    assert np.linalg.det(best_fit(mirrored, EXPECTED_POINTS)[:, :2]) > 0


def test_align_puts_the_face_in_the_expected_place():
    photo = np.zeros((500, 500, 3), dtype=np.uint8)
    found = face(100, 150, 224)
    x, y = found.points[0].round().astype(int)
    photo[y - 4 : y + 5, x - 4 : x + 5] = 255
    aligned = align(photo, found)
    assert aligned.shape == (FACE_SIZE, FACE_SIZE, 3)
    left_eye_x, left_eye_y = EXPECTED_POINTS[0].round().astype(int)
    assert aligned[left_eye_y, left_eye_x].min() > 200


def test_the_same_face_is_kept_once_and_the_most_certain_wins():
    kept = remove_repeats([face(10, 10, 100, 0.8), face(12, 11, 98, 0.95), face(300, 10, 100, 0.7)])
    assert [f.confidence for f in kept] == [0.95, 0.7]


def test_overlap():
    assert overlap(face(0, 0, 10), face(0, 0, 10)) == 1
    assert overlap(face(0, 0, 10), face(5, 0, 10)) == pytest.approx(1 / 3)
    assert overlap(face(0, 0, 10), face(10, 0, 10)) == 0


@pytest.mark.parametrize("place", [(-20, -20), (380, 280), (150, 100)])
def test_crop_stays_inside_the_photo(place: tuple[float, float]):
    picture = crop(np.zeros((300, 400, 3), dtype=np.uint8), face(*place, 60))
    assert max(picture.shape[:2]) == 200
