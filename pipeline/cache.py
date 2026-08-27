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
            return json.loads(marker.read_text(encoding="utf-8")), True
        target.mkdir(parents=True, exist_ok=True)
        result = action(target)
        temporary = target / "result.json.tmp"
        temporary.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(marker)
        return result, False
