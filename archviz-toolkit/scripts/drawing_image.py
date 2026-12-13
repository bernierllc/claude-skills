"""Shared by prep_drawing.py and overlay_check.py: open a drawing and flatten its transparency."""
import os
import unicodedata
from pathlib import Path

from PIL import Image, ImageOps

HIGH_BIT = "16-bit and float images are not supported; export the drawing as an 8-bit PNG or JPEG"
# Formats whose bit depth the checks below can see; others (JPEG 2000, for one) may hide 16-bit samples.
FORMATS = {"PNG", "JPEG", "MPO", "TIFF", "BMP", "GIF", "WEBP", "PPM"}


def is_high_bit(img):
    # Pillow reads 16-bit colour (PNG, TIFF, PPM) as 8-bit RGB; only the not-yet-loaded tile still says so,
    # as a ";16" raw mode or, for PPM, a maximum sample value above 255.
    tiles = getattr(img, "tile", ())
    if img.format == "TIFF":  # a planar (one plane per channel) 16-bit TIFF loads as plain RGB tiles
        bits = img.tag_v2.get(258, 8)  # BitsPerSample
        if max(bits if isinstance(bits, tuple) else (bits,)) > 8:
            return True
    return (img.mode.startswith("I") or img.mode == "F" or any(";16" in str(t.args) for t in tiles)
            or (img.format == "PPM" and any(isinstance(v, int) and v > 255 for t in tiles for v in t.args[1:])))


def same_file(a, b):
    """True when two paths would name one file: through symlinks, hard links and a case-insensitive disk."""
    a, b = Path(a).resolve(), Path(b).resolve()  # "new-dir/../x" aliases x once new-dir is created
    if os.path.exists(a) and os.path.exists(b):
        return os.path.samefile(a, b)
    if os.path.exists(a) or os.path.exists(b):
        return False  # the disk already said: an alias of an existing file exists too
    # shortcut: two new names that differ only in case or Unicode form count as one, which refuses a rare valid pair on a case-sensitive disk.
    nfd = lambda s: unicodedata.normalize("NFD", s)  # noqa: E731
    key = lambda p: nfd(nfd(str(p)).casefold())  # noqa: E731  Unicode canonical caseless match
    return key(a) == key(b)


def open_drawing(path):
    """Open an 8-bit drawing upright, as image viewers show it; ValueError for 16-bit, float or other formats."""
    try:
        img = Image.open(path)
    except Image.DecompressionBombError:
        raise ValueError(f"{path}: over {2 * Image.MAX_IMAGE_PIXELS // 1_000_000} megapixels; downscale the scan (300 dpi is plenty) and try again") from None
    if img.format not in FORMATS:
        img.close()
        raise ValueError(f"{path}: {img.format} is not supported; export the drawing as an 8-bit PNG or JPEG")
    if is_high_bit(img):
        img.close()
        raise ValueError(f"{path}: {HIGH_BIT}")
    return ImageOps.exif_transpose(img)  # a phone or scanner JPEG stores its rotation in EXIF


def flatten(img, background="white"):
    """Composite transparency onto the drawing's background colour; a CAD export's transparent margin would otherwise read as black."""
    if is_high_bit(img):
        raise ValueError(HIGH_BIT)
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:  # alpha, palette or PNG colour-key transparency
        img = img.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", img.size, background), img).convert("RGB")
    return img
