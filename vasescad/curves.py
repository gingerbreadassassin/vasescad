"""Raw curve math and per-segment point computation."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from vasescad.config import Point


def compute_curve(
    r_start: float,
    z_start: float,
    curve: dict[str, Any],
    num_points: int,
) -> tuple[list[Point], bool]:
    """Compute profile points for one curve segment.

    Returns (points, axis_crossed) where *points* is [(r, z), ...].
    """
    shape = curve["shape"]
    coeffs = curve.get("coefficients", {})
    height = curve["height"]

    H = abs(height)
    if H == 0 or num_points < 2:
        return [(r_start, z_start)], False

    if shape == "line":
        end_radius = _resolve_end_radius(coeffs.get("end_radius"), r_start)
        return _compute_line(r_start, z_start, end_radius, H, num_points)

    profile = curve["profile"]
    cutoff = curve.get("cutoff", 0)
    rotated = curve.get("rotated", False)

    sign = 1.0 if profile == "concave" else -1.0
    apex_at_end = height < 0

    decelerating = (shape == "parabola" and not rotated) or (
        shape == "hyperbola" and rotated
    )
    if decelerating != apex_at_end:
        sign = -sign

    raw = _get_raw_func(shape, rotated, coeffs)

    if apex_at_end:
        dr_base = raw(H + cutoff)

    points: list[Point] = []
    axis_crossed = False

    for i in range(num_points):
        dz = H * i / (num_points - 1)

        if apex_at_end:
            dr = dr_base - raw(H - dz + cutoff)
        else:
            dr = raw(cutoff + dz) - raw(cutoff)

        radius = r_start + sign * dr
        z = z_start + dz

        if radius <= 0:
            if i > 0:
                r_prev, z_prev = points[-1]
                if r_prev > 0:
                    frac = r_prev / (r_prev - radius)
                    z = z_prev + frac * (z - z_prev)
            points.append((0.0, z))
            axis_crossed = True
            break

        points.append((radius, z))

    return points, axis_crossed


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_RawFunc = Callable[[float, dict[str, Any]], float]


def _resolve_end_radius(raw: Any, r_start: float) -> float:
    if raw is None:
        return r_start
    if isinstance(raw, str) and raw[:1] in ("+", "-"):
        return r_start + float(raw)
    return float(raw)


def _compute_line(
    r_start: float,
    z_start: float,
    end_radius: float,
    H: float,
    num_points: int,
) -> tuple[list[Point], bool]:
    points: list[Point] = []
    axis_crossed = False

    for i in range(num_points):
        frac = i / (num_points - 1)
        dz = H * frac
        radius = r_start + (end_radius - r_start) * frac

        if radius <= 0:
            if r_start != end_radius:
                cross_frac = r_start / (r_start - end_radius)
                points.append((0.0, z_start + H * cross_frac))
            else:
                points.append((0.0, z_start + dz))
            axis_crossed = True
            break

        points.append((radius, z_start + dz))

    return points, axis_crossed


# ---------------------------------------------------------------------------
# Raw shape functions — each returns unsigned radius offset at parameter t
# (distance from the apex along the height axis).
# ---------------------------------------------------------------------------


def _raw_circle(t: float, coeffs: dict[str, Any]) -> float:
    r = coeffs["r"]
    ratio = min(t / r, 1.0)
    return r * (1.0 - math.sqrt(max(0.0, 1.0 - ratio * ratio)))


def _raw_ellipse(t: float, coeffs: dict[str, Any]) -> float:
    r = coeffs["r"]
    a = r / math.sqrt(coeffs["A"])
    b = r / math.sqrt(coeffs["B"])
    ratio = min(t / a, 1.0)
    return b * (1.0 - math.sqrt(max(0.0, 1.0 - ratio * ratio)))


def _raw_parabola(t: float, coeffs: dict[str, Any]) -> float:
    A = coeffs["A"]
    return math.sqrt(max(0.0, t / A))


def _raw_parabola_rotated(t: float, coeffs: dict[str, Any]) -> float:
    A = coeffs["A"]
    return A * t * t


def _raw_hyperbola(t: float, coeffs: dict[str, Any]) -> float:
    A, B = coeffs["A"], coeffs["B"]
    return A * (math.sqrt(1.0 + (t / B) ** 2) - 1.0)


def _raw_hyperbola_rotated(t: float, coeffs: dict[str, Any]) -> float:
    A, B = coeffs["A"], coeffs["B"]
    return (B / A) * math.sqrt(max(0.0, t * t + 2.0 * A * t))


def _get_raw_func(
    shape: str, rotated: bool, coeffs: dict[str, Any]
) -> Callable[[float], float]:
    funcs: dict[tuple[str, bool], _RawFunc] = {
        ("circle", False): _raw_circle,
        ("ellipse", False): _raw_ellipse,
        ("parabola", False): _raw_parabola,
        ("parabola", True): _raw_parabola_rotated,
        ("hyperbola", False): _raw_hyperbola,
        ("hyperbola", True): _raw_hyperbola_rotated,
    }
    key = (shape, bool(rotated))
    if key not in funcs:
        raise ValueError(f"No raw function for shape={shape}, rotated={rotated}")
    fn = funcs[key]
    return lambda t: fn(t, coeffs)
