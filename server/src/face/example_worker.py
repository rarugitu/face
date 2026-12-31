"""Finds the faces in one photo from outside the library, in a process that ends right afterwards.

`example_photo.py` starts it. The photo comes in through a pipe, and the answer goes out through
another one. Everything else is gone when the process ends: the photo, the memory for the face
models, and whatever a harmful image file may have done to it.
"""

import base64
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from face import photos, recognition
from face.confined import (
    PART_FOR_EXAMPLE,
    leave_no_trace,
    leave_others_alone,
    let_others_go_first,
    limit_memory,
    open_nothing_more,
    used_much_memory,
)
from face.photos import SkippedPhoto, SkipReason


def look_at(data: bytes, recognizer: recognition.Recognizer) -> dict[str, Any]:
    image = photos.read(data).image
    faces = sorted(recognizer.find(image), key=lambda face: face.left)  # as the photo viewer does
    return {
        "model": recognizer.model,
        "width": image.width,
        "height": image.height,
        "preview": base64.b64encode(photos.make_preview(image)).decode(),
        "faces": [asdict(face) for face in faces],
    }


def main() -> None:
    let_others_go_first()
    leave_no_trace()
    leave_others_alone()
    try:
        # While the photo is still on its way.
        recognizer = recognition.load(Path(sys.argv[1]))
        photos.warm_up()
        limit_memory(PART_FOR_EXAMPLE)
        open_nothing_more()
        answer = look_at(sys.stdin.buffer.read(), recognizer)
    except SkippedPhoto as skipped:
        too_large = skipped.reason is SkipReason.DAMAGED and used_much_memory()
        answer = {"problem": SkipReason.TOO_LARGE if too_large else skipped.reason}
    except MemoryError:
        answer = {"problem": SkipReason.TOO_LARGE}
    except Exception:  # without the text of the error, which could say something about the photo
        answer = {"problem": SkipReason.TOO_LARGE if used_much_memory() else SkipReason.FAILED}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
