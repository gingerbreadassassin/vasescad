"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from vasescad.config import load_config
from vasescad.output import render_stl, write_scad
from vasescad.preview import render_preview
from vasescad.profile import build_cross_section, build_profile, check_print_volume


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Generate OpenSCAD vase files from YAML definitions.",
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
    args = parser.parse_args(argv)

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
    print(
        f"  {len(segments)} segment(s), "
        f"height={total_h:.1f}mm, top radius={final_r:.1f}mm"
    )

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
            print(
                "Warning: matplotlib not installed, skipping preview",
                file=sys.stderr,
            )

    if not args.preview:
        write_scad(
            polygon,
            config.get("resolution", 64),
            config.get("name", "vase"),
            args.input.name,
            output,
        )

        if args.render:
            render_stl(output)
