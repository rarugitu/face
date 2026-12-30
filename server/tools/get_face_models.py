"""Downloads the face models and their licences into a folder, unless they are there already.

`make face-models` runs this for the tests, and deploy/Dockerfile while building the image. The app
itself never does, and does not contain this file. It needs nothing but Python.
"""

import argparse
import hashlib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

# Fixed versions of https://github.com/opencv/opencv_zoo, as published by OpenCV itself.
_YUNET = (
    "https://huggingface.co/opencv/face_detection_yunet/resolve/"
    "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310"
)
_SFACE = (
    "https://huggingface.co/opencv/face_recognition_sface/resolve/"
    "3d7082438a6e4551e840c9b2bb60b71e8da4b524"
)


@dataclass(frozen=True)
class Download:
    name: str  # face/opencv_faces.py expects these names
    url: str
    sha256: str


DOWNLOADS = (
    Download(
        "yunet_2023mar.onnx",
        f"{_YUNET}/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    Download(
        "yunet_2023mar.LICENSE.txt",
        f"{_YUNET}/LICENSE",
        "c83b8120c50ccbd4c4f96edf53141bdd566ebb8f8e9227e415326aa1b1aba958",
    ),
    Download(
        "sface_2021dec.onnx",
        f"{_SFACE}/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
    Download(
        "sface_2021dec.LICENSE.txt",
        f"{_SFACE}/LICENSE",
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
    ),
)


def get(download: Download, folder: Path) -> None:
    path = folder / download.name
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == download.sha256:
        return
    print(f"Downloading {download.name}")
    with urllib.request.urlopen(download.url, timeout=60) as response:  # noqa: S310  # fixed addresses
        data = response.read()
    if hashlib.sha256(data).hexdigest() != download.sha256:
        raise SystemExit(f"The downloaded {download.name} is not the expected file")
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(data)
    partial.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Downloads the face models")
    parser.add_argument("folder", type=Path)
    folder: Path = parser.parse_args().folder
    folder.mkdir(parents=True, exist_ok=True)
    for download in DOWNLOADS:
        get(download, folder)


if __name__ == "__main__":
    main()
