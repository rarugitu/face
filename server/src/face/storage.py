"""The app's own files: uploaded originals and previews. The connected folder is not part of it."""

import re
import shutil
from pathlib import Path


class Storage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.uploads = root / "uploads"
        self.incoming = root / "incoming"  # uploads that have not been checked yet
        self.previews = root / "previews"
        # Only while a backup is made or restored.
        self.backup = root / "backup"
        self.restoring = root / "restoring"

    def upload(self, path: str) -> Path:
        """`path` is what the database holds: a folder named after the content, and the name."""
        return self.uploads / path

    def preview(self, content_hash: bytes) -> Path:
        name = content_hash.hex()
        return self.previews / name[:2] / f"{name}.jpg"

    def delete_upload(self, path: str) -> None:
        shutil.rmtree(self.upload(path).parent, ignore_errors=True)

    def delete_previews(self, content_hashes: list[bytes]) -> None:
        for content_hash in content_hashes:
            self.preview(content_hash).unlink(missing_ok=True)


def safe_name(name: str) -> str:
    """The file name alone, without anything that could lead to another folder or hide it."""
    name = re.split(r"[/\\]", name)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().lstrip(".")
    stem, dot, ending = name.rpartition(".")
    # Most file systems allow 255 bytes.
    short = stem.encode("utf-8", "replace")[:200].decode("utf-8", "ignore")
    return f"{short}{dot}{ending}"
