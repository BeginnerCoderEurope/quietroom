"""Portable relative path helpers for cross-tier JSON artifacts (ISS-32)."""

import os
from pathlib import Path


def resolve_sim_path(sim_json_path: Path, raw_path: str | Path) -> Path:
    """Resolve a path from simulation.json relative to the JSON file's parent directory."""
    p = Path(raw_path)
    if p.is_absolute():
        return p
    return (Path(sim_json_path).resolve().parent / p).resolve()


def to_relative_path(base_dir: Path, target_path: Path) -> str:
    """Express target_path relative to base_dir using POSIX forward slashes."""
    rel = os.path.relpath(Path(target_path).resolve(), Path(base_dir).resolve())
    return Path(rel).as_posix()
