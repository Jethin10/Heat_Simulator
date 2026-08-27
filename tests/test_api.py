from __future__ import annotations

import base64
import json

import pytest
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
    assert response.headers["x-trace-id"] == error["trace_id"]


def test_only_the_four_planned_api_endpoints_are_exposed() -> None:
    routes = {
        (method, route.path)
        for route in app.routes
        for method in getattr(route, "methods", set())
        if route.path.startswith("/api/")
    }
    assert routes == {
        ("GET", "/api/block/{block_id}"),
        ("POST", "/api/simulate"),
        ("POST", "/api/optimize"),
        ("POST", "/api/export"),
    }


def test_malformed_request_uses_stable_validation_contract() -> None:
    response = client.post("/api/simulate", json={"block_id": "synthetic-40"})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "ERR_INVALID_REQUEST"
    assert error["details"]["validation"]
    assert response.headers["x-trace-id"] == error["trace_id"]


def test_portfolios_above_500_are_rejected_before_simulation() -> None:
    item = {"tool": "tree", "cells": [0], "magnitude": 1.0}
    response = client.post(
        "/api/simulate",
        json={
            "block_id": "synthetic-40",
            "kernel_version": 1,
            "interventions": [item] * 501,
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ERR_PORTFOLIO_TOO_LARGE"


def test_body_larger_than_one_mb_is_rejected() -> None:
    response = client.post(
        "/api/simulate",
        content=b"{" + b" " * 1_000_001 + b"}",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "ERR_BODY_TOO_LARGE"
    assert response.headers["x-trace-id"] == error["trace_id"]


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


def test_pdf_and_geojson_exports_are_valid_frontend_artifacts() -> None:
    pdf = client.post(
        "/api/export",
        json={"block_id": "synthetic-40", "portfolio": [], "format": "pdf"},
    )
    assert pdf.status_code == 200
    pdf_bytes = base64.b64decode(pdf.json()["url"].split(",", 1)[1])
    assert pdf_bytes.startswith(b"%PDF-")

    geojson = client.post(
        "/api/export",
        json={"block_id": "synthetic-40", "portfolio": [], "format": "geojson"},
    )
    assert geojson.status_code == 200
    geojson_bytes = base64.b64decode(geojson.json()["url"].split(",", 1)[1])
    assert json.loads(geojson_bytes) == {"type": "FeatureCollection", "features": []}


def test_infeasible_optimizer_budget_names_minimum_viable_value() -> None:
    response = client.post(
        "/api/optimize",
        json={
            "block_id": "synthetic-40",
            "constraints": {"budget_paise": 1, "water_lpd": 3000, "land_m2": 500},
            "population": 20,
            "generations": 1,
        },
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "ERR_INFEASIBLE_BUDGET"
    assert error["details"]["minimum_budget_paise"] > 1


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
    generation = next(
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ") and '"hypervolume"' in line
    )
    assert generation["hypervolume"] >= 0
    assert all(name in response.text for name in ("maximum_cooling", "balanced", "low_resource"))
    complete = next(
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ") and '"plans"' in line
    )
    maximum_cooling = next(
        plan for plan in complete["plans"] if plan["name"] == "maximum_cooling"
    )
    certified = client.post(
        "/api/simulate",
        json={
            "block_id": "synthetic-40",
            "kernel_version": 1,
            "interventions": maximum_cooling["portfolio"],
            "return_fields": [],
        },
    )
    assert certified.status_code == 200, certified.text
    assert maximum_cooling["metrics"]["exposure"] == pytest.approx(
        certified.json()["metrics"]["exposure"]["value"]
    )
