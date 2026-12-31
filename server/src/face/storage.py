"""The app's own files: uploaded originals and previews. The connected folder is not part of it."""

import contextlib
import errno
import logging
import re
import shutil
from pathlib import Path

from face import reach
from face.settings import Settings

log = logging.getLogger("face.storage")


class Storage:
    """Uploads can be on a disk of their own, such as a NAS. No file ever moves between the two,
    because that would take long, and could stop halfway."""

    def __init__(self, root: Path, uploads_disk: Path | None = None) -> None:
        self.root = root
        self.uploads_disk = uploads_disk or root
        self.apart = self.uploads_disk != root
        self.uploads = self.uploads_disk / "uploads"
        self.incoming = self.uploads_disk / "incoming"  # uploads that have not been checked yet
        self.previews = root / "previews"
        self.new_previews = root / "incoming"  # until the database knows them

    def file(self, name: str, work: str = "") -> Path:
        """Where something with this name in a backup belongs. While a backup is made or restored,
        `work` is a folder on the same disk."""
        disk = self.uploads_disk if name.startswith("uploads/") else self.root
        return disk / work / name

    def uploads_are_off(self) -> bool:
        """Without its disk, the place of that disk can also be an empty folder."""
        return self.apart and not (reach.answers(self.uploads_disk) and self.uploads.is_dir())

    def upload(self, path: str) -> Path:
        """`path` is what the database holds: a folder named after the content, and the name."""
        return self.uploads / path

    def preview(self, content_hash: bytes) -> Path:
        name = content_hash.hex()
        return self.previews / name[:2] / f"{name}.jpg"

    def delete_upload(self, content_hash: bytes) -> None:
        """Raises OSError when the file is still there afterwards, or may be."""
        if self.uploads_are_off():
            raise OSError(errno.EHOSTDOWN, "the disk for uploads is off")
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(self.uploads / content_hash.hex())

    def delete_previews(self, content_hashes: list[bytes]) -> None:
        """Leaves what cannot be deleted now to the scanner, which looks for it again and again."""
        failed = 0
        for content_hash in content_hashes:
            try:
                self.preview(content_hash).unlink(missing_ok=True)
            except OSError:
                failed += 1
        if failed:
            log.warning("Previews that cannot be deleted now: %d", failed)


def find_storage(settings: Settings) -> Storage | None:
    if settings.storage_dir is None:
        return None
    return Storage(settings.storage_dir, settings.uploads_dir)


def safe_name(name: str) -> str:
    """The file name alone, without anything that could lead to another folder or hide it."""
    name = re.split(r"[/\\]", name)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().lstrip(".")
    stem, dot, ending = name.rpartition(".")
    # Most file systems allow 255 bytes.
    short = stem.encode("utf-8", "replace")[:200].decode("utf-8", "ignore")
    return f"{short}{dot}{ending}"
