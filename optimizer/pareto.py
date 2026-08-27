from __future__ import annotations

import numpy as np


def nondominated(objectives: np.ndarray) -> np.ndarray:
    keep = np.ones(len(objectives), dtype=bool)
    for index, value in enumerate(objectives):
        if not keep[index]:
            continue
        dominated = np.all(objectives <= value, axis=1) & np.any(objectives < value, axis=1)
        if np.any(dominated):
            keep[index] = False
    return np.flatnonzero(keep)


def crowding_distance(objectives: np.ndarray) -> np.ndarray:
    """NSGA-II crowding distance after per-objective [0, 1] normalization."""
    count = len(objectives)
    if count <= 2:
        return np.full(count, np.inf)
    low = objectives.min(axis=0)
    span = np.maximum(objectives.max(axis=0) - low, 1e-12)
    normalized = (objectives - low) / span
    distance = np.zeros(count)
    for column in range(normalized.shape[1]):
        order = np.argsort(normalized[:, column], kind="stable")
        distance[order[[0, -1]]] = np.inf
        distance[order[1:-1]] += normalized[order[2:], column] - normalized[order[:-2], column]
    return distance


def nsga_select(objectives: np.ndarray, size: int) -> np.ndarray:
    remaining = np.arange(len(objectives))
    selected: list[int] = []
    while remaining.size and len(selected) < size:
        local_front = nondominated(objectives[remaining])
        front = remaining[local_front]
        slots = size - len(selected)
        if len(front) <= slots:
            selected.extend(front.tolist())
        else:
            distance = crowding_distance(objectives[front])
            order = np.argsort(-distance, kind="stable")
            selected.extend(front[order[:slots]].tolist())
        remaining = np.delete(remaining, local_front)
    return np.asarray(selected, dtype=int)


def named_indices(objectives: np.ndarray, baseline_exposure: float) -> dict[str, int]:
    maximum = int(np.argmin(objectives[:, 0]))
    normal = objectives / np.maximum(objectives.max(axis=0), 1e-9)
    low_candidates = np.flatnonzero(objectives[:, 0] <= baseline_exposure * 0.88)
    low = (
        int(low_candidates[np.argmin(normal[low_candidates, 1] + normal[low_candidates, 2])])
        if low_candidates.size
        else maximum
    )
    x = normal[:, 1]
    y = normal[:, 0]
    start, end = np.array([x.min(), y[np.argmin(x)]]), np.array([x.max(), y[np.argmax(x)]])
    chord = end - start
    distance = np.abs(chord[0] * (start[1] - y) - (start[0] - x) * chord[1]) / max(
        np.linalg.norm(chord), 1e-9
    )
    return {"maximum_cooling": maximum, "balanced": int(np.argmax(distance)), "low_resource": low}
