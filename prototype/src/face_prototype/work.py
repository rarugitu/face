"""The work folder: face crops the owner sorts, and what is needed to measure the models later."""

import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from face_prototype.photos import Pixels
from face_prototype.scoring import STRANGER, Bools, Ints

UNSORTED = "_unsorted"
STRANGERS = "_strangers"
NOT_FACES = "_not-faces"
CHILD_ENDING = "+child"


@dataclass(frozen=True)
class Sorting:
    """What the owner decided. People are only numbers here, so names cannot end up in results."""

    faces: Ints  # positions in the list of aligned faces
    people: Ints
    children: Bools
    unsorted: int
    not_faces: int


def check_outside_repo(folder: Path) -> None:
    """Photos and faces must never be inside a Git repo, where they could be committed."""
    resolved = folder.resolve()
    if any((parent / ".git").exists() for parent in (resolved, *resolved.parents)):
        raise ValueError(f"{folder} is inside a Git repo. Use a folder outside it.")


class WorkFolder:
    def __init__(self, path: Path) -> None:
        self.crops = path / "faces"
        self._aligned = path / "aligned.npy"
        self.moments = path / "moments.npz"
        self.timings = path / "timings.json"
        self.results = path / "results.md"

    def create(self) -> None:
        if self.crops.exists():
            raise ValueError(f"{self.crops} already exists. Delete it or use another work folder.")
        for name in (UNSORTED, STRANGERS, NOT_FACES):
            (self.crops / name).mkdir(parents=True)

    def save_crop(self, number: int, picture: Pixels) -> None:
        Image.fromarray(picture[:, :, ::-1]).save(self.crops / UNSORTED / f"{number:06}.jpg")

    def save_aligned(self, faces: list[Pixels]) -> None:
        np.save(self._aligned, np.stack(faces))

    def load_aligned(self) -> Pixels:
        return np.load(self._aligned)

    def has_aligned(self) -> bool:
        return self._aligned.exists() and self.crops.exists()

    def read_sorting(self, numbers: dict[str, int] | None = None) -> Sorting:
        """`numbers` gets a number for each person. Give the same one for a second folder, and
        people who are in both keep theirs. A child in one can be grown up in the other."""
        numbers = {} if numbers is None else numbers
        faces: list[int] = []
        people: list[int] = []
        children: list[bool] = []
        folders = sorted(f for f in self.crops.iterdir() if f.is_dir())
        named = [f for f in folders if f.name not in (UNSORTED, STRANGERS, NOT_FACES)]
        labels = [numbers.setdefault(_person(f.name), len(numbers)) for f in named]
        for label, folder in [
            *zip(labels, named, strict=True),
            (STRANGER, self.crops / STRANGERS),
        ]:
            for number in _crop_numbers(folder):
                faces.append(number)
                people.append(label)
                children.append(folder.name.endswith(CHILD_ENDING))
        if len(set(faces)) != len(faces):
            raise ValueError("The same face is in more than one folder. Keep it in only one.")
        return Sorting(
            faces=np.array(faces, dtype=np.int64),
            people=np.array(people, dtype=np.int64),
            children=np.array(children, dtype=bool),
            unsorted=len(_crop_numbers(self.crops / UNSORTED)),
            not_faces=len(_crop_numbers(self.crops / NOT_FACES)),
        )


def _person(folder: str) -> str:
    """Macs can write the same letter in two ways, such as an ó."""
    name = unicodedata.normalize("NFC", folder).removesuffix(CHILD_ENDING)
    return name.strip().casefold()


def _crop_numbers(folder: Path) -> list[int]:
    return [int(f.stem) for f in sorted(folder.glob("*.jpg")) if f.stem.isdigit()]
