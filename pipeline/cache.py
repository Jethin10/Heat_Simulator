from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any


def content_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


class StageCache:
    """Small content-addressed stage cache with atomic completion markers."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def run(self, stage: str, inputs: dict, action: Callable[[Path], dict]) -> tuple[dict, bool]:
        key = content_hash({"stage": stage, "inputs": inputs})
        target = self.root / stage / key
        marker = target / "result.json"
        if marker.is_file():
            result = json.loads(marker.read_text(encoding="utf-8"))
            self._write_latest(stage, key, result)
            return result, True
        target.mkdir(parents=True, exist_ok=True)
        result = action(target)
        temporary = target / "result.json.tmp"
        temporary.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(marker)
        self._write_latest(stage, key, result)
        return result, False

    def _write_latest(self, stage: str, key: str, result: dict) -> None:
        latest = self.root / stage / "latest.json"
        temporary = latest.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"key": key, "result": result}, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(latest)

    def latest(self, stage: str) -> dict:
        path = self.root / stage / "latest.json"
        if not path.is_file():
            raise FileNotFoundError(f"stage '{stage}' has no cached result")
        return json.loads(path.read_text(encoding="utf-8"))["result"]

    def latest_key(self, stage: str) -> str:
        path = self.root / stage / "latest.json"
        if not path.is_file():
            raise FileNotFoundError(f"stage '{stage}' has no cached result")
        return str(json.loads(path.read_text(encoding="utf-8"))["key"])
