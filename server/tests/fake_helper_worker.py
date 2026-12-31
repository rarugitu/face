"""The process of a helper that looks at photos, with the face model that knows only colours."""

import os
import sys

from fake_scanner import FakeRecognizer

from face import helper_worker, recognition

if __name__ == "__main__":
    fake = FakeRecognizer(float(sys.argv[3]))
    recognition.load = lambda models, threads=None: fake
    helper_worker.main()
    os._exit(0)
