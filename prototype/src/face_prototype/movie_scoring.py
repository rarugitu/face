"""Measures how well people are recognised in movies, using moments the owner has sorted (T56).

As in `scoring.py`, a few faces of each person count as confirmed. But here the app's own code
decides about all others, because movies have rules of their own: who can be there twice, and how
many questions there are at once.

Moments of one movie have the same light and clothes, so a confirmed one makes the others easy.
That would look better than it is. So when confirmed moments come from movies, half of the movies
give them, and only the other half is measured, like movies that arrive later.
"""

import math
from dataclasses import dataclass, replace

import numpy as np
from face import matching
from face.matching import Confirmed, Decision, Place, Rules
from face.tables import DecidedBy
from numpy.typing import NDArray

from face_prototype.scoring import (
    CONFIRMED_FACES,
    Bools,
    Ints,
    Limits,
    Matches,
    choose_limits,
    people_to_test,
    share,
)

# The targets count moments in which someone is visible for this long (section 6 of the PRD).
LONG_ENOUGH_MS = 2000
TRIALS = 200


@dataclass(frozen=True)
class Faces:
    vectors: NDArray[np.float64]  # of length 1
    people: Ints


@dataclass(frozen=True)
class Moments(Faces):
    children: Bools
    movies: Ints
    came: Ints  # in milliseconds
    went: Ints


@dataclass(frozen=True)
class Trial:
    confirmed: Confirmed
    tested: Ints  # positions in the list of moments


@dataclass(frozen=True)
class Outcome:
    """What the app does with each tested moment, over one or more trials."""

    similarity: NDArray[np.float64]  # to the most similar person
    is_right: Bools  # that is the person it really is
    is_added: Bools
    is_offered: Bools  # the app asks, at once or after other questions about this movie
    is_known: Bools  # the moment belongs to someone with confirmed faces
    is_long: Bools
    is_child: Bools
    questions: int  # that are open at the same time
    movies: int


@dataclass(frozen=True)
class MovieScore:
    """Shares from 0 to 1, apart from the questions. None means there was nothing to count."""

    correct: float | None  # of the moments added automatically, how many are right
    added: float | None  # of known people's long moments, how many are added to the right person
    found: float | None  # the same, but counting moments offered for review as well
    found_children: float | None
    found_all: float | None  # also counting short moments
    asked: float | None  # of all new moments, how many the user is asked about
    questions: float  # at once, for each movie


@dataclass(frozen=True)
class Result:
    """With confirmed faces from one place."""

    today: MovieScore
    limits: Limits  # that fit these movies best
    suggested: MovieScore  # with those limits


def people_in_movies(moments: Moments) -> list[int]:
    """People with enough moments, and in enough movies, to confirm some and measure others."""
    return [
        person
        for person in people_to_test(moments.people)
        if len(np.unique(moments.movies[moments.people == person])) > 1
    ]


def measure(
    moments: Moments, photos: Faces | None, with_movies: bool, trials: int = TRIALS, seed: int = 0
) -> Result:
    """Choose the limits on half of the trials and score them on the other half.

    Both halves draw from the same moments, so the result is slightly optimistic.
    """
    rng = np.random.default_rng(seed)
    made = [make_trial(moments, photos, with_movies, rng) for _ in range(trials)]
    first, second = made[: trials // 2], made[trials // 2 :]
    limits = suggest_limits(run(moments, first, Limits(upper=2, lower=-2)))  # asks about everything
    upper, lower = matching.RULES.limits(in_movie=True)
    return Result(
        today=score(run(moments, second, Limits(upper, lower))),
        limits=limits,
        suggested=score(run(moments, second, limits)),
    )


def make_trial(
    moments: Moments, photos: Faces | None, with_movies: bool, rng: np.random.Generator
) -> Trial:
    parts: list[Faces] = []
    tested = np.arange(len(moments.people))
    if photos:
        parts.append(confirm(photos, people_to_test(photos.people), rng))
    if with_movies:
        known = people_in_movies(moments)
        if not known:
            raise ValueError("Nobody has enough moments in movies")
        movies = np.unique(moments.movies)
        while True:  # until at least one of these people is in the half with the answers
            answered = rng.choice(movies, len(movies) // 2, replace=False)
            is_answered = np.isin(moments.movies, answered)
            if np.isin(moments.people[is_answered], known).any():
                break
        there = Faces(moments.vectors[is_answered], moments.people[is_answered])
        parts.append(confirm(there, known, rng))
        tested = np.flatnonzero(~is_answered)
    people = np.concatenate([part.people for part in parts])
    vectors = np.concatenate([part.vectors for part in parts])
    order = np.argsort(people, kind="stable")  # the app expects them sorted
    confirmed = Confirmed({}, people[order], np.arange(len(people)), vectors[order])
    return Trial(confirmed, tested)


def confirm(faces: Faces, people: list[int], rng: np.random.Generator) -> Faces:
    """A few random faces of each person, or all when there are not that many."""
    chosen = [
        rng.permutation(np.flatnonzero(faces.people == person))[:CONFIRMED_FACES]
        for person in people
    ]
    rows = np.concatenate([np.empty(0, dtype=np.int64), *chosen])
    return Faces(faces.vectors[rows], faces.people[rows])


def run(moments: Moments, trials: list[Trial], limits: Limits) -> Outcome:
    rules = replace(matching.RULES, movies=(limits.upper, limits.lower))
    return join([run_trial(moments, trial, rules) for trial in trials])


def run_trial(moments: Moments, trial: Trial, rules: Rules) -> Outcome:
    tested = trial.tested
    places = {
        int(n): Place(int(moments.movies[n]), (int(moments.came[n]), int(moments.went[n])))
        for n in tested
    }
    known = {int(person) for person in trial.confirmed.people}
    decisions = matching.compare_with_people(
        *(places, moments.vectors[tested], {}, [], trial.confirmed, known, rules)
    )
    made = [decisions[face] for face in places]
    people = moments.people[tested]
    at_once: dict[int, Decision | None] = dict(decisions)
    matching.ask_once_in_each_movie(places, at_once, set())
    return Outcome(
        similarity=np.array([-np.inf if d.similarity is None else d.similarity for d in made]),
        is_right=np.array(
            [
                person in (d.person_id, d.ask_about)
                for person, d in zip(people.tolist(), made, strict=True)
            ],
            dtype=bool,
        ),
        is_added=np.array([d.by is DecidedBy.SOFTWARE for d in made], dtype=bool),
        is_offered=np.array([d.ask_about is not None for d in made], dtype=bool),
        is_known=np.isin(people, list(known)),
        is_long=moments.went[tested] - moments.came[tested] >= LONG_ENOUGH_MS,
        is_child=moments.children[tested],
        questions=sum(d is not None and d.ask_about is not None for d in at_once.values()),
        movies=len(np.unique(moments.movies[tested])),
    )


def join(outcomes: list[Outcome]) -> Outcome:
    def all_of(name: str) -> np.ndarray:
        return np.concatenate([getattr(one, name) for one in outcomes])

    return Outcome(
        similarity=all_of("similarity"),
        is_right=all_of("is_right"),
        is_added=all_of("is_added"),
        is_offered=all_of("is_offered"),
        is_known=all_of("is_known"),
        is_long=all_of("is_long"),
        is_child=all_of("is_child"),
        questions=sum(one.questions for one in outcomes),
        movies=sum(one.movies for one in outcomes),
    )


def suggest_limits(outcome: Outcome) -> Limits:
    """Everything that is added should be right, also short moments. Only long ones have to be
    found. Rounded to what the report prints, and to the safe side."""
    everything = np.ones(len(outcome.similarity), dtype=bool)
    long = outcome.is_long if (outcome.is_long & outcome.is_known).any() else everything
    # The app rounds to 6 places. Without that, 0.583 could become 0.584 here.
    upper = round(choose_limits(matches(outcome, everything)).upper, 6)
    lower = round(choose_limits(matches(outcome, long)).lower, 6)
    upper, lower = math.ceil(upper * 1000) / 1000, math.floor(lower * 1000) / 1000
    return Limits(upper, min(lower, upper))


def matches(outcome: Outcome, chosen: Bools) -> Matches:
    return Matches(
        similarity=outcome.similarity[chosen].astype(np.float32),
        is_right=outcome.is_right[chosen],
        is_known=outcome.is_known[chosen],
        is_child=outcome.is_child[chosen],
    )


def score(outcome: Outcome) -> MovieScore:
    is_found = outcome.is_right & (outcome.is_added | outcome.is_offered)
    counts = outcome.is_known & outcome.is_long
    return MovieScore(
        correct=share(outcome.is_right, of=outcome.is_added),
        added=share(outcome.is_right & outcome.is_added, of=counts),
        found=share(is_found, of=counts),
        found_children=share(is_found, of=counts & outcome.is_child),
        found_all=share(is_found, of=outcome.is_known),
        asked=share(outcome.is_offered, of=np.ones_like(outcome.is_offered)),
        questions=outcome.questions / outcome.movies,
    )
