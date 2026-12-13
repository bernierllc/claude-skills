# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10"]
# ///
"""Clean an architectural drawing for image generation.

Writes clean black linework on white (for reference-image models and lineart control) and,
with --edges, an edge map (white lines on black, the Canny/lineart control convention).

  uv run prep_drawing.py elevation.png out/linework.png --crop 120,80,2400,1500 \
      --mask 1900,1300,2400,1500 --edges out/edges.png
"""
import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from drawing_image import flatten, open_drawing, same_file  # noqa: E402  (sibling script)


def box(text):
    try:
        vals = [int(v) for v in text.split(",")]
    except ValueError:
        vals = []
    if len(vals) != 4 or vals[0] >= vals[2] or vals[1] >= vals[3]:
        raise argparse.ArgumentTypeError("expected x0,y0,x1,y1 with x0 < x1 and y0 < y1")
    return tuple(vals)


def int_range(lo, hi):
    def parse(text):
        v = int(text)
        if v < lo or (hi is not None and v > hi):
            raise argparse.ArgumentTypeError(f"must be {lo}-{hi}" if hi is not None else f"must be {lo} or more")
        return v
    return parse


def prep(img, crop=None, masks=(), threshold=200, min_size=0, invert=False):
    """Return (linework, edges): linework is black lines on white, edges white on black."""
    g = ImageOps.grayscale(flatten(img, "black" if invert else "white"))  # transparency takes the background's colour
    if invert:  # light lines on a dark background (a CAD model-space export)
        g = ImageOps.invert(g)
    # Masks are in source coordinates, so blank them before cropping.
    if masks:
        d = ImageDraw.Draw(g)
        for m in masks:
            d.rectangle(m, fill=255)
    if crop:
        if crop[0] < 0 or crop[1] < 0 or crop[2] > g.width or crop[3] > g.height:
            raise ValueError(f"--crop {','.join(map(str, crop))} runs outside the {g.width}x{g.height} image (coordinates are as a viewer shows it upright)")
        g = g.crop(crop)
    g = ImageOps.autocontrast(g)
    line = g.point(lambda p: 0 if p < threshold else 255, mode="L")
    if min_size:
        # Morphological opening: removes every dark mark thinner than k px, thin lines included.
        k = min_size | 1
        if k > min(line.size):  # no k x k square fits, so every mark goes; the filters would take minutes
            line = Image.new("L", line.size, 255)
        else:
            # Pad with white so marks at the border are judged against paper, not against the edge pixels.
            pad = ImageOps.expand(line, k, fill=255).filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k))
            line = pad.crop((k, k, k + line.width, k + line.height))
    edges = ImageOps.invert(line).filter(ImageFilter.FIND_EDGES).point(lambda p: 255 if p > 0 else 0)
    return line, edges


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path, help="linework PNG")
    ap.add_argument("--crop", type=box, help="x0,y0,x1,y1 in source pixels: keep one view only")
    ap.add_argument("--mask", type=box, action="append", default=[],
                    help="x0,y0,x1,y1 to blank (title block, dimensions, legend); repeatable")
    ap.add_argument("--invert", action="store_true", help="the drawing has light lines on a dark background")
    ap.add_argument("--threshold", type=int_range(0, 255), default=200, help="0-255; pixels darker become lines (default 200)")
    ap.add_argument("--despeckle", type=int_range(0, None), default=0, help="remove dark marks thinner than N px, rounded up to odd (hatching, scan noise); "
                         "lines that thin go too, and the window is square, so a sloped line goes when its width is "
                         "under about 1.4 x N: keep N below the thinnest line width divided by 1.5")
    ap.add_argument("--edges", type=Path, help="also write a thresholded edge map for a quick look; for a control pipeline run the "
                         "control model's own Canny/lineart preprocessor on the linework instead")
    a = ap.parse_args(argv)
    if not a.src.is_file():
        print(f"prep_drawing: no such file: {a.src}", file=sys.stderr)
        return 1
    paths = [p for p in (a.src, a.out, a.edges) if p]
    if any(same_file(x, y) for i, x in enumerate(paths) for y in paths[i + 1:]):
        print("prep_drawing: the source, the linework and --edges must be three different files", file=sys.stderr)
        return 1
    try:
        line, edges = prep(open_drawing(a.src), a.crop, a.mask, a.threshold, a.despeckle, a.invert)
    except ValueError as e:
        print(f"prep_drawing: {e}", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    line.save(a.out)
    print(f"wrote {a.out} ({line.width}x{line.height})")
    if a.edges:
        a.edges.parent.mkdir(parents=True, exist_ok=True)
        edges.save(a.edges)
        print(f"wrote {a.edges}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
