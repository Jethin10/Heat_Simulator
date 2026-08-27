from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import spearmanr


@dataclass(frozen=True)
class ValidationMetrics:
    mae_k: float
    rmse_k: float
    r2: float
    bias_k: float
    top_decile_spearman: float
    train_cells: int
    test_cells: int


def deterministic_split(
    valid: np.ndarray, train_fraction: float = 0.60, seed: int = 42
) -> tuple[np.ndarray, np.ndarray]:
    indices = np.flatnonzero(np.asarray(valid, dtype=bool).ravel())
    if indices.size < 10:
        raise ValueError("satellite validation requires at least 10 valid cells")
    rng = np.random.default_rng(seed)
    shuffled = rng.permutation(indices)
    split = int(round(len(shuffled) * train_fraction))
    return np.sort(shuffled[:split]), np.sort(shuffled[split:])


def satellite_metrics(
    modelled_k: np.ndarray,
    observed_k: np.ndarray,
    valid: np.ndarray,
    seed: int = 42,
) -> ValidationMetrics:
    modelled = np.asarray(modelled_k, dtype=np.float64).ravel()
    observed = np.asarray(observed_k, dtype=np.float64).ravel()
    if modelled.shape != observed.shape or modelled.shape != np.asarray(valid).ravel().shape:
        raise ValueError("validation arrays must have identical shapes")
    train, test = deterministic_split(valid, seed=seed)
    predicted, actual = modelled[test], observed[test]
    residual = predicted - actual
    denominator = float(np.sum((actual - actual.mean()) ** 2))
    r2 = 1.0 - float(np.sum(residual**2)) / denominator if denominator > 0 else 0.0
    threshold = np.percentile(actual, 90)
    top = actual >= threshold
    correlation = spearmanr(predicted[top], actual[top]).statistic if top.sum() >= 3 else np.nan
    return ValidationMetrics(
        float(np.mean(np.abs(residual))),
        float(np.sqrt(np.mean(residual**2))),
        r2,
        float(np.mean(residual)),
        float(np.nan_to_num(correlation)),
        len(train),
        len(test),
    )
