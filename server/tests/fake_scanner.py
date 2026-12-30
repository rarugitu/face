"""A face model that knows only colours, for tests. Run as a program, it is a whole scanner.

The colour in the middle of a photo decides what happens: red and green hold one face, white holds
two, blue none, and black kills the scanner, as running out of memory does.
"""

import os
import signal
import time
from pathlib import Path

from PIL import Image

from face import matching, recognition, scanner
from face.recognition import FoundFace


class FakeRecognizer:
    model = "fake 1"

    def __init__(self, seconds: float = 0, seen: Path | None = None) -> None:
        self.seconds = seconds
        self.seen = seen  # gets one line for each photo

    def find(self, image: Image.Image) -> list[FoundFace]:
        if self.seen:
            with self.seen.open("a") as file:
                file.write("photo\n")
        time.sleep(self.seconds)
        color = image.getpixel((image.width // 2, image.height // 2))
        assert isinstance(color, tuple)
        red, green, blue = (value > 100 for value in color)
        if not (red or green or blue):
            os.kill(os.getpid(), signal.SIGKILL)
        count = 2 if red and green and blue else int(red or green)
        vector = (1.0, 0.0) if red else (0.0, 1.0)
        return [
            FoundFace(0.1 * n, 0.1, 0.1 * n + 0.1, 0.3, (0.2,) * 10, 0.9, vector)
            for n in range(count)
        ]


if __name__ == "__main__":
    fake = FakeRecognizer(float(os.environ["FAKE_SECONDS"]), Path(os.environ["FAKE_SEEN"]))
    recognition.load = lambda models: fake
    matching.RULES = matching.Rules(fake.model, upper=0.7, lower=0.5, group=0.7)
    scanner.main()
