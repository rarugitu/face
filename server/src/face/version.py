"""Whether two copies of Face do exactly the same with a photo (S6).

Faces are only comparable when the same steps found them. So a helper and the server have to agree
on every line of the program, and on the libraries that open photos and run the face models.
"""

import hashlib
import sys
from functools import cache
from importlib.metadata import version
from pathlib import Path

from pillow_heif import libheif_version

LIBRARIES = ("numpy", "opencv-python-headless", "pillow", "pillow-heif")


@cache
def this_version() -> str:
    digest = hashlib.sha256()
    for file in sorted(Path(__file__).parent.glob("*.py")):
        content = file.read_bytes()
        digest.update(f"{file.name} {len(content)}\n".encode() + content)
    libraries = [f"{name} {version(name)}" for name in LIBRARIES]
    parts = [*libraries, f"libheif {libheif_version()}", "%d.%d" % sys.version_info[:2]]  # noqa: UP031
    digest.update("\n".join(parts).encode())
    return digest.hexdigest()
