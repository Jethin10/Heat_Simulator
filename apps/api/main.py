from __future__ import annotations

import asyncio
import json
import os
import secrets
from collections import defaultdict, deque
from time import monotonic, perf_counter

import numpy as np
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse

from apps.api.errors import ApiError
from apps.api.schemas import ExportRequest, OptimizeRequest, SimulateRequest
from apps.api.services import (
    encode_float,
    encode_temperature,
    export_data_url,
    kernels_for,
    manifest,
    simulator_for,
    to_interventions,
    uq_kernels_for,
    validate_constraints,
)
from optimizer.nsga import optimize
from optimizer.uncertainty import sensitivity_interval
from simulation.interventions import TOOLS, validate_portfolio

simulate_slots = asyncio.Semaphore(4)
optimize_slot = asyncio.Semaphore(1)
rate_windows: dict[str, deque[float]] = defaultdict(deque)
app = FastAPI(title="HeatRx API", version="1.0.0")
allowed_origins = [
    value.strip()
    for value in os.getenv("HEATRX_ALLOWED_ORIGINS", "http://localhost:3000").split(",")
    if value.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def intervention_error(error: ValueError) -> ApiError:
    message = str(error)
    code = "ERR_INVALID_INTERVENTION"
    if "at least" in message or "contiguous" in message:
        code = "ERR_TOO_SMALL"
    elif "spaced" in message:
        code = "ERR_TOO_CLOSE"
    elif "already" in message:
        code = "ERR_ALREADY_APPLIED"
    elif "illegal" in message:
        code = "ERR_ILLEGAL_CELL"
    return ApiError(400, code, message)


def simulation_error(error: ValueError) -> ApiError:
    message = str(error)
    numerical_markers = ("maximum principle", "non-finite", "singular", "temperature bounds")
    if any(marker in message.lower() for marker in numerical_markers):
        return ApiError(422, "ERR_SOLVER_DIVERGED", message)
    return intervention_error(error)


@app.exception_handler(ApiError)
async def api_error_handler(_request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(
        error.payload(), status_code=error.status_code, headers={"X-Trace-Id": error.trace_id}
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    _request: Request, error: RequestValidationError
) -> JSONResponse:
    errors = [
        {"location": list(item["loc"]), "message": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]
    portfolio_fields = {"interventions", "fixed_interventions", "portfolio"}
    too_large = any(
        item.get("type") == "too_long"
        and any(part in portfolio_fields for part in item["location"])
        for item in errors
    )
    wrapped = ApiError(
        400,
        "ERR_PORTFOLIO_TOO_LARGE" if too_large else "ERR_INVALID_REQUEST",
        "Portfolio exceeds 500 interventions."
        if too_large
        else "Request body does not match the API contract.",
        {"validation": errors},
    )
    return JSONResponse(
        wrapped.payload(), status_code=wrapped.status_code, headers={"X-Trace-Id": wrapped.trace_id}
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(_request: Request, error: Exception) -> JSONResponse:
    wrapped = ApiError(
        500,
        "ERR_INTERNAL",
        "The backend could not complete the request.",
        {"type": type(error).__name__},
    )
    return JSONResponse(
        wrapped.payload(), status_code=500, headers={"X-Trace-Id": wrapped.trace_id}
    )


@app.middleware("http")
async def enforce_limits(request: Request, call_next):
    try:
        declared_size = int(request.headers.get("content-length", "0") or 0)
    except ValueError:
        error = ApiError(400, "ERR_INVALID_REQUEST", "Content-Length must be an integer.")
        return JSONResponse(
            error.payload(), status_code=400, headers={"X-Trace-Id": error.trace_id}
        )
    if declared_size > 1_000_000:
        error = ApiError(413, "ERR_BODY_TOO_LARGE", "Request body exceeds 1 MB.")
        return JSONResponse(
            error.payload(), status_code=413, headers={"X-Trace-Id": error.trace_id}
        )
    # Content-Length is optional and cannot be trusted at a public boundary.
    # Starlette caches this body, so downstream validation can read it again.
    body = await request.body()
    if len(body) > 1_000_000:
        error = ApiError(413, "ERR_BODY_TOO_LARGE", "Request body exceeds 1 MB.")
        return JSONResponse(
            error.payload(), status_code=413, headers={"X-Trace-Id": error.trace_id}
        )
    if request.url.path == "/api/simulate":
        forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        key = forwarded or (request.client.host if request.client else "unknown")
        now = monotonic()
        window = rate_windows[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= 30:
            retry = max(1, int(60 - (now - window[0])))
            error = ApiError(
                429, "ERR_RATE_LIMITED", "Simulation rate limit exceeded.", {"retry_after_s": retry}
            )
            return JSONResponse(
                error.payload(), status_code=429, headers={"X-Trace-Id": error.trace_id}
            )
        window.append(now)
    response = await call_next(request)
    if "X-Trace-Id" not in response.headers:
        response.headers["X-Trace-Id"] = secrets.token_hex(10)
    return response


@app.get("/api/block/{block_id}")
async def get_block(block_id: str) -> dict:
    return manifest(block_id)


@app.post("/api/simulate")
async def simulate(payload: SimulateRequest) -> dict:
    metadata = manifest(payload.block_id)
    if payload.kernel_version != metadata["kernel_version"]:
        raise ApiError(
            409,
            "ERR_KERNEL_VERSION_MISMATCH",
            "Client kernel bundle is stale.",
            {"expected": metadata["kernel_version"], "received": payload.kernel_version},
        )
    portfolio = to_interventions(payload.interventions)
    validate_constraints(portfolio, metadata["defaults"])
    simulator = simulator_for(payload.block_id)
    baseline = simulator.baseline
    await simulate_slots.acquire()
    solve_task = asyncio.create_task(asyncio.to_thread(simulator.run, portfolio))
    release_deferred = False
    try:
        result = await asyncio.wait_for(asyncio.shield(solve_task), timeout=10)
    except TimeoutError as error:
        # The native worker thread cannot be killed. Hold its capacity token
        # until it actually exits so timed-out work cannot exceed the cap.
        release_deferred = True
        solve_task.add_done_callback(lambda _task: simulate_slots.release())
        raise ApiError(
            422, "ERR_SOLVER_DIVERGED", "Accurate simulation exceeded 10 seconds."
        ) from error
    except ValueError as error:
        raise simulation_error(error) from error
    finally:
        if not release_deferred:
            if not solve_task.done():
                try:
                    await asyncio.shield(solve_task)
                except asyncio.CancelledError:
                    release_deferred = True
                    solve_task.add_done_callback(lambda _task: simulate_slots.release())
                except Exception:
                    pass
            if not release_deferred:
                simulate_slots.release()
    mapping = {
        "t_air": result.t_air_k,
        "t_surf": result.t_surface_k,
        "mrt": result.mrt_k,
        "utci": result.utci_k,
        "exposure": result.exposure,
        "wind": result.wind.speed,
    }
    fields = {}
    for name in payload.return_fields:
        fields[name] = (
            encode_float(mapping[name])
            if name in {"exposure", "wind"}
            else encode_temperature(mapping[name])
        )
    delta_exposure = result.total_exposure - baseline.total_exposure
    warnings = []
    response_bundle = kernels_for(payload.block_id)
    tool_lookup = {tool: index for index, tool in enumerate(response_bundle.tools)}
    for item in portfolio:
        if item.tool != "tree":
            continue
        cells = list(item.cells)
        direct_benefit = abs(
            float(np.sum(response_bundle.exposure[tool_lookup[item.tool], cells]))
        )
        ventilation_penalty = float(
            np.sum(response_bundle.vent[cells])
            * (TOOLS[item.tool].porosity_factor - 1.0)
            * item.magnitude
        )
        if ventilation_penalty > 0.35 * max(direct_benefit, 1e-9):
            warnings.append(
                {
                    "code": "VENTILATION_PENALTY",
                    "cells": cells,
                    "penalty_person_k_h": ventilation_penalty,
                    "benefit_person_k_h": direct_benefit,
                    "message": (
                        "Airflow penalty exceeds 35% of the direct cooling benefit; "
                        "porous-flow screening proxy, not CFD."
                    ),
                }
            )
    metrics = {
        "exposure": {
            "baseline": baseline.total_exposure,
            "value": result.total_exposure,
            "delta_pct": delta_exposure / max(baseline.total_exposure, 1e-9) * 100,
        },
        "mean_t_air_k": {
            "baseline": float(baseline.t_air_k.mean()),
            "value": float(result.t_air_k.mean()),
            "delta_k": float(result.t_air_k.mean() - baseline.t_air_k.mean()),
        },
        "peak_t_surf_k": {
            "baseline": float(baseline.t_surface_k.max()),
            "value": float(result.t_surface_k.max()),
            "delta_k": float(result.t_surface_k.max() - baseline.t_surface_k.max()),
        },
        "mean_mrt_k": {
            "baseline": float(baseline.mrt_k.mean()),
            "value": float(result.mrt_k.mean()),
            "delta_k": float(result.mrt_k.mean() - baseline.mrt_k.mean()),
        },
        **result.resources,
        "cooling_roi": -delta_exposure / max(result.resources["cost_paise"] / 10_000_000, 1e-9),
    }
    fingerprint_deltas = [
        {
            "cell": cell,
            **dict(
                zip(
                    ("R", "H", "E", "V", "A"),
                    (result.fingerprints[cell] - baseline.fingerprints[cell]).round(5),
                    strict=True,
                )
            ),
        }
        for item in portfolio
        for cell in item.cells
    ]
    return {
        "run_id": f"sim_{secrets.token_hex(8)}",
        "compute_ms": result.compute_ms,
        "metrics": metrics,
        "fields": fields,
        "fingerprint_deltas": fingerprint_deltas,
        "warnings": warnings,
    }


@app.post("/api/optimize")
async def optimize_endpoint(payload: OptimizeRequest, request: Request):
    if optimize_slot.locked():
        fallback = manifest(payload.block_id).get("assets", {}).get("recorded_run", {}).get("url")
        raise ApiError(
            503,
            "ERR_OPTIMIZER_BUSY",
            "Optimizer is busy.",
            {"queue_position": 1, "recorded_run_url": fallback},
        )
    constraints = payload.constraints.model_dump()
    fixed = to_interventions(payload.fixed_interventions)
    validate_constraints(fixed, constraints)
    simulator = simulator_for(payload.block_id)
    try:
        validate_portfolio(simulator.grid, fixed)
    except ValueError as error:
        raise simulation_error(error) from error
    bundle = kernels_for(payload.block_id)
    legal_tools = [
        tool for index, tool in enumerate(bundle.tools) if np.any(np.isfinite(bundle.source[index]))
    ]
    if not legal_tools:
        raise ApiError(
            400,
            "ERR_NO_LEGAL_PLACEMENT",
            "No tool has a legal placement in this block.",
        )
    minimum_cost = min(TOOLS[tool].cost_paise for tool in legal_tools)
    if constraints["budget_paise"] < minimum_cost:
        raise ApiError(
            400,
            "ERR_INFEASIBLE_BUDGET",
            "Budget is below the cheapest legal intervention unit.",
            {"binding_constraint": "budget_paise", "minimum_budget_paise": minimum_cost},
        )
    # Reserve the single optimizer slot before returning the streaming response,
    # closing the race where two generators could both pass `locked()`.
    await optimize_slot.acquire()

    async def events():
        run_id = f"opt_{secrets.token_hex(8)}"
        started = perf_counter()
        task = None
        try:
            yield {
                "event": "started",
                "data": json.dumps({"run_id": run_id, "estimated_ms": 8000}),
            }
            queue: asyncio.Queue = asyncio.Queue()
            loop = asyncio.get_running_loop()

            def progress(value: dict) -> None:
                loop.call_soon_threadsafe(queue.put_nowait, value)

            task = asyncio.create_task(
                asyncio.to_thread(
                    optimize,
                    bundle,
                    simulator_for(payload.block_id),
                    constraints,
                    payload.population,
                    payload.generations,
                    payload.seed,
                    progress,
                    fixed,
                )
            )
            while not task.done():
                if await request.is_disconnected():
                    task.cancel()
                    return
                try:
                    update = await asyncio.wait_for(queue.get(), timeout=0.25)
                    yield {"event": "generation", "data": json.dumps(update)}
                except TimeoutError:
                    continue
            result = await task
            while not queue.empty():
                yield {"event": "generation", "data": json.dumps(queue.get_nowait())}
            simulator = simulator_for(payload.block_id)
            baseline = simulator.baseline.total_exposure
            plans = []
            for name, candidate in result.plans.items():
                plans.append(
                    {
                        "name": name,
                        "portfolio": [
                            {
                                "tool": item.tool,
                                "cells": list(item.cells),
                                "magnitude": item.magnitude,
                            }
                            for item in candidate.portfolio
                        ],
                        "metrics": {
                            "exposure": candidate.objectives[0],
                            "exposure_reduction_pct": (candidate.objectives[0] / baseline - 1)
                            * 100,
                            "cost_paise": candidate.objectives[1],
                            "water_lpd": candidate.objectives[2],
                            "land_m2": candidate.objectives[3],
                        },
                        "uncertainty": sensitivity_interval(
                            bundle,
                            simulator,
                            candidate.portfolio,
                            seed=payload.seed,
                            wind_bundles=uq_kernels_for(payload.block_id),
                        ),
                    }
                )
            yield {
                "event": "complete",
                "data": json.dumps(
                    {
                        "run_id": run_id,
                        "compute_ms": (perf_counter() - started) * 1000,
                        "generations": result.generations,
                        "seed": result.seed,
                        "objective_scaling": result.objective_scaling,
                        "plans": plans,
                        "pareto_front": [
                            dict(
                                zip(
                                    ("exposure", "cost", "water", "land"),
                                    candidate.objectives,
                                    strict=True,
                                )
                            )
                            for candidate in result.pareto
                        ],
                    }
                ),
            }
        except Exception as error:
            yield {
                "event": "error",
                "data": json.dumps(
                    {
                        "code": "ERR_SOLVER_DIVERGED"
                        if isinstance(error, ValueError)
                        else "ERR_INTERNAL",
                        "message": str(error) or "Optimizer could not complete the run.",
                        "run_id": run_id,
                        "recorded_run_url": manifest(payload.block_id)
                        .get("assets", {})
                        .get("recorded_run", {})
                        .get("url"),
                    }
                ),
            }
        finally:
            if task is not None and not task.done():
                # asyncio cannot stop the worker thread. Keep the concurrency
                # slot reserved until it really exits, even when the client
                # disconnects or cancels the response stream.
                try:
                    await asyncio.shield(task)
                except (asyncio.CancelledError, Exception):
                    pass
            optimize_slot.release()

    return EventSourceResponse(
        events(),
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@app.post("/api/export")
async def export(payload: ExportRequest) -> dict:
    portfolio = to_interventions(payload.portfolio)
    validate_constraints(portfolio, manifest(payload.block_id)["defaults"])
    try:
        await asyncio.to_thread(simulator_for(payload.block_id).run, portfolio)
    except ValueError as error:
        raise intervention_error(error) from error
    url, mime = await asyncio.to_thread(
        export_data_url,
        payload.block_id,
        portfolio,
        payload.format,
        tuple(payload.include),
    )
    return {
        "artifact_id": f"exp_{secrets.token_hex(8)}",
        "format": payload.format,
        "content_type": mime,
        "url": url,
    }
