# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10"]
# ///
"""Overlay a render on its reference (drawing linework or clay render from the same camera).

Writes overlay.png (render at reduced opacity over the reference) and diff.png (reference-only
edges red, render-only edges cyan, matching edges black on white), and prints two numbers:

  reference coverage  share of reference edges the render also has (low = missing or moved openings)
  render precision    share of render edges the reference has (low = invented elements, or texture)

The numbers are a triage aid; the diff image is the evidence. Look at it.

  uv run overlay_check.py out/clay.png renders/pass3.png out/check --tolerance 4 --min-coverage 0.85
"""
import argparse
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps


def flatten(img):
    """Composite transparency onto white; a CAD export's transparent background would otherwise read as black."""
    if img.mode.startswith("I") or img.mode == "F":  # high-bit greyscale: Pillow's own 8-bit conversion clips above 255
        if "transparency" in img.info:  # the key is a high-bit value, so it cannot survive the rescale
            raise ValueError("a 16-bit image with a transparent colour key; export it with an alpha channel or at 8 bits")
        img = img.convert("F")
        lo, hi = img.getextrema()  # stretch the image's own range: a faint scan may use a sliver of 0-65535
        if hi <= lo:
            return Image.new("L", img.size, 255)
        s = 255 / (hi - lo)
        img = img.point(lambda v: v * s - lo * s).convert("L")
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:  # alpha, palette or PNG colour-key transparency
        img = img.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
    return img


def edges(img, blur=1.0, level=40):
    g = ImageOps.autocontrast(ImageOps.grayscale(img))
    if blur:
        g = g.filter(ImageFilter.GaussianBlur(blur))
    e = g.filter(ImageFilter.FIND_EDGES).point(lambda p: 255 if p > level else 0)
    # FIND_EDGES marks the image border; blank it so the frame never counts as structure.
    if e.width < 3 or e.height < 3:
        return Image.new("L", e.size, 0)  # all border, no interior to score
    return ImageOps.expand(e.crop((1, 1, e.width - 1, e.height - 1)), 1, 0)


def grow(mask, px):
    return mask.filter(ImageFilter.MaxFilter(2 * px + 1)) if px else mask


def share(a, b):
    """Share of white pixels in a that are also white in b."""
    total = a.histogram()[255]
    if not total:
        return 1.0
    return ImageChops.multiply(a, b).histogram()[255] / total


def check(ref, render, tolerance=3, opacity=0.5):
    if abs(render.width / render.height - ref.width / ref.height) > 0.01 * ref.width / ref.height:
        print(f"overlay_check: warning: aspect ratios differ ({render.size} vs {ref.size}); "
              "stretching makes false red/cyan. Render from the same camera at the reference's aspect.", file=sys.stderr)
    render = flatten(render).convert("RGB").resize(ref.size, Image.LANCZOS)
    ref = flatten(ref).convert("RGB")
    er, eo = edges(ref), edges(render)
    coverage = share(er, grow(eo, tolerance))
    precision = share(eo, grow(er, tolerance))
    overlay = Image.blend(ref, render, opacity)
    both = ImageChops.multiply(er, grow(eo, tolerance))
    ref_only = ImageChops.subtract(er, both)
    ren_only = ImageChops.subtract(eo, grow(er, tolerance))
    diff = Image.new("RGB", ref.size, "white")
    diff.paste((230, 30, 30), mask=ref_only)
    diff.paste((0, 170, 220), mask=ren_only)
    diff.paste((0, 0, 0), mask=both)
    return overlay, diff, coverage, precision


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reference", type=Path, help="drawing linework or clay render, same camera as the render")
    ap.add_argument("render", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--tolerance", type=int, default=3, help="pixels an edge may move and still match (default 3)")
    ap.add_argument("--opacity", type=float, default=0.5, help="render opacity in overlay.png (default 0.5)")
    ap.add_argument("--min-coverage", type=float, help="exit 1 when reference coverage is below this (0-1)")
    a = ap.parse_args(argv)
    for p in (a.reference, a.render):
        if not p.is_file():
            print(f"overlay_check: no such file: {p}", file=sys.stderr)
            return 1
    try:
        with Image.open(a.reference) as ref:
            ref.load()
        if not edges(flatten(ref).convert("RGB")).histogram()[255]:
            print("overlay_check: the reference has no edges, so there is nothing to score; check the file and crop", file=sys.stderr)
            return 1
        with Image.open(a.render) as render:
            overlay, diff, coverage, precision = check(ref, render, a.tolerance, a.opacity)
    except ValueError as e:
        print(f"overlay_check: {e}", file=sys.stderr)
        return 1
    a.out_dir.mkdir(parents=True, exist_ok=True)
    overlay.save(a.out_dir / "overlay.png")
    diff.save(a.out_dir / "diff.png")
    print(f"reference coverage {coverage:.3f}  render precision {precision:.3f}")
    print(f"wrote {a.out_dir / 'overlay.png'} and {a.out_dir / 'diff.png'} (red: missing from render, cyan: only in render)")
    if a.min_coverage is not None and coverage < a.min_coverage:
        print(f"FAIL reference coverage {coverage:.3f} < {a.min_coverage}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
