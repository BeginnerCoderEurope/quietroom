"""Single-source-of-truth acoustic material catalog loader (schemas/material_catalog.json)."""

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = REPO_ROOT / "schemas" / "material_catalog.json"


def load_material_catalog() -> dict:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


_DATA = load_material_catalog()

OCTAVE_BANDS_HZ: list[int] = list(_DATA["octave_bands_hz"])
DEFAULT_MATERIAL: str = _DATA["default_fallback"]
MATERIAL_CATALOG: dict[str, dict] = {k: v["fem"] for k, v in _DATA["materials"].items()}
ABSORPTION_CATALOG: dict[str, list[float]] = {
    k: list(v["octave_absorption_alpha"]) for k, v in _DATA["materials"].items()
}
UNCERTAINTY_PRIORS: dict[str, dict[str, tuple[float, float]]] = {
    k: {pk: tuple(pv) for pk, pv in v["uncertainty_prior"].items()}
    for k, v in _DATA["materials"].items()
    if "uncertainty_prior" in v
}
