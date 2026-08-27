from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from simulation.grid import Grid


def _normalise(value: NDArray[np.float64]) -> NDArray[np.float64]:
    low, high = float(np.nanmin(value)), float(np.nanmax(value))
    return np.clip((value - low) / max(high - low, 1e-12), 0.0, 1.0)


def thermal_fingerprint(
    grid: Grid, terms: dict[str, NDArray[np.float64]], ventilation_restriction: NDArray[np.float64]
) -> NDArray[np.float64]:
    short = terms["shortwave_absorbed"]
    longwave = grid.emissivity * terms["longwave_in"]
    net = terms["net_radiation"]
    potential = np.maximum(terms["latent"], 1e-9) / np.maximum(grid.f_veg, 0.05)
    radiation = short / np.maximum(short + longwave, 1e-9)
    storage = terms["storage"] / np.maximum(np.abs(net), 1e-9)
    et_deficit = 1.0 - terms["latent"] / np.maximum(potential, 1e-9)
    anthropogenic = grid.q_anth_wm2 / np.maximum(np.abs(net), 1e-9)
    return np.column_stack(
        [
            _normalise(value)
            for value in (radiation, storage, et_deficit, ventilation_restriction, anthropogenic)
        ]
    )


def dominant_mechanism(fingerprint: NDArray[np.float64]) -> list[str]:
    names = np.array(["radiation", "storage", "et_deficit", "ventilation", "anthropogenic"])
    result: list[str] = []
    for row in fingerprint:
        order = np.argsort(row)[::-1]
        result.append(
            " + ".join(names[order[:2]])
            if row[order[0]] - row[order[1]] <= 0.12
            else str(names[order[0]])
        )
    return result
