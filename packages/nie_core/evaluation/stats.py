"""Small, dependency-free statistics for judging a change from a handful of comparisons.

The interval to decide with is the wider of Wilson and the cluster bootstrap: Wilson assumes
every judgement is independent, which is false when one case is judged several times.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

Z95 = 1.959964
BOOTSTRAP_RUNS = 10_000


def wilson(successes: float, n: int, z: float = Z95) -> tuple[float, float]:
    """95% interval for a proportion. Half-wins count as half a success."""
    if n <= 0:
        return 0.0, 1.0
    p = successes / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    denominator = 1 + z * z / n
    return max(0.0, (centre - spread) / denominator), min(1.0, (centre + spread) / denominator)


def win_rate(wins: int, losses: int, ties: int) -> float | None:
    total = wins + losses + ties
    return None if total == 0 else (wins + 0.5 * ties) / total


def bootstrap(
    clusters: Sequence[Sequence[float]], runs: int = BOOTSTRAP_RUNS, seed: int = 20260101
) -> tuple[float, float]:
    """95% interval of the mean, resampling whole clusters (a case with all its judgements)."""
    groups = [list(c) for c in clusters if c]
    if not groups:
        return 0.0, 1.0
    rng = random.Random(seed)
    means = []
    for _ in range(runs):
        values = [v for g in (groups[rng.randrange(len(groups))] for _ in groups) for v in g]
        means.append(sum(values) / len(values))
    means.sort()
    return means[int(0.025 * runs)], means[min(runs - 1, int(0.975 * runs))]


def widest(*intervals: tuple[float, float]) -> tuple[float, float]:
    return min(i[0] for i in intervals), max(i[1] for i in intervals)


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile, q in (0, 100]."""
    if not values:
        return None
    ranked = sorted(values)
    return ranked[max(0, math.ceil(q / 100 * len(ranked)) - 1)]


def agreement(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Share of cases where two raters chose the same side (FIRST, SECOND or TIE)."""
    if not pairs:
        return None
    return sum(1 for a, b in pairs if a == b) / len(pairs)
