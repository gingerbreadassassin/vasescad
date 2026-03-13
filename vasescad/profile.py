"""Profile assembly: outer/inner wall construction and print-volume checks."""

from __future__ import annotations

import math
from typing import Any

from vasescad.config import Point, Profile
from vasescad.curves import compute_curve


def build_profile(config: dict[str, Any]) -> tuple[Profile, list[dict[str, Any]]]:
    """Chain all curve segments into the outer profile.

    Returns (outer_points, segment_info).
    """
    r = config["initial_diameter"] / 2.0
    z = 0.0
    num_pts: int = config.get("curve_points", 50)

    outer: Profile = [(r, z)]
    segments: list[dict[str, Any]] = []

    for i, curve in enumerate(config["curves"]):
        z_start = z
        points, crossed = compute_curve(r, z, curve, num_pts)

        if len(points) > 1:
            outer.extend(points[1:])

        r, z = points[-1] if points else (r, z)

        segments.append(
            {
                "index": i,
                "shape": curve["shape"],
                "profile": curve.get("profile", "n/a"),
                "z_start": z_start,
                "z_end": z,
            }
        )

        if crossed:
            break

    return outer, segments


def build_cross_section(
    outer: Profile,
    wall_thickness: float,
    fill_bottom: bool,
    initial_diameter: float,
    *,
    solid: bool = False,
) -> tuple[Profile, Profile]:
    """Build the closed 2D polygon for rotate_extrude().

    When *solid* is True, generates a filled solid profile (no inner wall)
    suitable for slicer vase/spiral mode where the slicer controls wall
    thickness.

    Inner wall is offset along the inward normal to the outer curve so wall
    thickness is uniform perpendicular to the surface.

    Returns (polygon_points, inner_profile).
    """
    inner = _inner_profile_by_normal_offset(outer, wall_thickness)

    if solid:
        polygon = _build_solid_polygon(outer)
        polygon = _deduplicate_points(polygon)
        return polygon, inner

    if fill_bottom and initial_diameter > 0:
        inner_used = _trim_inner_for_fill(inner, wall_thickness)
    else:
        inner_used = list(inner)

    polygon: Profile = []

    if initial_diameter == 0:
        polygon.extend(outer)
        polygon.extend(reversed(inner_used))
    elif fill_bottom:
        polygon.append((0.0, 0.0))
        polygon.extend(outer)
        inner_rev = list(reversed(inner_used))
        polygon.extend(inner_rev)
        if inner_rev:
            last_r, last_z = inner_rev[-1]
            if last_r > 0:
                polygon.append((0.0, last_z))
        polygon.append((0.0, 0.0))
    else:
        polygon.extend(outer)
        polygon.extend(reversed(inner_used))

    polygon = _deduplicate_points(polygon)
    return polygon, inner


def check_print_volume(
    outer: Profile,
    segments: list[dict[str, Any]],
    config: dict[str, Any],
) -> list[str]:
    """Compare the profile against print_volume constraints.

    Returns a list of warning strings (empty if everything fits).
    """
    pv = config.get("print_volume")
    if not pv:
        return []

    outer_r = [p[0] for p in outer]
    max_diameter = max(outer_r) * 2 if outer_r else 0
    total_height = segments[-1]["z_end"] if segments else 0

    warnings: list[str] = []

    pv_diam = pv.get("diameter")
    if pv_diam is not None and max_diameter > pv_diam + 1e-6:
        excess = max_diameter - pv_diam
        warnings.append(
            f"Model diameter {max_diameter:.1f}mm exceeds "
            f"print volume diameter {pv_diam:.0f}mm (by {excess:.1f}mm)"
        )

    pv_height = pv.get("height")
    if pv_height is not None and total_height > pv_height + 1e-6:
        excess = total_height - pv_height
        warnings.append(
            f"Model height {total_height:.1f}mm exceeds "
            f"print volume height {pv_height:.0f}mm (by {excess:.1f}mm)"
        )

    return warnings


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _inward_normal_at(
    points: Profile, i: int
) -> tuple[float, float] | None:
    """Unit inward normal (toward r=0) at point *i*.

    Uses central differences (one-sided at endpoints).
    Returns (nr, nz) or None if the tangent is degenerate.
    """
    n = len(points)
    if n < 2:
        return None
    if i == 0:
        dr = points[1][0] - points[0][0]
        dz = points[1][1] - points[0][1]
    elif i == n - 1:
        dr = points[-1][0] - points[-2][0]
        dz = points[-1][1] - points[-2][1]
    else:
        dr = points[i + 1][0] - points[i - 1][0]
        dz = points[i + 1][1] - points[i - 1][1]
    length = math.sqrt(dr * dr + dz * dz)
    if length < 1e-12:
        return None
    # Tangent T = (dr, dz); inward normal N = (-dz, dr) (points toward axis).
    nr = -dz / length
    nz = dr / length
    return (nr, nz)


def _inner_profile_by_normal_offset(
    outer: Profile, wall_thickness: float
) -> Profile:
    """Offset each outer point along its inward normal by *wall_thickness*."""
    inner: Profile = []
    for i, (r, z) in enumerate(outer):
        n = _inward_normal_at(outer, i)
        if n is None:
            inner.append((max(0.0, r - wall_thickness), z))
            continue
        nr, nz = n
        r_in = r + wall_thickness * nr
        z_in = z + wall_thickness * nz
        inner.append((max(0.0, r_in), z_in))
    return inner


def _build_solid_polygon(outer: Profile) -> Profile:
    """Solid cross-section polygon (no inner wall).

    Closes the profile through the rotation axis for slicer vase/spiral mode.
    """
    polygon: Profile = [(0.0, 0.0)]
    polygon.extend(outer)
    top_r, top_z = outer[-1]
    if top_r > 0:
        polygon.append((0.0, top_z))
    polygon.append((0.0, 0.0))
    return polygon


def _trim_inner_for_fill(inner: Profile, wall_thickness: float) -> Profile:
    """Trim inner profile to start at z >= wall_thickness (solid bottom)."""
    trimmed: Profile = []

    for j, (r, z) in enumerate(inner):
        if z >= wall_thickness:
            if not trimmed and j > 0:
                r0, z0 = inner[j - 1]
                if z0 < wall_thickness < z and z != z0:
                    frac = (wall_thickness - z0) / (z - z0)
                    r_interp = r0 + frac * (r - r0)
                    trimmed.append((max(0.0, r_interp), wall_thickness))
            trimmed.append((r, z))

    if not trimmed:
        return [(0.0, inner[-1][1])]
    return trimmed


def _deduplicate_points(pts: Profile) -> Profile:
    """Remove consecutive duplicate points."""
    if not pts:
        return pts
    result = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - result[-1][0]) > 1e-6 or abs(p[1] - result[-1][1]) > 1e-6:
            result.append(p)
    return result
