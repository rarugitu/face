"""The face models being compared, where they come from, and how to run them."""

import hashlib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime

from face_prototype.photos import Pixels
from face_prototype.scoring import Floats

_HUGGING_FACE = "https://huggingface.co"


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    scales_input: bool = True  # whether the model turns 0 to 255 into the range it needs

    def path(self, folder: Path) -> Path:
        return folder / f"{self.name}.onnx"


YUNET = ModelFile(
    "yunet",
    f"{_HUGGING_FACE}/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
    "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
)
SFACE = ModelFile(
    "sface",
    f"{_HUGGING_FACE}/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx",
    "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
)
# Only this file. The other models in AuraFace's repository may not allow commercial use.
AURAFACE = ModelFile(
    "auraface",
    f"{_HUGGING_FACE}/fal/AuraFace-v1/resolve/main/glintr100.onnx",
    "a7933ea5330113b01c9b60351d8f4c33003f145d8470ac5f0e52ee2effe25c60",
    scales_input=False,
)
FACE_MODELS = (SFACE, AURAFACE)


def download(model: ModelFile, folder: Path) -> None:
    """Download a model unless a correct copy is already there."""
    path = model.path(folder)
    if path.exists() and _sha256(path) == model.sha256:
        return
    folder.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    urllib.request.urlretrieve(model.url, partial)
    if _sha256(partial) != model.sha256:
        partial.unlink()
        raise ValueError(f"The downloaded {model.name} file is not the expected one")
    partial.replace(path)


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


class FaceModel:
    """Turns aligned faces into vectors. Similar faces get similar vectors."""

    def __init__(self, model: ModelFile, folder: Path) -> None:
        self._scales_input = model.scales_input
        options = onnxruntime.SessionOptions()
        options.log_severity_level = 3
        self._session = onnxruntime.InferenceSession(
            str(model.path(folder)), options, providers=["CPUExecutionProvider"]
        )
        self._input = self._session.get_inputs()[0].name

    def describe(self, face: Pixels) -> Floats:
        batch = face[:, :, ::-1].transpose(2, 0, 1)[np.newaxis].astype(np.float32)
        if not self._scales_input:
            batch = (batch - 127.5) / 127.5
        vector = np.asarray(self._session.run(None, {self._input: batch})[0])[0]
        return (vector / np.linalg.norm(vector)).astype(np.float32)
