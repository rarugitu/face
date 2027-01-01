"""The process that reads movies, with the face model that knows only colours."""

import sys
from pathlib import Path

from fake_scanner import FakeRecognizer
from PIL import Image

from face import moments, movie_worker, recognition
from face.recognition import FoundFace


class Recognizer(FakeRecognizer):
    def __init__(self, seconds: float, seen: Path) -> None:
        super().__init__(seconds)
        self.file = seen.open("a", buffering=1)  # later, this process may not open any file

    def find(self, image: Image.Image) -> list[FoundFace]:
        self.file.write("movie picture\n")
        return super().find(image)


if __name__ == "__main__":
    fake = Recognizer(float(sys.argv[1]), Path(sys.argv[2]))
    recognition.load = lambda models, threads=None: fake
    movie_worker.leave_no_trace = lambda: None  # it would not let the line above be written
    moments.HOPELESS = 0  # nobody would recognise a face of one colour
    movie_worker.main()
