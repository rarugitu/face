"""Measures how well a face model tells people apart, using faces the owner has sorted.

Each trial copies what the app will do. A few faces of each person count as confirmed, and every
other face is compared with them. The two limits decide what happens to a face:

- at or above the upper limit, it is added to the person automatically
- between the limits, the app asks "Is this Anna?"
- below the lower limit, it is left alone
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

CONFIRMED_FACES = 5
TARGET_CORRECT = 0.95
TARGET_FOUND = 0.90
STRANGER = -1

Floats = NDArray[np.float32]
Ints = NDArray[np.int64]
Bools = NDArray[np.bool_]


@dataclass(frozen=True)
class Matches:
    """The best match for every face that was not confirmed, over one or more trials."""

    similarity: Floats
    is_right: Bools  # the best match is the person it really is
    is_known: Bools  # the face belongs to someone with confirmed faces
    is_child: Bools


@dataclass(frozen=True)
class Limits:
    upper: float
    lower: float


@dataclass(frozen=True)
class Score:
    """Shares from 0 to 1, apart from the limits. None means there was nothing to count."""

    limits: Limits
    correct: float | None  # of the faces added automatically, how many are right
    added: float | None  # of the known people's faces, how many are added to the right person
    found: float | None  # the same, but counting faces offered for review as well
    found_children: float | None
    asked: float | None  # of all new faces, how many the user is asked about


def people_to_test(people: Ints) -> list[int]:
    """People with enough faces to confirm some and still have one left to find."""
    labels, counts = np.unique(people[people != STRANGER], return_counts=True)
    return [int(p) for p, n in zip(labels, counts, strict=True) if n > CONFIRMED_FACES]


def run_trial(vectors: Floats, people: Ints, children: Bools, rng: np.random.Generator) -> Matches:
    """Confirm a few random faces per person, then match all the others against them.

    `vectors` must have length 1, so that multiplying them gives their similarity.
    """
    known = people_to_test(people)
    if not known:
        raise ValueError(f"No person has more than {CONFIRMED_FACES} faces")

    confirmed = [
        rng.choice(np.flatnonzero(people == p), CONFIRMED_FACES, replace=False) for p in known
    ]
    is_new = np.ones(len(people), dtype=bool)
    is_new[np.concatenate(confirmed)] = False

    # Compare with each confirmed face and keep the closest, instead of using an average (P6).
    per_person = np.stack(
        [(vectors[is_new] @ vectors[faces].T).max(axis=1) for faces in confirmed], axis=1
    )
    best = np.asarray(known)[per_person.argmax(axis=1)]
    return Matches(
        similarity=per_person.max(axis=1).astype(np.float32),
        is_right=best == people[is_new],
        is_known=np.isin(people[is_new], known),
        is_child=children[is_new],
    )


def join(trials: list[Matches]) -> Matches:
    return Matches(
        similarity=np.concatenate([t.similarity for t in trials]),
        is_right=np.concatenate([t.is_right for t in trials]),
        is_known=np.concatenate([t.is_known for t in trials]),
        is_child=np.concatenate([t.is_child for t in trials]),
    )


def choose_limits(matches: Matches) -> Limits:
    """Pick the upper limit that adds the most faces, and the lower one that asks the least,
    while still meeting the targets. If a target is out of reach, get as close as possible."""
    order = np.argsort(-matches.similarity, kind="stable")
    similarity = matches.similarity[order]
    right = np.cumsum(matches.is_right[order])
    # Equal similarities fall on the same side of a limit, so only look at the last of each.
    is_last = np.append(similarity[1:] != similarity[:-1], True)

    is_accurate = is_last & (right / np.arange(1, len(right) + 1) >= TARGET_CORRECT)
    upper = (
        float(similarity[np.flatnonzero(is_accurate)[-1]])
        if is_accurate.any()
        else float(np.nextafter(similarity[0], np.float32(np.inf)))
    )

    wanted = min(TARGET_FOUND * matches.is_known.sum(), right[-1])
    lower = float(similarity[int(np.argmax(right >= wanted))])
    return Limits(upper=upper, lower=min(lower, upper))


def score(matches: Matches, limits: Limits) -> Score:
    is_added = matches.similarity >= limits.upper
    is_offered = matches.similarity >= limits.lower
    is_known_child = matches.is_known & matches.is_child
    return Score(
        limits=limits,
        correct=_share(matches.is_right, of=is_added),
        added=_share(matches.is_right & is_added, of=matches.is_known),
        found=_share(matches.is_right & is_offered, of=matches.is_known),
        found_children=_share(matches.is_right & is_offered, of=is_known_child),
        asked=_share(is_offered & ~is_added, of=np.ones_like(is_added)),
    )


def evaluate(
    vectors: Floats, people: Ints, children: Bools, trials: int = 200, seed: int = 0
) -> Score:
    """Choose the limits on half of the trials and score them on the other half.

    Both halves draw from the same faces, so the result is slightly optimistic.
    """
    rng = np.random.default_rng(seed)
    results = [run_trial(vectors, people, children, rng) for _ in range(trials)]
    half = trials // 2
    return score(join(results[half:]), choose_limits(join(results[:half])))


def _share(values: Bools, of: Bools) -> float | None:
    total = int(of.sum())
    return float((values & of).sum() / total) if total else None
