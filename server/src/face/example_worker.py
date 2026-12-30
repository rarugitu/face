"""Finds the faces in one photo from outside the library, in a process that ends right afterwards.

`example_photo.py` starts it. The photo comes in through a pipe, and the answer goes out through
another one. Everything else is gone when the process ends: the photo, the memory for the face
models, and whatever a harmful image file may have done to it.
"""

import base64
import ctypes
import json
import os
import resource
import sys
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any

from face import photos, recognition
from face.photos import SkippedPhoto, SkipReason

PR_SET_DUMPABLE = 4


def leave_no_trace() -> None:
    """From here on, this process cannot write to any file, not even when it crashes."""
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux":
        # Some systems hand the memory of a crashed process to a program, whatever the limits say.
        ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def let_others_go_first() -> None:
    """The website stays responsive, and if memory runs out, this process is the one to go."""
    os.nice(10)
    with suppress(OSError):  # only exists on Linux
        Path("/proc/self/oom_score_adj").write_text("1000")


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
    try:
        # While the photo is still on its way.
        recognizer = recognition.load(Path(sys.argv[1]))
        answer = look_at(sys.stdin.buffer.read(), recognizer)
    except SkippedPhoto as skipped:
        answer = {"problem": skipped.reason}
    except Exception:  # without the text of the error, which could say something about the photo
        answer = {"problem": SkipReason.FAILED}
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
