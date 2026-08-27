from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from simulation.grid import Weather, synthetic_grid
from simulation.simulator import Simulator


def main() -> None:
    root = Path("tests/golden")
    root.mkdir(parents=True, exist_ok=True)
    result = Simulator(
        synthetic_grid(12, 5.0),
        Weather(solar_zenith_deg=31.25, solar_azimuth_deg=247.5),
    ).baseline
    arrays = {
        "surface.npy": result.t_surface_k,
        "air.npy": result.t_air_k,
        "fingerprints.npy": result.fingerprints,
    }
    hashes = []
    for name, values in arrays.items():
        path = root / name
        np.save(path, values, allow_pickle=False)
        hashes.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}")
    (root / "SHA256SUMS").write_text("\n".join(hashes) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
