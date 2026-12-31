"""A11: no checks without being asked while the disks of the NAS should be quiet."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from face.quiet import read
from face.settings import Settings


def settings(**more: str) -> Settings:
    return Settings.model_validate({"database_url": "postgresql://nobody@nowhere/none", **more})


@pytest.mark.parametrize(
    ("hours", "at", "quiet"),
    [
        # In winter, Berlin is one hour ahead of UTC
        ("21:00-7:00", "2027-01-10 19:59", False),
        ("21:00-7:00", "2027-01-10 20:00", True),
        ("21:00-7:00", "2027-01-11 02:00", True),
        ("21:00-7:00", "2027-01-11 05:59", True),
        ("21:00-7:00", "2027-01-11 06:00", False),
        # and in summer two
        ("21:00-7:00", "2027-07-10 18:59", False),
        ("21:00-7:00", "2027-07-10 19:00", True),
        ("21:00-7:00", "2027-07-11 05:00", False),
        # within one day
        (" 13:00 - 15:30 ", "2027-01-10 13:00", True),
        (" 13:00 - 15:30 ", "2027-01-10 14:30", False),
        (" 13:00 - 15:30 ", "2027-01-10 23:30", False),
    ],
)
def test_quiet_hours(hours: str, at: str, quiet: bool):
    moment = datetime.fromisoformat(at).replace(tzinfo=UTC)
    assert read(hours, "Europe/Berlin").include(moment) == quiet


def test_without_quiet_hours():
    assert settings().quiet() is None
    assert settings(time_zone="Europe/Berlin").quiet() is None


@pytest.mark.parametrize(
    ("hours", "zone", "why"),
    [
        ("21-7", "Europe/Berlin", "must look like"),
        ("25:00-7:00", "Europe/Berlin", "hour must be in"),
        ("7:00-07:00", "Europe/Berlin", "at the same time"),
        ("21:00-7:00", "Europe/Atlantis", "must be a time zone"),
        ("21:00-7:00", "../secret", "must be a time zone"),
        ("21:00-7:00", "", "needs FACE_TIME_ZONE"),
    ],
)
def test_mistakes_are_reported(hours: str, zone: str, why: str):
    with pytest.raises(ValidationError, match=why):
        settings(quiet_hours=hours, time_zone=zone)
