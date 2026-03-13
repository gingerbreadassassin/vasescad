"""YAML configuration loading and validation."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml

type Point = tuple[float, float]
type Profile = list[Point]

SHAPES: dict[str, dict[str, list[str]]] = {
    "circle": {"coeffs": ["r"]},
    "ellipse": {"coeffs": ["A", "B", "r"]},
    "parabola": {"coeffs": ["A"]},
    "hyperbola": {"coeffs": ["A", "B"]},
    "line": {"coeffs": []},
}

DEFAULTS: dict[str, Any] = {
    "name": "vase",
    "fill_bottom": False,
    "resolution": 64,
    "curve_points": 50,
}


def load_config(path: str | Path) -> dict[str, Any]:
    """Load and validate a YAML vase definition file."""
    with open(path) as f:
        cfg = yaml.safe_load(f)

    for key, val in DEFAULTS.items():
        cfg.setdefault(key, val)

    for field in ("initial_diameter", "wall_thickness", "curves"):
        if field not in cfg:
            raise ValueError(f"Missing required field: {field}")

    if cfg["initial_diameter"] < 0:
        raise ValueError("initial_diameter must be >= 0")
    if cfg["wall_thickness"] <= 0:
        raise ValueError("wall_thickness must be > 0")
    if not cfg["curves"]:
        raise ValueError("At least one curve is required")

    for i, curve in enumerate(cfg["curves"]):
        _validate_curve(curve, i)

    if "print_volume" in cfg:
        _validate_print_volume(cfg["print_volume"])

    return cfg


def _validate_curve(curve: dict[str, Any], idx: int) -> None:
    for field in ("shape", "height"):
        if field not in curve:
            raise ValueError(f"Curve {idx}: missing '{field}'")

    shape = curve["shape"]
    if shape not in SHAPES:
        raise ValueError(f"Curve {idx}: unknown shape '{shape}'")

    if shape != "line":
        if "profile" not in curve:
            raise ValueError(f"Curve {idx}: missing 'profile'")
        if curve["profile"] not in ("concave", "convex"):
            raise ValueError(f"Curve {idx}: profile must be 'concave' or 'convex'")

    coeffs = curve.get("coefficients", {})
    for name in SHAPES[shape]["coeffs"]:
        if name not in coeffs:
            raise ValueError(f"Curve {idx} ({shape}): missing coefficient '{name}'")

    curve.setdefault("cutoff", 0)
    curve.setdefault("rotated", False)

    if curve["rotated"] and shape not in ("parabola", "hyperbola"):
        raise ValueError(f"Curve {idx}: 'rotated' only valid for parabola/hyperbola")
    if curve["cutoff"] < 0:
        raise ValueError(f"Curve {idx}: cutoff must be >= 0")

    H = abs(curve["height"])
    cutoff = curve["cutoff"]

    if shape == "circle":
        r = coeffs["r"]
        if r <= 0:
            raise ValueError(f"Curve {idx} (circle): r must be > 0")
        if cutoff + H > r + 1e-9:
            raise ValueError(
                f"Curve {idx} (circle): cutoff + |height| = {cutoff + H:.2f} "
                f"exceeds arc radius r = {r}"
            )
    elif shape == "ellipse":
        A, B, r = coeffs["A"], coeffs["B"], coeffs["r"]
        if A <= 0 or B <= 0 or r <= 0:
            raise ValueError(f"Curve {idx} (ellipse): A, B, r must all be > 0")
        a = r / math.sqrt(A)
        if cutoff + H > a + 1e-9:
            raise ValueError(
                f"Curve {idx} (ellipse): cutoff + |height| = {cutoff + H:.2f} "
                f"exceeds height semi-axis a = {a:.2f}"
            )
    elif shape == "parabola":
        if coeffs["A"] <= 0:
            raise ValueError(f"Curve {idx} (parabola): A must be > 0")
    elif shape == "hyperbola":
        if coeffs["A"] <= 0 or coeffs["B"] <= 0:
            raise ValueError(f"Curve {idx} (hyperbola): A and B must be > 0")


def _validate_print_volume(pv: Any) -> None:
    if not isinstance(pv, dict):
        raise ValueError("print_volume must be a mapping")
    for key in pv:
        if key not in ("diameter", "height"):
            raise ValueError(f"print_volume: unknown key '{key}'")
    for key in ("diameter", "height"):
        if key in pv:
            val = pv[key]
            if not isinstance(val, (int, float)) or val <= 0:
                raise ValueError(f"print_volume.{key} must be a positive number")
