"""Small helpers for reports that contain nothing but totals."""

import resource
import sys


def percent(share: float | None) -> str:
    return "none" if share is None else f"{share * 100:.1f}%"


def peak_memory_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024**2 if sys.platform == "darwin" else 1024)
