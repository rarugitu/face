"""Finds the faces in photos for `scan_helper.py`, in a process that knows and can do nothing else.

A photo comes in through a pipe, and what it shows goes out through another one, in the form that
the server expects. Harmful image files are a known way to take over the program that opens them.
So this process first gives up its rights, as those of the server do. Unlike those, it opens many
photos, because loading the face models takes longer than using them.
"""

import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import BinaryIO

from face import look, photos, recognition
from face.confined import (
    leave_no_trace,
    leave_others_alone,
    let_others_go_first,
    limit_memory,
    open_nothing_more,
    used_much_memory,
)
from face.photos import SkippedPhoto, SkipReason
from face.recognition import Recognizer

NUMBER = 8  # bytes of each number between the two processes


def write_number(pipe: BinaryIO, number: int) -> None:
    pipe.write(number.to_bytes(NUMBER))
    pipe.flush()


def read_number(pipe: BinaryIO) -> int | None:
    """None at the end."""
    data = pipe.read(NUMBER)
    return int.from_bytes(data) if len(data) == NUMBER else None


def scanned(data: bytes, recognizer: Recognizer) -> bytes:
    """The same steps as in the scanner. Only making the JPEG is left to the server."""
    photo = photos.read(data)
    del data
    preview = photos.shrink(photo.image)
    profile = photo.image.info.get("icc_profile") or b""
    made = look.make_look(preview, profile)
    faces = recognizer.find(photo.image)
    latitude, longitude = photo.coordinates or (None, None)
    picture = {
        "width": photo.image.width,
        "height": photo.image.height,
        "taken_at": photo.taken_at.isoformat() if photo.taken_at else None,
        "latitude": latitude,
        "longitude": longitude,
        "model": recognizer.model,
        "faces": [asdict(face) for face in faces],
        "look": (made.numbers or b"").hex(),
        "profile_size": len(profile),
    }
    line = json.dumps({"outcome": "scanned", "picture": picture}).encode()
    return line + b"\n" + profile + preview.tobytes()


def say(outcome: str, reason: SkipReason | None = None) -> bytes:
    return json.dumps({"outcome": outcome} | ({"reason": reason} if reason else {})).encode()


def look_at(data: bytes, recognizer: Recognizer) -> bytes:
    try:
        return scanned(data, recognizer)
    except SkippedPhoto as skipped:
        # Not every decoder says so when it runs out of memory.
        if skipped.reason is SkipReason.DAMAGED and used_much_memory():
            return say("failed")
        return say("skipped", skipped.reason)
    except Exception:  # without the text of the error, which could say something about the photo
        return say("failed")


def main() -> None:
    let_others_go_first()
    leave_no_trace()
    leave_others_alone()
    recognizer = recognition.load(Path(sys.argv[1]), threads=int(sys.argv[2]))
    photos.warm_up()
    look.warm_up()
    limit_memory(1)
    open_nothing_more()
    asks, answers = sys.stdin.buffer, sys.stdout.buffer
    write_number(answers, 0)  # ready
    while (size := read_number(asks)) is not None:
        data = asks.read(size)
        # There may not be enough memory at the moment. So it says how much this photo needs, and
        # waits until it may go on.
        write_number(answers, photos.memory_needed(data))
        if read_number(asks) is None:
            break
        answer = look_at(data, recognizer)
        del data
        write_number(answers, len(answer))
        answers.write(answer)
        answers.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
