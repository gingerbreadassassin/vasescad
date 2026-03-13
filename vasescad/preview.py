"""Matplotlib cross-section preview rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vasescad.config import Profile
from vasescad.profile import check_print_volume


def create_preview_figure(
    outer: Profile,
    inner: Profile,
    segments: list[dict[str, Any]],
    config: dict[str, Any],
) -> Any:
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

    _draw_wall_fill(ax, outer_r, outer_z, inner_r, inner_z, config, z_max)
    _draw_profile_lines(ax, outer_r, outer_z, inner_r, inner_z)
    _draw_segment_labels(ax, segments, r_max)
    _draw_dimensions(ax, outer_r, outer_z, z_max, r_max)
    _draw_print_volume(ax, outer, segments, config, r_max)

    ax.set_aspect("equal")
    ax.set_xlabel("Radius (mm)")
    ax.set_ylabel("Height (mm)")
    ax.set_title(f"{config.get('name', 'Vase')} \u2014 Profile Cross-Section")
    ax.grid(True, alpha=0.2)
    ax.legend(loc="upper left", fontsize=8)

    pv = config.get("print_volume", {})
    x_extent = r_max
    if pv.get("diameter") is not None:
        x_extent = max(x_extent, pv["diameter"] / 2)
    x_pad = x_extent * 0.35
    ax.set_xlim(-(x_extent + x_pad * 1.15), x_extent + x_pad)

    y_top = z_max
    if pv.get("height") is not None:
        y_top = max(y_top, pv["height"])
    ax.set_ylim(-y_top * 0.05, y_top * 1.05)

    fig.tight_layout()
    return fig


def render_preview(
    outer: Profile,
    inner: Profile,
    segments: list[dict[str, Any]],
    config: dict[str, Any],
    output_path: Path,
) -> None:
    """Generate a 2D cross-section preview image (PNG)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = create_preview_figure(outer, inner, segments, config)
    fig.savefig(str(output_path), dpi=150)
    plt.close(fig)
    print(f"Preview: {output_path}")


# ---------------------------------------------------------------------------
# Drawing helpers — each renders one logical layer of the preview
# ---------------------------------------------------------------------------

_DIM_COLOR = "#444444"
_DIM_LW = 0.8
_BBOX = dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8)


def _draw_wall_fill(
    ax: Any,
    outer_r: list[float],
    outer_z: list[float],
    inner_r: list[float],
    inner_z: list[float],
    config: dict[str, Any],
    z_max: float,
) -> None:
    ax.fill_betweenx(outer_z, inner_r, outer_r, alpha=0.25, color="steelblue")
    ax.fill_betweenx(
        outer_z,
        [-r for r in outer_r],
        [-r for r in inner_r],
        alpha=0.25,
        color="steelblue",
    )

    wt = config["wall_thickness"]
    if config.get("fill_bottom") and config["initial_diameter"] > 0:
        r0 = config["initial_diameter"] / 2.0
        bottom_top = min(wt, z_max)
        ax.fill_between([-r0, r0], 0, bottom_top, alpha=0.25, color="steelblue")


def _draw_profile_lines(
    ax: Any,
    outer_r: list[float],
    outer_z: list[float],
    inner_r: list[float],
    inner_z: list[float],
) -> None:
    ax.plot(outer_r, outer_z, color="#1f77b4", linewidth=2, label="Outer")
    ax.plot([-r for r in outer_r], outer_z, color="#1f77b4", linewidth=2)
    ax.plot(
        inner_r, inner_z, color="#1f77b4", linewidth=1, linestyle="--", label="Inner"
    )
    ax.plot([-r for r in inner_r], inner_z, color="#1f77b4", linewidth=1, linestyle="--")
    ax.axvline(x=0, color="red", linewidth=0.8, alpha=0.4, label="Axis")


def _draw_segment_labels(
    ax: Any, segments: list[dict[str, Any]], r_max: float
) -> None:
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


def _draw_dimensions(
    ax: Any,
    outer_r: list[float],
    outer_z: list[float],
    z_max: float,
    r_max: float,
) -> None:
    z_off = z_max * 0.025
    pad = r_max * 0.35

    max_r_idx = max(range(len(outer_r)), key=lambda i: outer_r[i])
    max_r_val = outer_r[max_r_idx]
    z_at_max_r = outer_z[max_r_idx]

    filtered = [(r, z) for r, z in zip(outer_r, outer_z) if r > 0.5]
    if filtered:
        min_r_val, z_at_min_r = min(filtered, key=lambda p: p[0])
    else:
        min_r_val = None

    total_height = z_max

    # Max diameter
    y_md = z_at_max_r - z_off
    ax.annotate(
        "",
        xy=(max_r_val, y_md),
        xytext=(-max_r_val, y_md),
        arrowprops=dict(arrowstyle="<->", color=_DIM_COLOR, lw=_DIM_LW),
    )
    ax.text(
        0, y_md, f"Max \u2300 {max_r_val * 2:.1f}mm",
        ha="center", va="top", fontsize=7, color=_DIM_COLOR, bbox=_BBOX,
    )

    # Min diameter (only when meaningfully different from max)
    if min_r_val is not None and abs(min_r_val - max_r_val) > 0.5:
        y_mn = z_at_min_r + z_off
        ax.annotate(
            "",
            xy=(min_r_val, y_mn),
            xytext=(-min_r_val, y_mn),
            arrowprops=dict(arrowstyle="<->", color=_DIM_COLOR, lw=_DIM_LW),
        )
        ax.text(
            0, y_mn, f"Min \u2300 {min_r_val * 2:.1f}mm",
            ha="center", va="bottom", fontsize=7, color=_DIM_COLOR, bbox=_BBOX,
        )

    # Total height
    h_x = -(r_max + pad * 0.7)
    tick_w = z_max * 0.01
    ax.annotate(
        "",
        xy=(h_x, 0),
        xytext=(h_x, total_height),
        arrowprops=dict(arrowstyle="<->", color=_DIM_COLOR, lw=_DIM_LW),
    )
    ax.plot([h_x - tick_w, h_x + tick_w], [0, 0], color=_DIM_COLOR, lw=_DIM_LW)
    ax.plot(
        [h_x - tick_w, h_x + tick_w],
        [total_height, total_height],
        color=_DIM_COLOR,
        lw=_DIM_LW,
    )
    ax.text(
        h_x, total_height / 2, f"{total_height:.1f}mm  ",
        ha="right", va="center", fontsize=7, color=_DIM_COLOR, rotation=90,
    )


def _draw_print_volume(
    ax: Any,
    outer: Profile,
    segments: list[dict[str, Any]],
    config: dict[str, Any],
    r_max: float,
) -> None:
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
        height_label = (
            None if pv_diam is not None else f"Print volume h={pv_height:.0f}mm"
        )
        ax.axhline(y=pv_height, **pv_style, label=height_label)

    if warnings:
        warning_text = "\n".join(f"\u26a0 {w}" for w in warnings)
        ax.text(
            0.02, 0.98, warning_text,
            transform=ax.transAxes, fontsize=8, color="red",
            va="top", ha="left", fontstyle="italic",
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="red", alpha=0.85),
        )
