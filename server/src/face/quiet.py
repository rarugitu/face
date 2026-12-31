"""The hours in which Face leaves the disks of the NAS alone, because they can be loud."""

import re
from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

WRITTEN = re.compile(r"([0-9]{1,2}):([0-9]{2})\s*-\s*([0-9]{1,2}):([0-9]{2})")


@dataclass(frozen=True)
class QuietHours:
    start: time
    end: time  # not quiet any more
    zone: ZoneInfo

    def include(self, moment: datetime) -> bool:
        now = moment.astimezone(self.zone).time()
        if self.start < self.end:
            return self.start <= now < self.end
        return now >= self.start or now < self.end  # over midnight


def read(hours: str, zone: str) -> QuietHours:
    """From text such as 21:00-7:00, and a time zone such as Europe/Berlin."""
    written = WRITTEN.fullmatch(hours.strip())
    if not written:
        raise ValueError("FACE_QUIET_HOURS must look like 21:00-7:00")
    one, two, three, four = map(int, written.groups())
    start, end = time(one, two), time(three, four)
    if start == end:
        raise ValueError("FACE_QUIET_HOURS must not start and end at the same time")
    return QuietHours(start, end, find_zone(zone))


def find_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, KeyError) as error:
        raise ValueError("FACE_TIME_ZONE must be a time zone, such as Europe/Berlin") from error
