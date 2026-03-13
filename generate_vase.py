#!/usr/bin/env python3
"""Generate OpenSCAD vase files from YAML curve definitions.

Reads a YAML file describing a vase as a series of curve segments,
computes the 2D profile, generates a cross-section preview image,
and writes an OpenSCAD file using rotate_extrude().
"""

import argparse
import math
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

# ─── Constants ───────────────────────────────────────────────────────────────

SHAPES = {
    "circle": {"coeffs": ["r"]},
    "ellipse": {"coeffs": ["A", "B", "r"]},
    "parabola": {"coeffs": ["A"]},
    "hyperbola": {"coeffs": ["A", "B"]},
    "line": {"coeffs": []},
}

DEFAULTS = {
    "name": "vase",
    "fill_bottom": False,
    "resolution": 64,
    "curve_points": 50,
}


# ─── Config loading and validation ──────────────────────────────────────────


def load_config(path):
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


def _validate_curve(curve, idx):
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


def _validate_print_volume(pv):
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


# ─── Raw curve functions ────────────────────────────────────────────────────
# Each computes the unsigned radius offset at parameter t (distance from apex).


def _raw_circle(t, coeffs):
    r = coeffs["r"]
    ratio = min(t / r, 1.0)
    return r * (1.0 - math.sqrt(max(0.0, 1.0 - ratio * ratio)))


def _raw_ellipse(t, coeffs):
    r = coeffs["r"]
    a = r / math.sqrt(coeffs["A"])
    b = r / math.sqrt(coeffs["B"])
    ratio = min(t / a, 1.0)
    return b * (1.0 - math.sqrt(max(0.0, 1.0 - ratio * ratio)))


def _raw_parabola(t, coeffs):
    A = coeffs["A"]
    return math.sqrt(max(0.0, t / A))


def _raw_parabola_rotated(t, coeffs):
    A = coeffs["A"]
    return A * t * t


def _raw_hyperbola(t, coeffs):
    A, B = coeffs["A"], coeffs["B"]
    return A * (math.sqrt(1.0 + (t / B) ** 2) - 1.0)


def _raw_hyperbola_rotated(t, coeffs):
    A, B = coeffs["A"], coeffs["B"]
    return (B / A) * math.sqrt(max(0.0, t * t + 2.0 * A * t))


def _get_raw_func(shape, rotated, coeffs):
    funcs = {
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


# ─── Curve computation ──────────────────────────────────────────────────────


def compute_curve(r_start, z_start, curve, num_points):
    """Compute profile points for one curve segment.

    Returns (points, axis_crossed) where points is [(r, z), ...].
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

    decelerating = (shape == "parabola" and not rotated) or (shape == "hyperbola" and rotated)
    if decelerating != apex_at_end:
        sign = -sign

    raw = _get_raw_func(shape, rotated, coeffs)

    if apex_at_end:
        dr_base = raw(H + cutoff)

    points = []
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


def _resolve_end_radius(raw, r_start):
    if raw is None:
        return r_start
    if isinstance(raw, str) and raw[:1] in ("+", "-"):
        return r_start + float(raw)
    return float(raw)


def _compute_line(r_start, z_start, end_radius, H, num_points):
    points = []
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


# ─── Profile assembly ───────────────────────────────────────────────────────


def build_profile(config):
    """Chain all curve segments into the outer profile.

    Returns (outer_points, segment_info).
    """
    r = config["initial_diameter"] / 2.0
    z = 0.0
    num_pts = config.get("curve_points", 50)

    outer = [(r, z)]
    segments = []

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


def _inward_normal_at(points, i):
    """Unit inward normal (toward r=0) to the profile at point i.

    Uses finite differences; at endpoints uses one-sided difference.
    Returns (nr, nz) or None if tangent is degenerate.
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
    # Inward = toward axis: perpendicular to tangent, pointing toward smaller r.
    # Tangent T = (dr, dz); inward normal N = (-dz, dr) normalized (points left in r-z).
    nr = -dz / length
    nz = dr / length
    return (nr, nz)


def _inner_profile_by_normal_offset(outer, wall_thickness):
    """Inner profile by offsetting each outer point along the inward normal by wall_thickness."""
    inner = []
    for i, (r, z) in enumerate(outer):
        n = _inward_normal_at(outer, i)
        if n is None:
            inner.append((max(0.0, r - wall_thickness), z))
            continue
        nr, nz = n
        # Inner point = outer + thickness * inward_normal (move toward axis).
        # N_in points inward (negative r), so adding moves the point inside.
        r_in = r + wall_thickness * nr
        z_in = z + wall_thickness * nz
        inner.append((max(0.0, r_in), z_in))
    return inner


def build_cross_section(outer, wall_thickness, fill_bottom, initial_diameter, solid=False):
    """Build the closed 2D polygon for rotate_extrude().

    When solid=True, generates a filled solid profile (no inner wall) suitable
    for slicer vase/spiral mode where the slicer controls wall thickness.

    Inner wall is offset along the inward normal to the outer curve so wall
    thickness is uniform perpendicular to the surface (avoids thin shells at
    steep/curved regions).

    Returns (polygon_points, inner_profile).
    """
    inner = _inner_profile_by_normal_offset(outer, wall_thickness)

    if solid:
        polygon = _build_solid_polygon(outer, initial_diameter)
        polygon = _deduplicate_points(polygon)
        return polygon, inner

    if fill_bottom and initial_diameter > 0:
        inner_used = _trim_inner_for_fill(inner, wall_thickness)
    else:
        inner_used = list(inner)

    polygon = []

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


def _build_solid_polygon(outer, initial_diameter):
    """Build a solid cross-section polygon (no inner wall).

    Closes the profile through the rotation axis, producing a filled solid
    suitable for slicer vase/spiral mode.
    """
    polygon = [(0.0, 0.0)]
    polygon.extend(outer)
    top_r, top_z = outer[-1]
    if top_r > 0:
        polygon.append((0.0, top_z))
    polygon.append((0.0, 0.0))
    return polygon


def _trim_inner_for_fill(inner, wall_thickness):
    """Trim inner profile to start at z >= wall_thickness (solid bottom)."""
    trimmed = []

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


def _deduplicate_points(pts):
    """Remove consecutive duplicate points."""
    if not pts:
        return pts
    result = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - result[-1][0]) > 1e-6 or abs(p[1] - result[-1][1]) > 1e-6:
            result.append(p)
    return result


# ─── Print-volume constraint checking ────────────────────────────────────────


def check_print_volume(outer, segments, config):
    """Compare the profile against print_volume constraints.

    Returns a list of warning strings (empty if everything fits).
    """
    pv = config.get("print_volume")
    if not pv:
        return []

    outer_r = [p[0] for p in outer]
    max_diameter = max(outer_r) * 2 if outer_r else 0
    total_height = segments[-1]["z_end"] if segments else 0

    warnings = []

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


# ─── Preview rendering ──────────────────────────────────────────────────────


def create_preview_figure(outer, inner, segments, config):
    """Build a matplotlib Figure of the 2D cross-section preview.

    Returns the Figure without saving or closing it, so callers can
    display it inline (notebooks) or save to disk (CLI).
    """
    import matplotlib.pyplot as plt

    outer_r = [p[0] for p in outer]
    outer_z = [p[1] for p in outer]
    inner_r = [p[0] for p in inner]
    inner_z = [p[1] for p in inner]

    z_max = max(outer_z) if outer_z else 1
    r_max = max(outer_r) if outer_r else 1
    fig_w = max(6, r_max * 2 / z_max * 10) if z_max > 0 else 6
    fig_h = 10
    fig, ax = plt.subplots(figsize=(min(fig_w, 14), fig_h))

    # Wall fill (right side and mirrored left)
    ax.fill_betweenx(outer_z, inner_r, outer_r, alpha=0.25, color="steelblue")
    ax.fill_betweenx(
        outer_z,
        [-r for r in outer_r],
        [-r for r in inner_r],
        alpha=0.25,
        color="steelblue",
    )

    # Solid bottom fill
    wt = config["wall_thickness"]
    if config.get("fill_bottom") and config["initial_diameter"] > 0:
        r0 = config["initial_diameter"] / 2.0
        bottom_top = min(wt, z_max)
        ax.fill_between(
            [-r0, r0], 0, bottom_top, alpha=0.25, color="steelblue"
        )

    # Profile lines
    ax.plot(outer_r, outer_z, color="#1f77b4", linewidth=2, label="Outer")
    ax.plot([-r for r in outer_r], outer_z, color="#1f77b4", linewidth=2)
    ax.plot(inner_r, inner_z, color="#1f77b4", linewidth=1, linestyle="--", label="Inner")
    ax.plot([-r for r in inner_r], inner_z, color="#1f77b4", linewidth=1, linestyle="--")

    # Axis of rotation
    ax.axvline(x=0, color="red", linewidth=0.8, alpha=0.4, label="Axis")

    # Segment boundaries and labels
    for seg in segments:
        ax.axhline(y=seg["z_end"], color="gray", linewidth=0.5, linestyle=":")
        mid_z = (seg["z_start"] + seg["z_end"]) / 2
        seg_h = seg["z_end"] - seg["z_start"]
        label = f"{seg['shape']} ({seg_h:.1f}mm)"
        ax.annotate(
            label,
            xy=(r_max * 1.08, mid_z),
            fontsize=8,
            va="center",
            color="#444444",
        )

    if segments:
        ax.axhline(y=0, color="gray", linewidth=0.5, linestyle=":")

    # ── Dimension annotations ────────────────────────────────────────────────
    dim_color = "#444444"
    dim_lw = 0.8
    z_off = z_max * 0.025
    pad = r_max * 0.35

    max_r_idx = max(range(len(outer_r)), key=lambda i: outer_r[i])
    max_r_val = outer_r[max_r_idx]
    z_at_max_r = outer_z[max_r_idx]

    filtered = [
        (r, z) for r, z in zip(outer_r, outer_z) if r > 0.5
    ]
    if filtered:
        min_r_val, z_at_min_r = min(filtered, key=lambda p: p[0])
    else:
        min_r_val = None

    total_height = z_max
    bbox_style = dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8)

    # Max diameter
    y_md = z_at_max_r - z_off
    ax.annotate(
        "",
        xy=(max_r_val, y_md),
        xytext=(-max_r_val, y_md),
        arrowprops=dict(arrowstyle="<->", color=dim_color, lw=dim_lw),
    )
    ax.text(
        0, y_md, f"Max \u2300 {max_r_val * 2:.1f}mm",
        ha="center", va="top", fontsize=7, color=dim_color, bbox=bbox_style,
    )

    # Min diameter (only when meaningfully different from max)
    if min_r_val is not None and abs(min_r_val - max_r_val) > 0.5:
        y_mn = z_at_min_r + z_off
        ax.annotate(
            "",
            xy=(min_r_val, y_mn),
            xytext=(-min_r_val, y_mn),
            arrowprops=dict(arrowstyle="<->", color=dim_color, lw=dim_lw),
        )
        ax.text(
            0, y_mn, f"Min \u2300 {min_r_val * 2:.1f}mm",
            ha="center", va="bottom", fontsize=7, color=dim_color, bbox=bbox_style,
        )

    # Total height
    h_x = -(r_max + pad * 0.7)
    tick_w = z_max * 0.01
    ax.annotate(
        "",
        xy=(h_x, 0),
        xytext=(h_x, total_height),
        arrowprops=dict(arrowstyle="<->", color=dim_color, lw=dim_lw),
    )
    ax.plot([h_x - tick_w, h_x + tick_w], [0, 0], color=dim_color, lw=dim_lw)
    ax.plot(
        [h_x - tick_w, h_x + tick_w],
        [total_height, total_height],
        color=dim_color,
        lw=dim_lw,
    )
    ax.text(
        h_x, total_height / 2, f"{total_height:.1f}mm  ",
        ha="right", va="center", fontsize=7, color=dim_color, rotation=90,
    )

    # ── Print-volume boundaries ─────────────────────────────────────────────
    pv = config.get("print_volume", {})
    pv_diam = pv.get("diameter")
    pv_height = pv.get("height")
    pv_style = dict(color="red", linewidth=1, linestyle="--", alpha=0.5)
    warnings = check_print_volume(outer, segments, config)

    if pv_diam is not None:
        half = pv_diam / 2
        if pv_height is not None:
            diam_label = f"Print volume ({pv_diam:.0f}\u00d7{pv_height:.0f}mm)"
        else:
            diam_label = f"Print volume \u2300{pv_diam:.0f}mm"
        ax.axvline(x=half, **pv_style, label=diam_label)
        ax.axvline(x=-half, **pv_style)
    if pv_height is not None:
        height_label = None if pv_diam is not None else f"Print volume h={pv_height:.0f}mm"
        ax.axhline(y=pv_height, **pv_style, label=height_label)

    if warnings:
        warning_text = "\n".join(f"\u26a0 {w}" for w in warnings)
        ax.text(
            0.02, 0.98, warning_text,
            transform=ax.transAxes, fontsize=8, color="red",
            va="top", ha="left", fontstyle="italic",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="red", alpha=0.85),
        )

    # ── Axes ───────────────────────────────────────────────────────────────────
    ax.set_aspect("equal")
    ax.set_xlabel("Radius (mm)")
    ax.set_ylabel("Height (mm)")
    ax.set_title(f"{config.get('name', 'Vase')} \u2014 Profile Cross-Section")
    ax.grid(True, alpha=0.2)
    ax.legend(loc="upper left", fontsize=8)

    x_extent = r_max
    if pv_diam is not None:
        x_extent = max(x_extent, pv_diam / 2)
    x_pad = x_extent * 0.35
    ax.set_xlim(-(x_extent + x_pad * 1.15), x_extent + x_pad)

    y_top = z_max
    if pv_height is not None:
        y_top = max(y_top, pv_height)
    ax.set_ylim(-y_top * 0.05, y_top * 1.05)

    fig.tight_layout()
    return fig


def render_preview(outer, inner, segments, config, output_path):
    """Generate a 2D cross-section preview image (PNG)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = create_preview_figure(outer, inner, segments, config)
    fig.savefig(str(output_path), dpi=150)
    plt.close(fig)
    print(f"Preview: {output_path}")


# ─── SCAD output ────────────────────────────────────────────────────────────


def write_scad(polygon, resolution, name, source_name, output_path):
    """Write an OpenSCAD file with rotate_extrude + polygon."""
    lines = [
        f"// {name} — generated by generate_vase.py from {source_name}",
        "",
        f"rotate_extrude($fn={resolution})",
        "  polygon(points=[",
    ]

    for i, (r, z) in enumerate(polygon):
        comma = "," if i < len(polygon) - 1 else ""
        lines.append(f"    [{r:.4f}, {z:.4f}]{comma}")

    lines.append("  ]);")
    lines.append("")

    output_path.write_text("\n".join(lines))
    print(f"SCAD:    {output_path}")


# ─── STL rendering ──────────────────────────────────────────────────────────


def _render_stl(scad_path):
    """Call OpenSCAD to render a .scad file to binary .stl."""
    stl_path = scad_path.with_suffix(".stl")
    openscad = shutil.which("openscad")
    if not openscad:
        print(
            "Error: openscad not found on PATH. Install OpenSCAD or use "
            "the Docker image to render STL files.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Rendering STL (this may take a moment)...")
    try:
        subprocess.run(
            [
                openscad,
                "-o", str(stl_path),
                "--export-format", "binstl",
                str(scad_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        print(f"OpenSCAD error:\n{e.stderr}", file=sys.stderr)
        sys.exit(1)

    print(f"STL:     {stl_path}")


# ─── CLI ────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Generate OpenSCAD vase files from YAML definitions."
    )
    parser.add_argument("input", type=Path, help="YAML vase definition file")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output .scad file (default: <input>.scad)",
    )
    parser.add_argument(
        "--no-preview",
        action="store_true",
        help="Skip generating the profile preview image",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Only generate the profile preview image, skip .scad and .stl output",
    )
    parser.add_argument(
        "--render",
        action="store_true",
        help="Render STL via OpenSCAD after generating .scad",
    )
    parser.add_argument(
        "--solid",
        action="store_true",
        help="Generate a solid model (no inner wall) for slicer vase/spiral mode",
    )
    args = parser.parse_args()

    if args.preview and args.no_preview:
        parser.error("--preview and --no-preview are mutually exclusive")
    if args.preview and args.render:
        parser.error("--preview and --render are mutually exclusive")

    if not args.input.exists():
        print(f"Error: {args.input} not found", file=sys.stderr)
        sys.exit(1)

    output = args.output or args.input.with_suffix(".scad")
    preview_path = output.with_suffix(".png")

    try:
        config = load_config(args.input)
    except (ValueError, yaml.YAMLError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Building profile for '{config.get('name', 'vase')}'...")
    outer, segments = build_profile(config)

    total_h = segments[-1]["z_end"] if segments else 0
    final_r = outer[-1][0] if outer else 0
    print(f"  {len(segments)} segment(s), height={total_h:.1f}mm, top radius={final_r:.1f}mm")

    pv_warnings = check_print_volume(outer, segments, config)
    for w in pv_warnings:
        print(f"\033[1;33mWARNING: {w}\033[0m", file=sys.stderr)

    polygon, inner = build_cross_section(
        outer,
        config["wall_thickness"],
        config.get("fill_bottom", False),
        config["initial_diameter"],
        solid=args.solid,
    )

    if not args.no_preview:
        try:
            render_preview(outer, inner, segments, config, preview_path)
        except ImportError:
            print("Warning: matplotlib not installed, skipping preview", file=sys.stderr)

    if not args.preview:
        write_scad(
            polygon,
            config.get("resolution", 64),
            config.get("name", "vase"),
            args.input.name,
            output,
        )

        if args.render:
            _render_stl(output)


if __name__ == "__main__":
    main()
