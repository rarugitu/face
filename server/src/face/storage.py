"""The app's own files: uploaded originals and previews. The connected folder is not part of it."""

import contextlib
import errno
import hashlib
import logging
import os
import re
import shutil
import stat
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from face import reach
from face.settings import Settings
from face.times import same_time

log = logging.getLogger("face.storage")

# Before version 0012 of the database, each upload had a folder named after its content.
OLD_FOLDER = re.compile(r"[0-9a-f]{64}")
# What a disk or NAS can say instead of making a link. EACCES is among them, because with SMB that
# is one of the ways to refuse links. If it is about the folder itself, the other way fails too.
NO_LINKS = {errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK, errno.EACCES}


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
        """`path` is what the database holds. `upload_names.py` says how it is made."""
        return self.uploads / path

    def place(self, source: Path, path: str) -> None:
        """Gives a file on the same disk its place among the uploads.

        Raises FileExistsError if anything is there already, even if it came at the same moment.
        `source` can still be there afterwards, as a second name of the same file.
        """
        target = self.upload(path)
        for tries_left in reversed(range(5)):
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except FileExistsError as error:  # a file has the name of the folder
                raise NotADirectoryError(errno.ENOTDIR, "not a folder") from error
            try:
                os.link(source, target)
            except FileNotFoundError:
                # A deletion can have removed the empty folder in between.
                if not tries_left:
                    raise
            except OSError as error:
                if error.errno not in NO_LINKS:
                    raise
                # Some network shares know no links. This too makes sure that nothing was there.
                os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
                source.replace(target)
                return
            else:
                return

    def save_folder(self, path: str) -> None:
        """So that a power cut cannot take the name away again. Not every disk can do that."""
        with contextlib.suppress(OSError):
            folder = os.open(self.upload(path).parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)

    def preview(self, content_hash: bytes) -> Path:
        name = content_hash.hex()
        return self.previews / name[:2] / f"{name}.jpg"

    def stills(self, content_hash: bytes) -> Path:
        """The folder with the best picture of each moment in a movie."""
        return self.preview(content_hash).with_suffix("")

    def still(self, content_hash: bytes, at_ms: int) -> Path:
        """A JPEG like a preview, of the moment `faces.seen_at_ms`. Faces share it."""
        return self.stills(content_hash) / f"{at_ms}.jpg"

    def picture_with_face(self, content_hash: bytes, seen_at_ms: int | None) -> Path:
        """The JPEG that shows a face: the preview of a photo, or a still of a movie."""
        if seen_at_ms is None:
            return self.preview(content_hash)
        return self.still(content_hash, seen_at_ms)

    def delete_upload(
        self, path: str, content_hash: bytes, size: int | None, modified_ns: int | None
    ) -> None:
        """Raises OSError when the file is still there afterwards, or may be.

        Leaves a file alone that somebody else has put there, or changed.
        """
        self.expect_uploads()
        target = self.upload(path)
        try:
            if OLD_FOLDER.fullmatch(path):
                shutil.rmtree(target)
            elif is_upload(target, content_hash, size, modified_ns):
                target.unlink()
            else:
                log.warning("The file of a deleted upload was changed by someone else, and stays")
        except FileNotFoundError, NotADirectoryError:
            self.expect_uploads()  # it would also look like this
        remove_empty_folders(target, self.uploads)

    def expect_uploads(self) -> None:
        if self.uploads_are_off():
            raise OSError(errno.EHOSTDOWN, "the disk for uploads is off")

    def delete_previews(self, content_hashes: list[bytes]) -> None:
        """Also the stills of movies. Leaves what cannot be deleted now to the scanner, which looks
        for it again and again."""
        failed = 0
        for content_hash in content_hashes:
            try:
                with contextlib.suppress(FileNotFoundError):  # as for every photo
                    shutil.rmtree(self.stills(content_hash))
                self.preview(content_hash).unlink(missing_ok=True)
            except OSError:
                failed += 1
        if failed:
            log.warning("Previews that cannot be deleted now: %d", failed)

    def delete_stills(self, content_hash: bytes, times: Iterable[int]) -> None:
        for at_ms in times:
            with contextlib.suppress(OSError):  # as above
                self.still(content_hash, at_ms).unlink(missing_ok=True)


def is_upload(file: Path, content_hash: bytes, size: int | None, modified_ns: int | None) -> bool:
    """Whether this is still the file that was uploaded."""
    details = file.lstat()
    if not stat.S_ISREG(details.st_mode):
        return False
    # The first one is what `place` or a power cut can leave. For the second, there is no need to
    # read the file, and it is also true for one that the disk has damaged.
    if details.st_size == 0:
        return True
    if details.st_size == size and modified_ns and same_time(details.st_mtime_ns, modified_ns):
        return True
    return holds(file, content_hash)


def holds(file: Path, content_hash: bytes) -> bool:
    with file.open("rb") as opened:
        return hashlib.file_digest(opened, "sha256").digest() == content_hash


def remove_empty_folders(file: Path, top: Path) -> None:
    """Those that the file was in, up to `top`, which stays."""
    for folder in PurePosixPath(file.relative_to(top)).parents:
        if folder.parts:
            try:
                (top / folder).rmdir()
            except FileNotFoundError:
                continue
            except OSError:  # not empty
                return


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
