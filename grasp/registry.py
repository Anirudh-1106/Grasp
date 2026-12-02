"""Minimal model registry: pickled models + JSON metadata in a directory.

MLflow (pip install grasp[ops]) can replace this; `log_to_mlflow` mirrors metrics when installed.
"""

from __future__ import annotations

import json
import os
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ModelRegistry:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or os.environ.get("GRASP_MODEL_DIR", "./models_store"))
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, name: str, model: Any, metrics: dict | None = None, params: dict | None = None) -> Path:
        path = self.root / f"{name}.pkl"
        with open(path, "wb") as f:
            pickle.dump(model, f)
        meta = {"name": name, "saved_at": datetime.now(timezone.utc).isoformat(), "metrics": metrics or {},
                "params": params or {}, "class": type(model).__name__}
        (self.root / f"{name}.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        log_to_mlflow(name, metrics or {}, params or {})
        return path

    def load(self, name: str) -> Any | None:
        path = self.root / f"{name}.pkl"
        if not path.exists():
            return None
        with open(path, "rb") as f:
            return pickle.load(f)   # only models this deployment wrote itself are loaded

    def meta(self, name: str) -> dict | None:
        p = self.root / f"{name}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def list(self) -> list[dict]:
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.root.glob("*.json"))]


def log_to_mlflow(name: str, metrics: dict, params: dict):
    try:
        import mlflow
    except ImportError:
        return
    with mlflow.start_run(run_name=name):
        mlflow.log_params({k: str(v) for k, v in params.items()})
        mlflow.log_metrics({k: float(v) for k, v in metrics.items() if isinstance(v, (int, float))})
