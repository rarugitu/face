"""A face model that knows only colours, for tests. Run as a program, it is a whole scanner.

The colour in the middle of a photo decides what happens: red and green hold one face, white holds
two, blue none, and black kills the scanner, as running out of memory does. In a movie, the same
counts for each picture, and black kills only the process that reads the movie.
"""

import os
import signal
import sys
import time
from pathlib import Path

from PIL import Image

from face import matching, movie_scan, recognition, scanner
from face.recognition import FoundFace


def movie_worker(seconds: float, seen: Path) -> tuple[str, ...]:
    """The command for a process that reads movies with this face model."""
    script = Path(__file__).parent / "fake_movie_worker.py"
    return (sys.executable, str(script), str(seconds), str(seen))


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
    seconds, seen = float(os.environ["FAKE_SECONDS"]), Path(os.environ["FAKE_SEEN"])
    fake = FakeRecognizer(seconds, seen)
    movie_scan.WORKER = movie_worker(seconds, seen)
    recognition.load = lambda models: fake
    matching.RULES = matching.Rules(fake.model, upper=0.7, lower=0.5, group=0.7, size=2)
    scanner.main()
