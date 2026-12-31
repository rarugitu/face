"""Which photo folders are connected.

On a Mac there is one, `FACE_PHOTOS_DIR`. On the Pi, every folder in `FACE_PHOTO_FOLDERS_DIR` is a
photo folder of its own, such as a shared folder of a NAS. Each is a source of its own in the
database, so one that is off says nothing about the others.
"""

import contextlib
import os
from pathlib import Path

from sqlalchemy import case, func, literal

from face.settings import Settings
from face.tables import PhotoFile, Source

FOLDER = "photos"  # the name of the source when there is only one folder
IN_FOLDER = f"{FOLDER}/"  # before the names of several
UPLOADS = "uploads"  # the name of the source for uploads


class PhotoFolders:
    def __init__(self, one: Path | None = None, several: Path | None = None) -> None:
        self.one = one
        self.several = several
        self.last: dict[str, Path] = {}

    def now(self) -> dict[str, Path]:
        """The name of each source, and its place. This never waits for a NAS.

        They can change at any time, because the owner connects folders on the Pi itself.
        """
        with contextlib.suppress(OSError):  # which says nothing about the folders
            self.last = self.look()
        return self.last

    def look(self) -> dict[str, Path]:
        """The same, but raises OSError when nobody can say."""
        if self.several is None:
            return {FOLDER: self.one} if self.one else {}
        with os.scandir(self.several) as entries:
            # Asks only the disk of the Pi, which knows what is a folder without looking into it.
            names = [
                entry.name
                for entry in entries
                if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)
            ]
        return {IN_FOLDER + readable(name): self.several / name for name in sorted(names)}


def readable(name: str) -> str:
    """As the database can store it, even if it is not proper text."""
    return os.fsencode(name).decode("utf-8", "replace")


def find_folders(settings: Settings) -> PhotoFolders:
    return PhotoFolders(settings.photos_dir, settings.photo_folders_dir)


def name_of(source: str) -> str | None:
    """What people call this folder. None when it is the only one, which has no name."""
    return source.removeprefix(IN_FOLDER) if source.startswith(IN_FOLDER) else None


def shown_path():
    """A file as people see it, starting with the name of its folder if there are several."""
    named = func.substr(Source.name, len(IN_FOLDER) + 1).concat(literal("/")).concat(PhotoFile.path)
    return case((Source.name.startswith(IN_FOLDER), named), else_=PhotoFile.path)
