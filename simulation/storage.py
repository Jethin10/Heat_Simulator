from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from simulation.grid import Grid

_OHM = {
    0: (0.38, 0.56, -27.3),
    1: (0.36, 0.23, -19.3),
    2: (0.34, 0.32, -27.4),
    3: (0.32, 0.54, -27.4),
    4: (0.50, 0.21, -39.1),
    5: (0.11, 0.11, -12.3),
}


def storage_flux(
    grid: Grid,
    net_radiation: NDArray[np.float64],
    derivative_wm2_h: NDArray[np.float64] | float = -80.0,
) -> NDArray[np.float64]:
    coefficients = np.array([_OHM.get(int(value), _OHM[0]) for value in grid.land_class])
    return (
        coefficients[:, 0] * net_radiation
        + coefficients[:, 1] * derivative_wm2_h
        + coefficients[:, 2]
    )
