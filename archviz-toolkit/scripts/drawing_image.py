"""Shared by prep_drawing.py and overlay_check.py: open a drawing and flatten its transparency."""
from PIL import Image

HIGH_BIT = "16-bit and float images are not supported; export the drawing as an 8-bit PNG or JPEG"


def is_high_bit(img):
    # Pillow reads 16-bit colour (PNG, TIFF, PPM) as 8-bit RGB; only the not-yet-loaded tile still says so,
    # as a ";16" raw mode or, for PPM, a maximum sample value above 255.
    tiles = getattr(img, "tile", ())
    return (img.mode.startswith("I") or img.mode == "F" or any(";16" in str(t.args) for t in tiles)
            or (img.format == "PPM" and any(isinstance(v, int) and v > 255 for t in tiles for v in t.args[1:])))


def open_drawing(path):
    """Open and load an 8-bit drawing; ValueError for 16-bit or float input."""
    img = Image.open(path)
    if is_high_bit(img):
        img.close()
        raise ValueError(f"{path}: {HIGH_BIT}")
    img.load()
    return img


def flatten(img):
    """Composite transparency onto white; a CAD export's transparent background would otherwise read as black."""
    if is_high_bit(img):
        raise ValueError(HIGH_BIT)
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:  # alpha, palette or PNG colour-key transparency
        img = img.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
    return img
