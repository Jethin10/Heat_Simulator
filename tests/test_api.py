from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from apps.api.main import app

client = TestClient(app)


def test_block_manifest_contract() -> None:
    response = client.get("/api/block/synthetic-40")
    assert response.status_code == 200
    assert response.json()["kernel_version"] == 1


def test_missing_block_uses_stable_error_contract() -> None:
    response = client.get("/api/block/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "ERR_BLOCK_NOT_FOUND"
    assert error["trace_id"]


def test_simulate_returns_encoded_fields() -> None:
    response = client.post(
        "/api/simulate",
        json={
            "block_id": "synthetic-40",
            "kernel_version": 1,
            "interventions": [],
            "return_fields": ["t_air", "exposure", "wind"],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["fields"]["t_air"]["encoding"] == "int16"
    assert len(base64.b64decode(payload["fields"]["t_air"]["b64"])) == 40 * 40 * 2
    assert payload["fields"]["exposure"]["encoding"] == "float32"


def test_kernel_version_mismatch_is_conflict() -> None:
    response = client.post(
        "/api/simulate",
        json={"block_id": "synthetic-40", "kernel_version": 99, "interventions": []},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ERR_KERNEL_VERSION_MISMATCH"


def test_csv_export_is_frontend_downloadable() -> None:
    response = client.post(
        "/api/export",
        json={"block_id": "synthetic-40", "portfolio": [], "format": "csv"},
    )
    assert response.status_code == 200
    assert response.json()["url"].startswith("data:text/csv;base64,")


def test_optimizer_streams_started_generation_and_three_plans() -> None:
    response = client.post(
        "/api/optimize",
        json={
            "block_id": "synthetic-40",
            "constraints": {"budget_paise": 80_000_000, "water_lpd": 3000, "land_m2": 500},
            "population": 20,
            "generations": 1,
            "seed": 7,
        },
    )
    assert response.status_code == 200
    assert "event: started" in response.text
    assert "event: generation" in response.text
    assert "event: complete" in response.text
    assert all(name in response.text for name in ("maximum_cooling", "balanced", "low_resource"))
