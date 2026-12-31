"""What the scanner, `example_worker.py` and `helper_worker.py` need from the face models.

Tests use a fake one with the same shape.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image


@dataclass(frozen=True)
class FoundFace:
    """Positions are fractions of the upright photo, as in the `faces` table."""

    left: float
    top: float
    right: float
    bottom: float
    landmarks: tuple[float, ...]  # eyes, nose and corners of the mouth: x and y in turn
    confidence: float
    vector: tuple[float, ...]  # of length 1, so that a dot product compares two faces


class Recognizer(Protocol):
    @property
    def model(self) -> str:
        """Name and version of the model that makes the vectors, for `face_vectors.model`."""
        ...

    def find(self, image: Image.Image) -> list[FoundFace]:
        """Every face in an upright RGB photo."""
        ...


def load(models: Path, threads: int | None = None) -> Recognizer:
    """Opens the model files in this folder. Never downloads anything.

    `threads` is for programs that look at several photos at once. The faces are the same.
    """
    # Only here, so that the server does not load OpenCV.
    from face.opencv_faces import OpenCvRecognizer

    return OpenCvRecognizer(models, threads)
