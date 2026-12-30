import numpy as np
import pytest

from face_prototype.scoring import (
    CONFIRMED_FACES,
    STRANGER,
    TARGET_CORRECT,
    TARGET_FOUND,
    Limits,
    Matches,
    choose_limits,
    evaluate,
    people_to_test,
    run_trial,
    score,
)


def make_faces(people: int, each: int, noise: float, strangers: int = 0, seed: int = 1):
    """Faces scattered around one random direction per person. More noise makes them harder."""
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(people, 128))
    centres /= np.linalg.norm(centres, axis=1, keepdims=True)
    known = np.repeat(centres, each, axis=0) + rng.normal(scale=noise, size=(people * each, 128))
    vectors = np.concatenate([known, rng.normal(size=(strangers, 128))])
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    labels = np.concatenate([np.repeat(np.arange(people), each), np.full(strangers, STRANGER)])
    return vectors.astype(np.float32), labels.astype(np.int64)


def make_matches(rows: list[tuple[float, bool, bool]]) -> Matches:
    similarity, is_right, is_known = zip(*rows, strict=True)
    return Matches(
        similarity=np.array(similarity, dtype=np.float32),
        is_right=np.array(is_right),
        is_known=np.array(is_known),
        is_child=np.zeros(len(rows), dtype=bool),
    )


def no_children(labels: np.ndarray) -> np.ndarray:
    return np.zeros(len(labels), dtype=bool)


def test_clear_faces_are_all_found_and_right():
    vectors, labels = make_faces(people=4, each=12, noise=0.02, strangers=20)
    result = evaluate(vectors, labels, no_children(labels), trials=20)
    assert result.correct is not None and result.correct >= TARGET_CORRECT
    assert result.found is not None and result.found >= TARGET_FOUND


def test_a_model_that_only_guesses_scores_badly():
    rng = np.random.default_rng(3)
    vectors = rng.normal(size=(60, 128)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    labels = np.repeat(np.arange(5), 12)
    result = evaluate(vectors, labels, no_children(labels), trials=20)
    assert result.added is not None and result.added < 0.2


def test_people_with_too_few_faces_are_not_tested():
    labels = np.array([0] * CONFIRMED_FACES + [1] * (CONFIRMED_FACES + 1) + [STRANGER] * 30)
    assert people_to_test(labels) == [1]


def test_needs_at_least_one_person_with_enough_faces():
    vectors, labels = make_faces(people=2, each=CONFIRMED_FACES, noise=0.02)
    with pytest.raises(ValueError, match="No person has more than"):
        run_trial(vectors, labels, no_children(labels), np.random.default_rng(0))


def test_strangers_are_never_right_or_known():
    vectors, labels = make_faces(people=1, each=6, noise=0.02, strangers=10)
    matches = run_trial(vectors, labels, no_children(labels), np.random.default_rng(0))
    assert len(matches.similarity) == 11
    assert matches.is_known.sum() == 1
    assert matches.is_right.sum() == 1


def test_a_person_can_look_different_over_time():
    young, _ = make_faces(people=1, each=10, noise=0.02, seed=1)
    older, _ = make_faces(people=1, each=10, noise=0.02, seed=2)
    others, _ = make_faces(people=1, each=20, noise=0.02, seed=3)
    vectors = np.concatenate([young, older, others])
    labels = np.repeat([0, 1], 20)
    result = evaluate(vectors, labels, no_children(labels), trials=50)
    assert result.found is not None and result.found >= TARGET_FOUND


def test_upper_limit_stops_before_too_many_mistakes():
    good = [(0.9 - i / 1000, True, True) for i in range(40)]
    bad = [(0.5 - i / 1000, False, True) for i in range(40)]
    limits = choose_limits(make_matches(good + bad))
    result = score(make_matches(good + bad), limits)
    assert limits.upper < 0.861
    assert result.correct is not None and result.correct >= TARGET_CORRECT


def test_nothing_is_added_when_the_model_is_always_wrong():
    matches = make_matches([(0.9, False, True), (0.8, False, True)])
    result = score(matches, choose_limits(matches))
    assert result.correct is None
    assert result.added == 0


def test_equal_similarities_are_treated_the_same():
    matches = make_matches([(0.5, True, True)] * 10 + [(0.5, False, False)] * 10)
    assert score(matches, choose_limits(matches)).correct is None


def test_lower_limit_is_never_above_the_upper():
    vectors, labels = make_faces(people=3, each=10, noise=0.02)
    limits = evaluate(vectors, labels, no_children(labels), trials=10).limits
    assert limits.lower <= limits.upper


def test_children_are_reported_separately():
    matches = Matches(
        similarity=np.array([0.9, 0.9, 0.1, 0.9], dtype=np.float32),
        is_right=np.array([True, True, True, True]),
        is_known=np.array([True, True, True, True]),
        is_child=np.array([False, False, True, True]),
    )
    result = score(matches, Limits(upper=0.8, lower=0.5))
    assert result.found == 0.75
    assert result.found_children == 0.5
