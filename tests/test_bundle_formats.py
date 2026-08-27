from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pipeline.pack import (
    BundleFormatError,
    read_grid,
    read_kernels,
    read_legality,
    read_response,
    validate_response_bundle,
    write_kernel_bundle,
)
from pipeline.synthetic import build_synthetic
from simulation.kernels import KernelBundle, KernelPatch


def test_grid_and_response_identity_contract(tmp_path: Path) -> None:
    root = tmp_path / "block"
    build_synthetic(root, 20)
    header, fields = read_grid(root / "grid.bin")
    assert (header.width, header.height) == (20, 20)
    assert len(fields) == 15
    validate_response_bundle(root)


def test_physics_kernel_bundle_roundtrips_through_frozen_format(tmp_path: Path) -> None:
    patch = KernelPatch(0, 0, 0, 2, 1, np.array([[0.1, 0.05]]), 0.98)
    source = np.array([[-1.0, np.nan, np.nan, np.nan]])
    exposure = np.array([[-2.0, np.nan, np.nan, np.nan]])
    bundle = KernelBundle(2, 2, {0: patch}, source, exposure, np.arange(4.0), ("tree",))
    write_kernel_bundle(tmp_path, bundle, 123, 270)
    validate_response_bundle(tmp_path)
    unpacked = read_kernels(tmp_path / "kernels.bin")
    assert np.allclose(unpacked["patches"][0][-1], patch.values, atol=1e-3)


@pytest.mark.parametrize(
    ("reader", "filename"),
    [(read_grid, "grid.bin"), (read_kernels, "kernels.bin")],
)
def test_binary_readers_reject_wrong_magic_and_version(
    tmp_path: Path, reader, filename: str
) -> None:
    root = tmp_path / "block"
    build_synthetic(root, 20)
    original = (root / filename).read_bytes()
    wrong_magic = tmp_path / f"magic-{filename}"
    wrong_magic.write_bytes(b"NOPE" + original[4:])
    with pytest.raises(BundleFormatError, match="expected") as magic_error:
        reader(wrong_magic)
    assert magic_error.value.code == "WRONG_MAGIC"
    wrong_version = tmp_path / f"version-{filename}"
    wrong_version.write_bytes(original[:4] + (99).to_bytes(4, "little") + original[8:])
    with pytest.raises(BundleFormatError, match="version") as version_error:
        reader(wrong_version)
    assert version_error.value.code == "WRONG_VERSION"


@pytest.mark.parametrize(
    ("filename", "reader"),
    [
        ("source.bin", lambda path: read_response(path, b"HRXS")),
        ("exposure.bin", lambda path: read_response(path, b"HRXE")),
        ("vent.bin", lambda path: read_response(path, b"HRXV")),
        ("legality.bin", read_legality),
    ],
)
def test_all_response_readers_reject_incompatible_headers(
    tmp_path: Path, filename: str, reader
) -> None:
    root = tmp_path / "block"
    build_synthetic(root, 20)
    original = (root / filename).read_bytes()
    damaged = tmp_path / filename
    damaged.write_bytes(b"NOPE" + original[4:])
    with pytest.raises(BundleFormatError) as error:
        reader(damaged)
    assert error.value.code == "WRONG_MAGIC"


def test_five_uq_sets_are_complete_and_recorded_set_is_alias(tmp_path: Path) -> None:
    root = tmp_path / "block"
    build_synthetic(root, 20)
    directions = (240, 255, 270, 285, 300)
    for direction in directions:
        wind_root = root / "uq" / f"wind-{direction}"
        kernel = read_kernels(wind_root / "kernels.bin")
        source = read_response(wind_root / "source.bin", b"HRXS")
        exposure = read_response(wind_root / "exposure.bin", b"HRXE")
        vent = read_response(wind_root / "vent.bin", b"HRXV")
        assert {kernel["wind_dir"], source["wind_dir"], exposure["wind_dir"], vent["wind_dir"]} == {
            direction
        }
        assert len({kernel["hash"], source["hash"], exposure["hash"], vent["hash"]}) == 1
    for name in ("kernels.bin", "source.bin", "exposure.bin", "vent.bin"):
        assert (root / name).read_bytes() == (root / "uq" / "wind-270" / name).read_bytes()
