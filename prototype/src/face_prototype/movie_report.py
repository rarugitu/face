"""Writes the report about movies. Totals only: no names, file names or pictures."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from face import matching
from face.moments import LONGEST_GAP
from face.movies import FARTHEST

from face_prototype.movie_scoring import (
    LONG_ENOUGH_MS,
    Moments,
    MovieScore,
    Result,
    measure,
    people_in_movies,
)
from face_prototype.movies import (
    APP_MODELS,
    MovieTotals,
    load_moments,
    load_photo_faces,
    load_totals,
)
from face_prototype.scoring import CONFIRMED_FACES, STRANGER, people_to_test
from face_prototype.totals import percent
from face_prototype.work import WorkFolder, check_outside_repo

LATER_MS = 10_000  # someone who comes back after this has really been away


@dataclass(frozen=True)
class Parts:
    """Into how many moments people are split in one movie, and how long they are away between."""

    each: list[int]  # moments, for each person and movie
    together: int  # the next moment starts before the last one ends
    short: int  # within the time in which the app should follow a face
    longer: int
    away: int


def measure_movies(work: Path, photo_work: Path | None, models: Path = APP_MODELS) -> str:
    check_outside_repo(work)
    folder = WorkFolder(work)
    # The same number for the same person in both folders. The names stay in here.
    numbers: dict[str, int] = {}
    moments, unsorted, not_faces = load_moments(folder, numbers)
    photos = load_photo_faces(photo_work, numbers, models) if photo_work else None
    if photos and not np.isin(people_to_test(photos.people), moments.people).any():
        raise ValueError(
            f"Nobody with more than {CONFIRMED_FACES} sorted faces from photos is in the movies."
            " Use the same folder names for both"
        )
    in_movies = people_in_movies(moments)
    results: dict[str, Result] = {}
    if in_movies:
        results["movies"] = measure(moments, None, with_movies=True)
    if photos:
        results["photos"] = measure(moments, photos, with_movies=False)
    if in_movies and photos:
        results["both"] = measure(moments, photos, with_movies=True)
    if not results:
        raise ValueError(
            f"Sort more than {CONFIRMED_FACES} faces of at least one person first,"
            " from two movies or more"
        )
    known = set(in_movies) | set(people_to_test(photos.people) if photos else [])
    report = write_report(load_totals(folder), moments, unsorted, not_faces, known, results)
    folder.results.write_text(report)
    return report


def write_report(
    totals: MovieTotals,
    moments: Moments,
    unsorted: int,
    not_faces: int,
    known: set[int],
    results: dict[str, Result],
) -> str:
    tested = np.isin(moments.people, list(known))
    lines = [
        *about_movies(totals),
        "",
        *about_moments(totals, moments, unsorted, not_faces),
        f"- People tested: {len(np.unique(moments.people[tested]))}, using {tested.sum()} moments",
        *about_parts(find_parts(moments)),
        "",
        "Confirmed faces come from:",
        "",
        *table("limits of today", {name: one.today for name, one in results.items()}),
        "",
        *table("limits for these movies", {name: one.suggested for name, one in results.items()}),
        "",
        *about_limits(results),
    ]
    return "\n".join(lines) + "\n"


def about_movies(totals: MovieTotals) -> list[str]:
    movies = totals.movies
    minutes = max(sum(one.length_ms for one in movies) / 60_000, 1e-9)
    kinds = Counter(one.kind for one in movies).most_common()
    reasons = ", ".join(f"{count} {reason}" for reason, count in sorted(totals.skipped.items()))
    far = sum(one.largest_key_distance > FARTHEST for one in movies)
    memory = [one.memory_mb for one in movies]
    usual = [one.key_distance for one in movies]
    return [
        f"- Movies: {len(movies)} read, with {minutes:.1f} minutes,"
        f" and {sum(totals.skipped.values())} skipped" + (f" ({reasons})" if reasons else ""),
        "- Kinds: " + ", ".join(f"{count} x {kind}" for kind, count in kinds),
        f"- Time for a minute of movie: {sum(one.seconds for one in movies) / minutes:.1f} s,"
        f" looking at {sum(one.pictures for one in movies) / minutes:.0f} pictures",
        f"- Peak memory: usually {np.median(memory):.0f} MB, and up to {max(memory):.0f} MB",
        f"- Distance of key pictures: usually {np.median(usual):.2f} s, and up to"
        f" {max(one.largest_key_distance for one in movies):.2f} s."
        f" More than {FARTHEST} s somewhere in {far} movies",
    ]


def about_moments(
    totals: MovieTotals, moments: Moments, unsorted: int, not_faces: int
) -> list[str]:
    counts = [one.moments for one in totals.movies]
    found = sum(counts)
    lost = sum(one.lost for one in totals.movies)
    strangers = int((moments.people == STRANGER).sum())
    return [
        f"- Moments found: {found}, of which {not_faces} were not faces, {strangers} are strangers"
        f" and {unsorted} are unsorted" + (f". {lost} had no picture to sort" if lost else ""),
        f"- Moments in one movie: usually {np.median(counts):.0f}, and up to {max(counts)}",
        f"- Of all moments, {percent(sum(one.long for one in totals.movies) / found)} last"
        f" {LONG_ENOUGH_MS // 1000} seconds or longer, and"
        f" {percent(sum(one.once for one in totals.movies) / found)} were seen only once",
    ]


def find_parts(moments: Moments) -> Parts:
    each: list[int] = []
    gaps: list[int] = []
    for person in np.unique(moments.people[moments.people != STRANGER]):
        for movie in np.unique(moments.movies[moments.people == person]):
            here = np.flatnonzero((moments.people == person) & (moments.movies == movie))
            here = here[np.argsort(moments.came[here], kind="stable")]
            each.append(len(here))
            gone = np.maximum.accumulate(moments.went[here])
            gaps += (moments.came[here][1:] - gone[:-1]).tolist()
    return Parts(
        each=each,
        together=sum(gap <= 0 for gap in gaps),
        short=sum(0 < gap <= LONGEST_GAP for gap in gaps),
        longer=sum(LONGEST_GAP < gap <= LATER_MS for gap in gaps),
        away=sum(gap > LATER_MS for gap in gaps),
    )


def about_parts(parts: Parts) -> list[str]:
    if not parts.each:
        return []
    once = sum(count == 1 for count in parts.each) / len(parts.each)
    return [
        f"- Moments of one person in one movie: {np.mean(parts.each):.1f} on average,"
        f" {max(parts.each)} at most, and only one in {percent(once)} of cases",
        f"- Between two of them: {parts.together} overlap, {parts.short} are up to"
        f" {LONGEST_GAP / 1000} s apart, {parts.longer} up to {LATER_MS // 1000} s,"
        f" and {parts.away} more",
    ]


def table(title: str, scores: dict[str, MovieScore]) -> list[str]:
    columns = list(scores.values())
    rows = [
        ("Added automatically and right", [percent(s.correct) for s in columns]),
        ("Known people's moments added", [percent(s.added) for s in columns]),
        ("Known people's moments added or offered", [percent(s.found) for s in columns]),
        ("The same, children only", [percent(s.found_children) for s in columns]),
        ("The same, also short moments", [percent(s.found_all) for s in columns]),
        ("New moments the user is asked about", [percent(s.asked) for s in columns]),
        ("Questions at once for each movie", [f"{s.questions:.2f}" for s in columns]),
    ]
    return [
        f"| With the {title} | " + " | ".join(scores) + " |",
        "|---" * (len(columns) + 1) + "|",
        *(f"| {name} | " + " | ".join(values) + " |" for name, values in rows),
    ]


def about_limits(results: dict[str, Result]) -> list[str]:
    upper, lower = matching.RULES.limits(in_movie=True)
    limits = [one.limits for one in results.values()]
    return [
        "| Limits | today | " + " | ".join(results) + " |",
        "|---" * (len(results) + 2) + "|",
        f"| Upper limit | {upper:.3f} | " + " | ".join(f"{one.upper:.3f}" for one in limits) + " |",
        f"| Lower limit | {lower:.3f} | " + " | ".join(f"{one.lower:.3f}" for one in limits) + " |",
        "",
        f"Suggested for movies: upper {max(one.upper for one in limits):.3f},"
        f" lower {min(one.lower for one in limits):.3f}. These are the safest of each row.",
    ]
