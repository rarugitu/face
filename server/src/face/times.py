"""Comparing when files were changed."""


def same_time(one: int, other: int) -> bool:
    """Whether a file is unchanged, from when it was changed last, in nanoseconds.

    SMB counts in steps of 100, and other disks do not. So a library can move from one to the
    other without reading every photo again.
    """
    return one // 100 == other // 100
