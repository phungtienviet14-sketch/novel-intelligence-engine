import pytest

from nie_core.evaluation import stats


def test_wilson_matches_the_textbook_value():
    low, high = stats.wilson(8, 10)
    assert low == pytest.approx(0.4902, abs=1e-3) and high == pytest.approx(0.9433, abs=1e-3)
    assert stats.wilson(0, 0) == (0.0, 1.0)
    assert stats.wilson(0, 5)[0] == 0.0 and stats.wilson(5, 5)[1] == 1.0


def test_win_rate_counts_a_tie_as_half():
    assert stats.win_rate(3, 1, 2) == pytest.approx(4 / 6)
    assert stats.win_rate(0, 0, 0) is None


def test_bootstrap_is_repeatable_and_brackets_the_mean():
    clusters = [[1.0], [0.0], [1.0], [1.0], [0.5]]
    first = stats.bootstrap(clusters, runs=2000)
    assert first == stats.bootstrap(clusters, runs=2000)
    assert first[0] <= sum(c[0] for c in clusters) / 5 <= first[1]
    assert stats.bootstrap([]) == (0.0, 1.0)


def test_the_wider_interval_decides():
    assert stats.widest((0.2, 0.6), (0.1, 0.5)) == (0.1, 0.6)


def test_nearest_rank_percentile_and_agreement():
    assert stats.percentile([5, 1, 4, 2, 3], 95) == 5
    assert stats.percentile([5, 1, 4, 2, 3], 50) == 3
    assert stats.percentile([], 95) is None
    assert stats.agreement([("FIRST", "FIRST"), ("TIE", "FIRST")]) == 0.5
    assert stats.agreement([]) is None
