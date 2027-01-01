"""What a process gives up before it opens a photo from a user.

Harmful image files are a known way to take over the program that opens them. These programs run
in a process of their own, which `apart.py` or `example_photo.py` starts without any settings, so
there is no password in it. Here it also gives up its rights, because it runs as the same user as
the server and could otherwise ask the system for all that the server can reach.
"""

import ctypes
import os
import re
import resource
import struct
import sys
import warnings
from contextlib import suppress
from pathlib import Path
from typing import TextIO

# In bytes. A photo with 200 megapixels, the largest that the app takes, needs less.
MOST_MEMORY = 4 * 1024**3

CONTAINER = Path("/sys/fs/cgroup")  # what Linux allows the container
LEAVE_FREE = 256 * 1024**2  # of that, for the server itself and the processes it keeps ready
LEAVE_FREE_BESIDE_SCANNER = 128 * 1024**2
# Where all of them have to share, see `limit_of_all`. The server checks one upload, converts one
# photo and looks at one example at a time, and only the last one needs the face models. With 48
# megapixels, the largest that iPhones take, an example needs 650 MB, and the others 430 MB.
PART_FOR_EXAMPLE = 0.4
PART_FOR_PHOTO = 0.3
# This is for the process that reads a movie. In 4K with HDR, as iPhones record, it needs up to
# 850 MiB. The rest is for the scanner without its face models, which needs 100 to 200 MiB. With
# them and a photo, it needs 400 and more, so photos and movies take turns, see `scanner.py`.
PART_FOR_MOVIE = 0.75
MOST_FOR_MOVIE = 1536 * 1024**2  # where nothing has to share

may_use = MOST_MEMORY  # by this process, see `allow`
own_status: TextIO | None = None  # what Linux says about it, kept open for `open_nothing_more`

PR_SET_DUMPABLE = 4
PR_SET_NO_NEW_PRIVS = 38

M_MMAP_THRESHOLD, M_ARENA_MAX = -3, -8

# Landlock, a part of Linux that lets a process give up rights. These are the same on every
# processor. The Python library has no functions for it.
CREATE_RULESET, RESTRICT_SELF = 444, 446
ASK_FOR_VERSION = 1
ALL_CHANGES_TO_FILES = {1: 0x1FF3, 2: 0x3FF3}  # everything except reading files and folders
ALL_CHANGES_SINCE_VERSION_3 = 0x7FF3
ALL_CONNECTIONS = 0b11  # both listening and connecting, over TCP
ALL_PROCESSES = 0b11  # both signals and abstract sockets


def let_others_go_first() -> None:
    """The website stays responsive, and if memory runs out, this process is the one to go."""
    os.nice(10)
    with suppress(OSError):  # only exists on Linux
        Path("/proc/self/oom_score_adj").write_text("1000")


def hide_memory() -> None:
    """Other processes of the same user can no longer read the memory or settings of this one."""
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def leave_no_trace() -> None:
    """From here on, this process cannot write to any file, not even when it crashes."""
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # Some systems hand the memory of a crashed process to a program, whatever the limits say.
    hide_memory()


def leave_others_alone() -> bool:
    """Gives up connections, and any way to look into other processes or to stop them.

    Has to happen before there are threads, because it only counts for those that start later.
    Gives False on systems that cannot do this. The other limits still hold there.
    """
    if sys.platform != "linux":
        return False
    system = ctypes.CDLL(None)
    version = system.syscall(CREATE_RULESET, None, ctypes.c_size_t(0), ASK_FOR_VERSION)
    if version < 1:
        return False
    rules = struct.pack(
        "QQQ",
        ALL_CHANGES_TO_FILES.get(version, ALL_CHANGES_SINCE_VERSION_3),
        ALL_CONNECTIONS if version >= 4 else 0,
        ALL_PROCESSES if version >= 6 else 0,
    )
    ruleset = system.syscall(CREATE_RULESET, rules, ctypes.c_size_t(len(rules)), 0)
    if ruleset < 0:
        return False
    try:
        system.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
        return system.syscall(RESTRICT_SELF, ruleset, 0) == 0
    finally:
        os.close(ruleset)


def limit_of_all() -> int | None:
    """The memory limit of the container, if Linux stops everything in it once that is reached.

    Kubernetes asks for that. In Docker Compose, only the process that opens a photo is stopped, so
    nothing has to share there.
    """
    try:
        together = (CONTAINER / "memory.oom.group").read_text().strip() == "1"
        limit = (CONTAINER / "memory.max").read_text().strip()
    except OSError:
        return None
    return int(limit) if together and limit != "max" else None


def most_memory(part: float) -> int:
    """`part` counts only where the memory has to be shared."""
    limit = limit_of_all()
    return min(MOST_MEMORY, int((limit - LEAVE_FREE) * part)) if limit else MOST_MEMORY


def limit_memory(part: float) -> None:
    """Beyond this, opening a photo fails, instead of slowing down or stopping everything else.

    Has to happen after the face models are loaded, see `allow`.
    """
    if sys.platform == "linux":
        allow(most_memory(part), for_good=True)


def has_to_share() -> bool:
    """Whether there is no room for a photo and a movie at the same time."""
    return limit_of_all() is not None


def keep_little_memory() -> None:
    """For the server, before it has threads. Each of them would get memory of its own, and keep
    what the pictures needed that it has opened. Now there are two such parts for all threads, and
    anything as large as a picture goes back to Linux at once."""
    if sys.platform == "linux":
        system = ctypes.CDLL(None)
        if hasattr(system, "mallopt"):  # only in the usual library, glibc
            system.mallopt(M_ARENA_MAX, 2)
            system.mallopt(M_MMAP_THRESHOLD, 512 * 1024)


def give_back_memory() -> None:
    """What was used and is free now. Without this, the process would keep most of it."""
    if sys.platform == "linux":
        with suppress(AttributeError):  # some kinds of Linux have no such function
            ctypes.CDLL(None).malloc_trim(0)


def limit_scanner(during_movie: bool = False) -> None:
    """The scanner opens photos itself. A failed photo is better than a scanner that is killed."""
    if sys.platform == "linux" and (limit := limit_of_all()):
        allow(beside_movie() if during_movie else limit - LEAVE_FREE_BESIDE_SCANNER, for_good=False)


def for_movie() -> int:
    """What the process that reads a movie may use, see `movie_worker.py`."""
    limit = limit_of_all()
    if limit is None:
        return MOST_FOR_MOVIE
    return int((limit - LEAVE_FREE_BESIDE_SCANNER) * PART_FOR_MOVIE)


def beside_movie() -> int:
    """What is left for the scanner while a movie is read."""
    limit = limit_of_all()
    return limit - LEAVE_FREE_BESIDE_SCANNER - for_movie() if limit else MOST_MEMORY


def limit_movie() -> None:
    if sys.platform == "linux":
        allow(for_movie(), for_good=True)


def allow(most: int, *, for_good: bool) -> None:
    """Linux also counts what a process has reserved and never used. OpenCV and NumPy reserve
    hundreds of megabytes, more with every processor core. That takes no memory, so it is added."""
    global may_use, own_status
    if own_status:
        own_status.close()
    own_status = Path("/proc/self/status").open()  # noqa: SIM115
    status = own_status.read()
    sizes = {name: int(size) * 1024 for name, size in re.findall(r"(\w+):\s+(\d+) kB", status)}
    may_use = most
    limit = most + max(0, sizes["VmData"] - sizes["RssAnon"])
    _, most_ever = resource.getrlimit(resource.RLIMIT_DATA)
    resource.setrlimit(resource.RLIMIT_DATA, (limit, limit if for_good else most_ever))


def used_much_memory(part: float = 0.5) -> bool:
    """Whether a photo that seems damaged probably needs more memory than there is.

    Not every decoder says so when it runs out of memory. Linux has two numbers for the most that a
    process used. `ru_maxrss` is not for this: it starts with that of the process that started it.
    """
    if own_status is None:  # no limit, so nothing has failed because of it
        return False
    own_status.seek(0)
    most_ever = re.search(r"VmHWM:\s+(\d+) kB", own_status.read())
    return most_ever is not None and int(most_ever[1]) * 1024 > may_use * part


def open_nothing_more() -> None:
    """No file, no folder and no connection of any kind. What is open already stays open.

    Everything that the process needs has to be loaded before, including parts of libraries.
    `photos.warm_up` does that.
    """
    warnings.simplefilter("ignore")  # Python opens its own source code to print one
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, 0))
