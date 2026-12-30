"""Finds and reads photos. Nothing here ever writes to the photo folder."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}

# What Pillow raises for files that are damaged, not really photos, or unreasonably large.
UNREADABLE = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)

Pixels = NDArray[np.uint8]


def find_photos(folder: Path) -> list[Path]:
    """All supported photos in a folder and its subfolders, without hidden or NAS system folders."""
    return sorted(
        path
        for path in folder.rglob("*")
        if path.suffix.lower() in SUPPORTED
        and path.is_file()
        and not any(part.startswith((".", "@", "#")) for part in path.relative_to(folder).parts)
    )


def read_photo(path: Path) -> Pixels:
    """The photo turned upright, as rows of blue, green and red values, which OpenCV expects."""
    with Image.open(path) as image:
        upright = ImageOps.exif_transpose(image).convert("RGB")
    return np.ascontiguousarray(np.asarray(upright)[:, :, ::-1])
