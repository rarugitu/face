"""Finds faces with YuNet and turns each one into a small upright picture for the face models."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from face_prototype.photos import Pixels

# YuNet handles faces from about 10 to 300 pixels. Looking at a large and a small copy of each
# photo covers both distant faces and close-ups.
LONG_SIDES = (1600, 400)
MIN_CONFIDENCE = 0.7
MAX_OVERLAP = 0.4

FACE_SIZE = 112
# Where both face models expect the eyes, nose and mouth corners, from left to right in the picture.
EXPECTED_POINTS = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ]
)


@dataclass(frozen=True)
class Face:
    """Positions are in pixels of the upright photo."""

    box: tuple[float, float, float, float]  # left, top, width, height
    points: NDArray[np.float64]  # both eyes, nose, both mouth corners
    confidence: float


class FaceFinder:
    def __init__(self, model: Path) -> None:
        self._yunet = cv2.FaceDetectorYN.create(
            str(model), "", (320, 320), score_threshold=MIN_CONFIDENCE
        )

    def find(self, photo: Pixels) -> list[Face]:
        long_side = max(photo.shape[:2])
        # Never enlarge. Small photos are only looked at once.
        scales = {min(1.0, side / long_side) for side in LONG_SIDES}
        return remove_repeats([face for scale in scales for face in self._find_at(photo, scale)])

    def _find_at(self, photo: Pixels, scale: float) -> list[Face]:
        height, width = (max(1, round(side * scale)) for side in photo.shape[:2])
        resized = cv2.resize(photo, (width, height), interpolation=cv2.INTER_AREA)
        self._yunet.setInputSize((width, height))
        _, rows = self._yunet.detect(resized)
        if rows is None:
            return []
        return [
            Face(
                box=(row[0], row[1], row[2], row[3]),
                points=np.array(row[4:14]).reshape(5, 2),
                confidence=row[14],
            )
            for row in (np.append(r[:14] / scale, r[14]).tolist() for r in rows)
        ]


def remove_repeats(faces: list[Face]) -> list[Face]:
    """Keep the most certain of any faces that cover the same spot."""
    kept: list[Face] = []
    for face in sorted(faces, key=lambda f: -f.confidence):
        if all(overlap(face, other) <= MAX_OVERLAP for other in kept):
            kept.append(face)
    return kept


def overlap(a: Face, b: Face) -> float:
    """The shared area of two boxes, as a share of the area they cover together."""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a.box, b.box
    width = min(ax + aw, bx + bw) - max(ax, bx)
    height = min(ay + ah, by + bh) - max(ay, by)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / (aw * ah + bw * bh - shared)


def align(photo: Pixels, face: Face) -> Pixels:
    """Turn, scale and move the face so its features are where the models expect them."""
    return np.asarray(
        cv2.warpAffine(photo, best_fit(face.points, EXPECTED_POINTS), (FACE_SIZE, FACE_SIZE)),
        dtype=np.uint8,
    )


def best_fit(source: NDArray[np.float64], target: NDArray[np.float64]) -> NDArray[np.float64]:
    """The turn, scale and move that bring `source` closest to `target` (Umeyama, 1991)."""
    source_mean, target_mean = source.mean(axis=0), target.mean(axis=0)
    source_centred, target_centred = source - source_mean, target - target_mean
    u, stretch, vt = np.linalg.svd(target_centred.T @ source_centred)
    sign = np.array([1.0, np.sign(np.linalg.det(u @ vt))])  # never mirror a face
    rotation = (u * sign) @ vt
    scale = (stretch * sign).sum() / (source_centred**2).sum()
    return np.column_stack([scale * rotation, target_mean - scale * rotation @ source_mean])


def crop(photo: Pixels, face: Face, size: int = 200) -> Pixels:
    """The face with some surroundings, so that a person can recognise it."""
    left, top, width, height = face.box
    half = max(width, height) * 0.8
    middle_x, middle_y = left + width / 2, top + height / 2
    y0, y1 = max(0, int(middle_y - half)), min(photo.shape[0], int(middle_y + half) + 1)
    x0, x1 = max(0, int(middle_x - half)), min(photo.shape[1], int(middle_x + half) + 1)
    piece = photo[y0:y1, x0:x1]
    scale = size / max(piece.shape[:2])
    shape = (max(1, round(piece.shape[1] * scale)), max(1, round(piece.shape[0] * scale)))
    return np.asarray(cv2.resize(piece, shape, interpolation=cv2.INTER_AREA), dtype=np.uint8)
