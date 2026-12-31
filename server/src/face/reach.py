"""Whether a folder answers. One on a NAS that is off does not fail: it keeps everyone waiting."""

import os
import threading
from concurrent.futures import Future
from pathlib import Path

PATIENCE = 3.0  # seconds. A NAS whose disks were asleep needs longer, and answers the next time.

asking: dict[Path, Future[bool]] = {}
lock = threading.Lock()


def look(folder: Path, answer: Future[bool]) -> None:
    try:
        # Opening asks the NAS, while other questions may be answered from memory.
        os.close(os.open(folder, os.O_RDONLY | os.O_DIRECTORY))
        answer.set_result(True)
    except OSError:
        answer.set_result(False)


def answers(folder: Path) -> bool:
    """Never takes longer than PATIENCE. However many ask, only one thread waits for the folder."""
    with lock:
        answer = asking.get(folder)
        if answer is None or answer.done():
            answer = asking[folder] = Future()
            # Not from a pool, because Python would wait for that thread before it ends.
            threading.Thread(target=look, args=(folder, answer), daemon=True).start()
    try:
        return answer.result(PATIENCE)
    except TimeoutError:
        return False
