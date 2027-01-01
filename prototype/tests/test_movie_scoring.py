from dataclasses import replace

import numpy as np
import pytest
from face import matching

from face_prototype.movie_scoring import (
    Faces,
    Limits,
    Moments,
    Outcome,
    make_trial,
    measure,
    people_in_movies,
    run,
    score,
    suggest_limits,
)
from face_prototype.scoring import CONFIRMED_FACES, STRANGER, TARGET_CORRECT, TARGET_FOUND


def directions(count: int, seed: int = 1) -> np.ndarray:
    """One for each person. They are at right angles, so nobody looks like anyone else."""
    return np.linalg.qr(np.random.default_rng(seed).normal(size=(128, count)))[0].T


def make_moments(people: int = 3, movies: int = 6, noise: float = 0.03, strangers: int = 2):
    """Everyone is in each movie twice, and there are new strangers each time."""
    rng = np.random.default_rng(2)
    rows = [
        (person, movie, part * 10_000, part * 10_000 + 3000)
        for movie in range(movies)
        for person in [*range(people), *[STRANGER] * strangers]
        for part in range(2)
    ]
    labels, movie_of, came, went = (np.array(column) for column in zip(*rows, strict=True))
    vectors = directions(people)[labels] + rng.normal(scale=noise, size=(len(rows), 128))
    is_stranger = labels == STRANGER
    vectors[is_stranger] = rng.normal(size=(is_stranger.sum(), 128))
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return Moments(vectors, labels, labels == 0, movie_of, came, went)


def make_photos(people: int, each: int = 8) -> Faces:
    return Faces(np.repeat(directions(people), each, axis=0), np.repeat(np.arange(people), each))


def make_outcome(rows: list[tuple[float, bool, bool, bool]]) -> Outcome:
    similarity, is_right, is_known, is_long = (np.array(c) for c in zip(*rows, strict=True))
    nothing = np.zeros(len(rows), dtype=bool)
    return Outcome(similarity, is_right, nothing, ~nothing, is_known, is_long, nothing, 1, 1)


@pytest.mark.parametrize(("photos", "with_movies"), [(False, True), (True, False), (True, True)])
def test_clear_people_are_found_with_each_kind_of_confirmed_faces(photos: bool, with_movies: bool):
    given = make_photos(3) if photos else None
    result = measure(make_moments(), given, with_movies, trials=10)
    for one in (result.today, result.suggested):
        assert one.correct is not None and one.correct >= TARGET_CORRECT
        assert one.found is not None and one.found >= TARGET_FOUND
        assert one.found_children is not None and one.found_children >= TARGET_FOUND


def test_movies_with_confirmed_moments_are_not_measured():
    moments = make_moments()
    for seed in range(10):
        trial = make_trial(moments, None, True, np.random.default_rng(seed))
        tested = np.unique(moments.movies[trial.tested])
        assert len(tested) == 3
        others = moments.vectors[~np.isin(moments.movies, tested)]
        assert all((others == vector).all(axis=1).any() for vector in trial.confirmed.vectors)


def test_a_few_faces_of_each_person_are_confirmed_in_photos_and_in_movies():
    trial = make_trial(make_moments(), make_photos(2), True, np.random.default_rng(0))
    counts = np.unique(trial.confirmed.people, return_counts=True)[1]
    assert counts.tolist() == [2 * CONFIRMED_FACES, 2 * CONFIRMED_FACES, CONFIRMED_FACES]
    assert (np.diff(trial.confirmed.people) >= 0).all()


def test_people_need_enough_moments_in_two_movies():
    moments = make_moments(people=1, strangers=1)
    assert people_in_movies(moments) == [0]
    assert people_in_movies(replace(moments, movies=np.zeros_like(moments.movies))) == []
    with pytest.raises(ValueError, match="enough moments"):
        measure(replace(moments, movies=np.zeros_like(moments.movies)), None, True)


def outcome_of(similarities: list[float], times: list[tuple[int, int]], limits: Limits) -> Outcome:
    """Of moments of one person in one movie, with this similarity to the confirmed faces."""
    one, other = directions(2)
    vectors = np.array([s * one + np.sqrt(1 - s**2) * other for s in similarities])
    came, went = np.array(times).T
    zeros = np.zeros(len(times), dtype=np.int64)
    moments = Moments(vectors, zeros, zeros == 1, zeros, came, went)
    photos = Faces(np.repeat(one[np.newaxis], 6, axis=0), np.zeros(6, dtype=np.int64))
    return run(moments, [make_trial(moments, photos, False, np.random.default_rng(0))], limits)


def test_the_rules_of_the_app_for_movies_count():
    limits = Limits(0.6, 0.4)
    apart = outcome_of([0.9, 0.8], [(0, 3000), (5000, 9000)], limits)
    assert apart.is_added.tolist() == [True, True]
    # Two at the same time are hardly ever the same person, so the app asks about one.
    together = outcome_of([0.9, 0.8], [(0, 3000), (2000, 9000)], limits)
    assert together.is_added.tolist() == [True, False]
    assert together.is_offered.tolist() == [False, True]
    # Of two doubtful ones, the app asks about one at a time.
    doubtful = outcome_of([0.5, 0.45, 0.1], [(0, 3000), (5000, 9000), (10_000, 11_000)], limits)
    assert doubtful.is_offered.tolist() == [True, True, False]
    assert doubtful.questions == 1
    result = score(doubtful)
    assert result.correct is None
    assert result.found == 1  # the third one is too short to count
    assert result.found_all == pytest.approx(2 / 3)
    assert result.questions == 1


def test_today_means_the_limits_of_the_app(monkeypatch: pytest.MonkeyPatch):
    moments, photos = make_moments(noise=0.03), make_photos(3)
    monkeypatch.setattr(matching, "RULES", replace(matching.RULES, movies=(1.5, 1.4)))
    assert measure(moments, photos, False, trials=4).today.found == 0
    monkeypatch.setattr(matching, "RULES", replace(matching.RULES, movies=(0.3, 0.2)))
    assert measure(moments, photos, False, trials=4).today.added == 1


def test_wrong_short_moments_raise_the_upper_limit_but_missed_ones_do_not_lower_the_other():
    rows = [(0.8004, True, True, True)] * 20 + [(0.9, True, True, True)] * 20
    rows += [(0.6, False, False, False)] * 10  # short, and somebody else
    rows += [(0.2, True, True, False)] * 30  # short, and hard to recognise
    assert suggest_limits(make_outcome(rows)) == Limits(0.801, 0.8)
