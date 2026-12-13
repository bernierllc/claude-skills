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


def box(text):
    vals = [int(v) for v in text.split(",")]
    if len(vals) != 4:
        raise argparse.ArgumentTypeError("expected x0,y0,x1,y1")
    return tuple(vals)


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


def prep(img, crop=None, masks=(), threshold=200, min_size=0):
    """Return (linework, edges): linework is black lines on white, edges white on black."""
    g = ImageOps.grayscale(flatten(img))
    # Masks are in source coordinates, so blank them before cropping.
    if masks:
        d = ImageDraw.Draw(g)
        for m in masks:
            d.rectangle(m, fill=255)
    if crop:
        g = g.crop(crop)
    g = ImageOps.autocontrast(g)
    line = g.point(lambda p: 0 if p < threshold else 255, mode="L")
    if min_size:
        # Morphological opening: removes every dark mark thinner than k px, thin lines included.
        k = min_size | 1
        line = line.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k))
    edges = ImageOps.invert(line).filter(ImageFilter.FIND_EDGES).point(lambda p: 255 if p > 0 else 0)
    return line, edges


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path, help="linework PNG")
    ap.add_argument("--crop", type=box, help="x0,y0,x1,y1 in source pixels: keep one view only")
    ap.add_argument("--mask", type=box, action="append", default=[],
                    help="x0,y0,x1,y1 to blank (title block, dimensions, legend); repeatable")
    ap.add_argument("--threshold", type=int, default=200, help="0-255; pixels darker become lines (default 200)")
    ap.add_argument("--despeckle", type=int, default=0, help="remove dark marks thinner than N px, rounded up to odd (hatching, scan noise); "
                         "lines that thin go too, so keep N below the line width")
    ap.add_argument("--edges", type=Path, help="also write a thresholded edge map for a quick look; for a control pipeline run the "
                         "control model's own Canny/lineart preprocessor on the linework instead")
    a = ap.parse_args(argv)
    if not a.src.is_file():
        print(f"prep_drawing: no such file: {a.src}", file=sys.stderr)
        return 1
    try:
        line, edges = prep(Image.open(a.src), a.crop, a.mask, a.threshold, a.despeckle)
    except ValueError as e:
        print(f"prep_drawing: {a.src}: {e}", file=sys.stderr)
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
