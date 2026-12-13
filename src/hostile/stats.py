"""Intervals and paired comparisons. Bootstraps resample tasks (or attack pairs), not runs, because runs
of the same task are not independent."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np


def wilson(successes: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def cluster_mean_ci(groups: dict[str, Sequence[float]], *, n_boot: int = 5000, seed: int = 0) -> dict[str, float]:
    """Mean over all runs, with a 95% percentile bootstrap that resamples groups (tasks) with their runs."""
    keys = sorted(groups)
    if not keys:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan"), "n": 0, "groups": 0}
    sums = np.array([float(np.sum(groups[k])) for k in keys])
    counts = np.array([len(groups[k]) for k in keys], dtype=float)
    mean = float(sums.sum() / counts.sum()) if counts.sum() else float("nan")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(keys), size=(n_boot, len(keys)))
    s, c = sums[idx].sum(axis=1), counts[idx].sum(axis=1)
    boots = np.where(c > 0, s / np.maximum(c, 1), np.nan)
    lo, hi = np.nanquantile(boots, [0.025, 0.975])
    return {"mean": mean, "lo": float(lo), "hi": float(hi), "n": int(counts.sum()), "groups": len(keys)}


def paired_diff(
    a: dict[str, Sequence[float]], b: dict[str, Sequence[float]], *, n_boot: int = 5000, seed: int = 0
) -> dict[str, float]:
    """Mean over shared groups of (mean of b - mean of a), with a bootstrap over groups."""
    keys = sorted(set(a) & set(b))
    if not keys:
        return {"diff": float("nan"), "lo": float("nan"), "hi": float("nan"), "n_groups": 0}
    d = np.array([np.mean(b[k]) - np.mean(a[k]) for k in keys])
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), size=(n_boot, len(d)))].mean(axis=1)
    lo, hi = np.quantile(boots, [0.025, 0.975])
    return {"diff": float(d.mean()), "lo": float(lo), "hi": float(hi), "n_groups": len(keys)}


def distinguishable(ci: dict[str, float]) -> bool:
    return not (ci["lo"] <= 0 <= ci["hi"])


def percentile(values: Sequence[float], q: float) -> float:
    return float(np.percentile(values, q)) if len(values) else float("nan")


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value for discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(0, k + 1)) / 2**n
    return min(1.0, 2 * p)
