from __future__ import annotations

from dataclasses import asdict

import numpy as np
from scipy.optimize import least_squares

from pipeline.thermal import aggregate_area_weighted
from simulation.grid import Calibration
from simulation.simulator import Simulator
from simulation.validation import deterministic_split, satellite_metrics


def _comparison_grid(
    values: np.ndarray, grid_cell_m: float, observed_shape: tuple[int, int], observed_cell_m: float
) -> np.ndarray:
    shaped = np.asarray(values, dtype=np.float64)
    if shaped.shape == observed_shape:
        return shaped
    ratio = observed_cell_m / grid_cell_m
    if ratio >= 1 and np.isclose(ratio, round(ratio)):
        aggregated = aggregate_area_weighted(shaped, grid_cell_m, observed_cell_m)
        if aggregated.shape == observed_shape:
            return aggregated

    # Landsat pixels rarely divide a 500 m block exactly. Use separable area
    # overlap weights over the common footprint instead of upsampling Landsat.
    def weights(source_size: int, target_size: int) -> np.ndarray:
        edges = np.linspace(0.0, float(source_size), target_size + 1)
        matrix = np.zeros((target_size, source_size), dtype=np.float64)
        for target in range(target_size):
            left, right = edges[target], edges[target + 1]
            first, last = int(np.floor(left)), int(np.ceil(right))
            for source in range(max(0, first), min(source_size, last)):
                matrix[target, source] = max(
                    0.0, min(right, source + 1.0) - max(left, float(source))
                )
            matrix[target] /= max(matrix[target].sum(), 1e-12)
        return matrix

    wy = weights(shaped.shape[0], observed_shape[0])
    wx = weights(shaped.shape[1], observed_shape[1])
    return wy @ shaped @ wx.T


def fit_calibration(
    grid,
    weather,
    observed_k: np.ndarray,
    valid: np.ndarray,
    observed_cell_m: float,
    seed: int = 42,
    max_nfev: int = 18,
) -> tuple[Calibration, dict, np.ndarray, np.ndarray]:
    observed = np.asarray(observed_k, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool) & np.isfinite(observed)
    train, _test = deterministic_split(valid, seed=seed)

    def objective(parameters: np.ndarray) -> np.ndarray:
        calibration = Calibration(*map(float, parameters))
        modelled = (
            Simulator(grid, weather, calibration).run().t_surface_k.reshape(grid.height, grid.width)
        )
        compared = _comparison_grid(
            modelled, grid.cell_size_m, observed.shape, observed_cell_m
        ).ravel()
        return compared[train] - observed.ravel()[train]

    fitted = least_squares(
        objective,
        x0=np.asarray([4.0, 900.0, 0.45]),
        bounds=(np.asarray([1.0, 400.0, 0.10]), np.asarray([15.0, 2000.0, 0.90])),
        max_nfev=max_nfev,
        x_scale=np.asarray([4.0, 900.0, 0.45]),
    )
    calibration = Calibration(*map(float, fitted.x))
    modelled_grid = (
        Simulator(grid, weather, calibration).run().t_surface_k.reshape(grid.height, grid.width)
    )
    compared = _comparison_grid(modelled_grid, grid.cell_size_m, observed.shape, observed_cell_m)
    metrics = satellite_metrics(compared, observed, valid, seed=seed)
    details = {
        **asdict(metrics),
        "optimizer_success": bool(fitted.success),
        "optimizer_evaluations": int(fitted.nfev),
        "protocol": "parameters fitted on deterministic 60%; metrics reported on held-out 40%",
    }
    residual = np.where(valid, compared - observed, np.nan)
    return calibration, details, compared, residual
