"""Opens one photo from a user, in a process that ends right afterwards. `apart.py` starts it.

The first line that comes in says what to do, and the photo follows. The first line of the answer
is JSON, and a converted photo follows. This process is the only place besides the scanner that
decodes such files. It knows nothing else, and can do nothing else.
"""

import io
import json
import os
import sys
from typing import Any

from PIL import ExifTags, Image

from face import photos
from face.confined import (
    PART_FOR_PHOTO,
    leave_no_trace,
    leave_others_alone,
    let_others_go_first,
    limit_memory,
    open_nothing_more,
    used_much_memory,
)
from face.photos import TURNS, SkippedPhoto, SkipReason

CHECK = "check"
CONVERT = "convert"
QUALITY = 90  # of converted photos


def convert(data: bytes) -> tuple[str, bytes]:
    """The media type, and an upright JPEG unless the file can be shown as it is."""
    if kind := upright_kind(data):
        return kind, b""
    # The same code as for scanning, so the outlines of the faces fit.
    image = photos.read(data).image
    del data
    result = io.BytesIO()
    image.save(result, "JPEG", quality=QUALITY, icc_profile=image.info.get("icc_profile"))
    return "image/jpeg", result.getvalue()


def upright_kind(data: bytes) -> str | None:
    """The media type of a PNG or WebP without a rotation. Not every browser applies one there."""
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "WEBP")) as image:
            rotation = photos.read_exif(image).get(ExifTags.Base.Orientation, 1)
            return None if rotation in TURNS else f"image/{str(image.format).lower()}"
    except Exception:
        return None


def work(task: str, data: bytes) -> tuple[dict[str, Any], bytes]:
    if task == CHECK:
        taken_at = photos.read(data).taken_at
        return {"taken_at": taken_at.isoformat() if taken_at else None}, b""
    kind, converted = convert(data)
    return {"kind": kind}, converted


def main() -> None:
    let_others_go_first()
    leave_no_trace()
    leave_others_alone()
    limit_memory(PART_FOR_PHOTO)
    converted = b""
    try:
        photos.warm_up()
        open_nothing_more()
        task = sys.stdin.buffer.readline().decode().strip()
        answer, converted = work(task, sys.stdin.buffer.read())
    except SkippedPhoto as skipped:
        too_large = skipped.reason is SkipReason.DAMAGED and used_much_memory()
        answer = {"problem": SkipReason.TOO_LARGE if too_large else skipped.reason}
    except MemoryError:
        answer = {"problem": SkipReason.TOO_LARGE}
    except Exception:  # without the text of the error, which could say something about the photo
        answer = {"problem": SkipReason.FAILED}
    sys.stdout.buffer.write(json.dumps(answer).encode() + b"\n")
    sys.stdout.buffer.write(converted)
    sys.stdout.buffer.flush()
    os._exit(0)  # tidying up would only take time


if __name__ == "__main__":
    main()
