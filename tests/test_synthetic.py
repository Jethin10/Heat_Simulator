from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pipeline.synthetic import build_synthetic


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_synthetic_bundle_is_deterministic_and_complete(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    build_synthetic(first, 20)
    build_synthetic(second, 20)

    expected = {
        "baseline.json",
        "buildings.geojson",
        "exposure.bin",
        "grid.bin",
        "kernels.bin",
        "legality.bin",
        "manifest.json",
        "meta.json",
        "preview.png",
        "recorded_run.json",
        "roads.geojson",
        "source.bin",
        "uq",
        "vent.bin",
    }
    assert {path.name for path in first.iterdir()} == expected
    first_files = {
        path.relative_to(first): _digest(path) for path in first.rglob("*") if path.is_file()
    }
    second_files = {
        path.relative_to(second): _digest(path) for path in second.rglob("*") if path.is_file()
    }
    assert first_files == second_files

    manifest = json.loads((first / "manifest.json").read_text())
    baseline = json.loads((first / "baseline.json").read_text())
    assert manifest["grid"] == {"w": 20, "h": 20, "cell_size_m": 12.5}
    assert set(manifest["assets"]) == {
        "grid",
        "kernels",
        "source",
        "exposure",
        "vent",
        "legality",
        "baseline",
        "buildings",
        "roads",
        "recorded_run",
        "preview",
    }
    assert len(baseline["fields"]["tool_exposure"]) == 5 * 20 * 20
    assert len(baseline["fields"]["vent_sensitivity"]) == 20 * 20
    assert (first / "kernels.bin").read_bytes()[:4] == b"HRXK"
    assert len(manifest["uncertainty"]["wind_sets"]) == 5


def test_synthetic_meta_cannot_be_mistaken_for_validation_evidence(tmp_path: Path) -> None:
    out = tmp_path / "block"
    build_synthetic(out, 20)
    meta = json.loads((out / "meta.json").read_text())
    assert meta["synthetic"] is True
    assert meta["evidence_eligible"] is False
