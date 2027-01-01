import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from face_prototype import cli
from face_prototype.faces import EXPECTED_POINTS, Face
from face_prototype.models import ModelFile, download
from face_prototype.scoring import Limits, Score
from face_prototype.work import WorkFolder, check_outside_repo


class OneFacePerPhoto:
    def __init__(self, model: Path) -> None: ...

    def find(self, photo: np.ndarray) -> list[Face]:
        return [Face((10, 10, 112, 112), EXPECTED_POINTS + 10, 0.9)]


@pytest.fixture
def photos(tmp_path: Path) -> Path:
    folder = tmp_path / "photos"
    folder.mkdir()
    for number in range(9):
        Image.new("RGB", (200, 150), (number * 20, 0, 0)).save(folder / f"{number}.png")
    (folder / "damaged.jpg").write_bytes(b"not a photo")
    return folder


@pytest.fixture
def work(photos: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(cli, "FaceFinder", OneFacePerPhoto)
    cli.find(photos, tmp_path / "work", tmp_path)
    return tmp_path / "work"


def sort(work: Path, numbers: range, folder: str) -> None:
    crops = work / "faces"
    (crops / folder).mkdir(exist_ok=True)
    for number in numbers:
        name = f"{number:06}.jpg"
        (crops / "_unsorted" / name).rename(crops / folder / name)


def test_find_saves_crops_and_skips_damaged_photos(work: Path):
    assert len(list((work / "faces" / "_unsorted").glob("*.jpg"))) == 9
    assert WorkFolder(work).load_aligned().shape == (9, 112, 112, 3)


def test_find_leaves_the_photo_folder_unchanged(photos: Path, work: Path):
    assert len(list(photos.iterdir())) == 10


def test_find_never_overwrites_sorted_faces(photos: Path, work: Path, tmp_path: Path):
    sort(work, range(3), "Anna")
    with pytest.raises(ValueError, match="already exists"):
        cli.find(photos, work, tmp_path)
    assert len(list((work / "faces" / "Anna").iterdir())) == 3


def test_reads_what_the_owner_sorted(work: Path):
    sort(work, range(0, 3), "Anna")
    sort(work, range(3, 5), "Tom+child")
    sort(work, range(5, 6), "_strangers")
    sort(work, range(6, 7), "_not-faces")
    sorting = WorkFolder(work).read_sorting()
    assert sorting.faces.tolist() == [0, 1, 2, 3, 4, 5]
    assert sorting.people.tolist() == [0, 0, 0, 1, 1, -1]
    assert sorting.children.tolist() == [False, False, False, True, True, False]
    assert (sorting.not_faces, sorting.unsorted) == (1, 2)


def test_a_face_cannot_belong_to_two_people(work: Path):
    sort(work, range(0, 2), "Anna")
    crops = work / "faces"
    (crops / "Tom").mkdir()
    (crops / "Tom" / "000001.jpg").write_bytes((crops / "Anna" / "000001.jpg").read_bytes())
    with pytest.raises(ValueError, match="more than one folder"):
        WorkFolder(work).read_sorting()


def test_two_sortings_share_the_numbers_of_people(work: Path):
    sort(work, range(0, 2), "Zo\u0301sia+child")  # as Macs write an ó
    sort(work, range(2, 3), "Anna")
    numbers = {"zósia": 4}
    sorting = WorkFolder(work).read_sorting(numbers)
    assert sorting.people.tolist() == [1, 4, 4]
    assert sorting.children.tolist() == [False, True, True]


def test_measuring_needs_enough_sorted_faces(work: Path, tmp_path: Path):
    sort(work, range(0, 5), "Anna")
    with pytest.raises(ValueError, match="Sort more than 5"):
        cli.measure(work, tmp_path)


def test_the_report_never_contains_names(work: Path):
    sort(work, range(0, 7), "Anna")
    result = cli.ModelResult(
        "sface", Score(Limits(0.5, 0.3), 0.97, 0.8, 0.95, None, 0.1), 0.01, 200
    )
    totals = cli.FindTotals(9, 1, 9, 0.9, 1.8)
    report = cli.write_report(totals, WorkFolder(work).read_sorting(), [result])
    assert "Anna" not in report
    assert "People tested: 1, using 7 faces" in report
    assert "| Known people's faces added or offered | 95.0% |" in report
    assert "| The same, children only | none |" in report
    # 300 ms for each photo plus one face of 10 ms, for 1,000 photos
    assert "| Time for 1,000 photos | 5.2 min |" in report


def test_folders_inside_a_repo_are_refused(tmp_path: Path):
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError, match="inside a Git repo"):
        check_outside_repo(tmp_path / "not yet there" / "photos")


def test_a_download_with_the_wrong_content_is_thrown_away(tmp_path: Path):
    source = tmp_path / "source"
    source.write_bytes(b"model")
    right = ModelFile("right", source.as_uri(), hashlib.sha256(b"model").hexdigest())
    download(right, tmp_path / "models")
    assert right.path(tmp_path / "models").read_bytes() == b"model"

    wrong = ModelFile("wrong", source.as_uri(), "0" * 64)
    with pytest.raises(ValueError, match="not the expected one"):
        download(wrong, tmp_path / "models")
    assert [f.name for f in (tmp_path / "models").iterdir()] == ["right.onnx"]
