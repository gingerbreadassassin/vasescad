# vasescad

Generate 3D-printable vases in OpenSCAD from YAML curve definitions.

Define a vase as a sequence of mathematical curve segments (circle, ellipse,
parabola, hyperbola, line). vasescad computes the 2D profile, generates a
cross-section preview image, and writes an OpenSCAD `.scad` file.

## Installation

```bash
pip install .
# or, with uv:
uv pip install .
```

Requires Python 3.12+.

## Quick Start

```bash
vasescad examples/vase.yaml
```

This produces:
- `examples/vase.png` — 2D cross-section preview
- `examples/vase.scad` — OpenSCAD file (open in OpenSCAD to render/export STL)

Options:
```bash
vasescad input.yaml -o output.scad   # custom output path
vasescad input.yaml --no-preview     # skip PNG generation
vasescad input.yaml --preview        # only generate preview, skip .scad
vasescad input.yaml --render         # also render STL via OpenSCAD
vasescad input.yaml --solid          # solid model for slicer vase/spiral mode
```

You can also run via `python -m vasescad`.

## Docker / Podman

Build the image (includes OpenSCAD + Python + all dependencies):

```bash
docker build -t vasescad .
```

Generate `.scad` + preview PNG:

```bash
docker run --rm -v $(pwd):/work vasescad my_vase.yaml
```

Full pipeline (YAML to SCAD + PNG + STL):

```bash
docker run --rm -v $(pwd):/work vasescad my_vase.yaml --render
```

On SELinux systems (Fedora, RHEL) add `:Z` to the volume mount:

```bash
podman run --rm -v $(pwd):/work:Z vasescad examples/vase.yaml --render
```

## YAML Schema

```yaml
name: My Vase               # display name
initial_diameter: 50         # mm (0 = closed-bottom point)
fill_bottom: true            # solid flat disc at bottom (if diameter > 0)
wall_thickness: 2            # mm
resolution: 64               # $fn for rotate_extrude (circumferential segments)
curve_points: 50             # sample points per curve segment

print_volume:                # optional — warn if model exceeds printer limits
  diameter: 210              # mm
  height: 220                # mm

curves:
  - profile: concave         # concave | convex
    shape: circle            # circle | ellipse | parabola | hyperbola | line
    coefficients:
      r: 30                  # shape-specific (see below)
    height: 40               # mm; sign controls curve orientation (see below)
    cutoff: 0                # optional; shift start past apex/vertex (mm)
    rotated: false           # optional; parabola/hyperbola only
```

## Concavity (from the axis of rotation)

- **Concave**: curve opening faces outward — radius increases from the
  starting point.
- **Convex**: curve opening faces inward — radius decreases from the
  starting point.

```
Axis  Profile                Axis  Profile
|                            |
|       /                    |\
|      /   concave           | \   convex
|     /    (opening →)       |  \  (← opening)
|    /                       |   \
|   * start                  |    * start
```

## Height Sign

All segments go **upward** by `|height|` mm. The sign controls which end
has the apex/zero-slope point:

- **Positive**: apex at start (bottom). Gentle entry, accelerating curve.
- **Negative**: apex at end (top). Steep entry, decelerating to smooth exit.

Applies to circle, ellipse, parabola, hyperbola. Ignored for line.

## Rotated (parabola/hyperbola only)

- `rotated: false` (default): curve opens toward the height axis.
  Horizontal tangent at apex.
- `rotated: true`: curve opens toward the radius axis.
  Vertical tangent at apex.

## Cutoff

Shifts the start point along the curve past the apex. With `cutoff: 10`,
the segment begins 10mm along the curve from the apex, giving a non-zero
slope at entry. Useful for smooth joins between segments.

## Shapes and Coefficients

### circle
Coefficient: `r` (arc radius in mm).
Constraint: `|height| + cutoff ≤ r`.

### ellipse
Coefficients: `A`, `B`, `r`.
Semi-axes: `a = r/√A` (height), `b = r/√B` (radius).
Constraint: `|height| + cutoff ≤ a`.

### parabola
Coefficient: `A` (curvature, always positive).
Direction from `profile`. Height sign places apex at start or end.

### hyperbola
Coefficients: `A`, `B` (both positive).
The curve is shifted to pass through the segment start point.

### line
Coefficient: `end_radius` (target radius in mm, or `"+2"` / `"-3"` for
relative offset). `profile` and height sign are ignored.

## Axis Crossing

If any curve's radius reaches zero, the profile is truncated there and
treated as the top of the vase.

## License

MIT
