"""Finds faces with YuNet and describes them with SFace. Both run in OpenCV, without a network.

Only the scanner, `example_worker.py` and `helper_worker.py` use this, through `face.recognition`.
The matching limits belong to exactly these steps, so changing a scale, a limit or the way a face is
lined up means measuring again and giving MODEL another name.
"""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from face.recognition import FoundFace

# Made by tools/get_face_models.py, which also knows where they come from.
YUNET_FILE = "yunet_2023mar.onnx"
SFACE_FILE = "sface_2021dec.onnx"
MODEL = "sface_2021dec"

# YuNet handles faces from about 10 to 300 pixels. Looking at a large and a small copy of each
# photo covers both distant faces and close-ups.
LONG_SIDES = (1600, 400)
MIN_CONFIDENCE = 0.7
MAX_OVERLAP = 0.4

FACE_SIZE = 112
# Where SFace expects the eyes, nose and mouth corners, from left to right in the picture.
EXPECTED_POINTS = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ]
)

Pixels = NDArray[np.uint8]
Floats = NDArray[np.float64]


@dataclass(frozen=True)
class Spot:
    """Where YuNet saw a face, in pixels of the upright photo."""

    box: tuple[float, float, float, float]  # left, top, width, height
    points: Floats  # both eyes, nose, both mouth corners
    confidence: float


class OpenCvRecognizer:
    """Not safe to share between threads, because both models remember their last picture."""

    model = MODEL

    def __init__(self, models: Path, threads: int | None = None) -> None:
        for name in (YUNET_FILE, SFACE_FILE):
            if not (models / name).is_file():
                raise FileNotFoundError(f"The face model {name} is missing in {models}")
        # OpenCV warns about settings that do not matter here.
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        if threads:
            cv2.setNumThreads(threads)
        self._yunet = cv2.FaceDetectorYN.create(
            str(models / YUNET_FILE), "", (320, 320), score_threshold=MIN_CONFIDENCE
        )
        self._sface = cv2.FaceRecognizerSF.create(str(models / SFACE_FILE), "")

    def find(self, image: Image.Image) -> list[FoundFace]:
        # In RGB, because a copy of a large photo in the BGR that OpenCV expects takes much memory.
        # The small pictures for the models are converted instead, with the same result.
        photo = np.asarray(image)
        long_side = max(image.size)
        # Never enlarge. Small photos are only looked at once.
        scales = {min(1.0, side / long_side) for side in LONG_SIDES}
        spots = remove_repeats([spot for scale in scales for spot in self._find_at(photo, scale)])
        return [face for spot in spots if (face := self._describe(photo, spot))]

    def _find_at(self, photo: Pixels, scale: float) -> list[Spot]:
        height, width = (max(1, round(side * scale)) for side in photo.shape[:2])
        resized = cv2.resize(photo, (width, height), interpolation=cv2.INTER_AREA)
        self._yunet.setInputSize((width, height))
        rows = self._yunet.detect(cv2.cvtColor(resized, cv2.COLOR_RGB2BGR))[1]
        # Without faces, OpenCV gives None, which its type hints do not say.
        if rows is None:  # pyright: ignore[reportUnnecessaryComparison]
            return []
        return [
            Spot(
                box=(row[0], row[1], row[2], row[3]),
                points=np.array(row[4:14]).reshape(5, 2),
                confidence=row[14],
            )
            for row in (np.append(r[:14] / scale, r[14]).tolist() for r in rows)
        ]

    def _describe(self, photo: Pixels, spot: Spot) -> FoundFace | None:
        """None when there is nothing to store, such as a box that is not inside the photo."""
        height, width = photo.shape[:2]
        left, top, box_width, box_height = spot.box
        # A face at the edge often gets a box that goes beyond the photo.
        x0, x1 = (min(max(x / width, 0.0), 1.0) for x in (left, left + box_width))
        y0, y1 = (min(max(y / height, 0.0), 1.0) for y in (top, top + box_height))
        if not (x0 < x1 and y0 < y1 and np.isfinite(spot.points).all()):
            return None
        matrix = best_fit(spot.points, EXPECTED_POINTS)
        if matrix is None:
            return None
        aligned = cv2.warpAffine(photo, matrix, (FACE_SIZE, FACE_SIZE))
        output = self._sface.feature(cv2.cvtColor(aligned, cv2.COLOR_RGB2BGR))
        vector: Floats = np.asarray(output, dtype=np.float64)[0]
        length = float(np.linalg.norm(vector))
        if not (np.isfinite(length) and length > 0):
            return None
        return FoundFace(
            left=x0,
            top=y0,
            right=x1,
            bottom=y1,
            landmarks=tuple((spot.points / (width, height)).ravel().tolist()),
            confidence=spot.confidence,
            vector=tuple(float(value) / length for value in vector),
        )


def remove_repeats(spots: list[Spot]) -> list[Spot]:
    """Keep the most certain of any faces that cover the same spot."""
    kept: list[Spot] = []
    for spot in sorted(spots, key=lambda s: -s.confidence):
        if all(overlap(spot, other) <= MAX_OVERLAP for other in kept):
            kept.append(spot)
    return kept


def overlap(a: Spot, b: Spot) -> float:
    """The shared area of two boxes, as a share of the area they cover together."""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a.box, b.box
    width = min(ax + aw, bx + bw) - max(ax, bx)
    height = min(ay + ah, by + bh) - max(ay, by)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / (aw * ah + bw * bh - shared)


def best_fit(source: Floats, target: Floats) -> Floats | None:
    """The turn, scale and move that bring `source` closest to `target` (Umeyama, 1991).

    None when all points of `source` are in the same place.
    """
    source_mean, target_mean = source.mean(axis=0), target.mean(axis=0)
    source_centred, target_centred = source - source_mean, target - target_mean
    spread = (source_centred**2).sum()
    if spread == 0:
        return None
    u, stretch, vt = np.linalg.svd(target_centred.T @ source_centred)
    sign = np.array([1.0, np.sign(np.linalg.det(u @ vt))])  # never mirror a face
    rotation = (u * sign) @ vt
    scale = (stretch * sign).sum() / spread
    return np.column_stack([scale * rotation, target_mean - scale * rotation @ source_mean])
