"""archviz-toolkit tests. Needs Pillow; Blender, Bonsai and FreeCAD tests skip when those are absent.

  uv run --with pillow python -B -m unittest discover -s archviz-toolkit/tests -v
"""
import base64
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from PIL import Image, ImageChops, ImageDraw

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
FIXTURES = SCRIPTS / "fixtures"
sys.path.insert(0, str(SCRIPTS))

import gemini_render  # noqa: E402
import overlay_check  # noqa: E402
import prep_drawing  # noqa: E402
import drawing_image  # noqa: E402


def find_app(names, mac_paths):
    for n in names:
        if shutil.which(n):
            return shutil.which(n)
    return next((p for p in mac_paths if os.path.exists(p)), None)


BLENDER = find_app(["blender"], ["/Applications/Blender.app/Contents/MacOS/Blender"])
FREECAD = find_app(["freecadcmd", "FreeCADCmd"], ["/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd"])


def facade(windows):
    """A simple elevation: outline, a door and the given window boxes, plus a grey title block."""
    img = Image.new("RGB", (400, 300), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((40, 40, 360, 260), outline="black", width=3)
    d.rectangle((180, 180, 220, 260), outline="black", width=3)
    for x in windows:
        d.rectangle((x, 80, x + 40, 130), outline="black", width=3)
    d.rectangle((300, 270, 398, 298), fill=(120, 120, 120))
    return img


def png16(colour_type, channels, sample, trns=None, size=8):
    """A 16-bit PNG filled with one sample; Pillow cannot write 16-bit colour itself."""
    import struct
    import zlib

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\0" + sample * size for _ in range(size))
    assert len(sample) == 2 * channels
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 16, colour_type, 0, 0, 0))
            + (chunk(b"tRNS", trns) if trns else b"") + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def quiet(fn, *a):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return fn(*a)


def planar_tiff16(w=8, h=8):
    """An uncompressed RGB TIFF with one 16-bit plane per channel (PlanarConfiguration 2), which Pillow loads as RGB."""
    import struct
    plane = struct.pack(f"<{w * h}H", *([40000] * (w * h)))
    entries = 10
    ifd = 8
    extra = ifd + 2 + entries * 12 + 4
    bits_at, offs_at, counts_at = extra, extra + 6, extra + 18
    data_at = extra + 30
    tags = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 3, bits_at), (259, 3, 1, 1), (262, 3, 1, 2),
            (273, 4, 3, offs_at), (277, 3, 1, 3), (278, 3, 1, h), (279, 4, 3, counts_at), (284, 3, 1, 2)]
    out = b"II*\0" + struct.pack("<I", ifd) + struct.pack("<H", entries)
    for tag, typ, n, v in tags:
        out += struct.pack("<HHI", tag, typ, n) + (struct.pack("<HH", v, 0) if typ == 3 and n == 1 else struct.pack("<I", v))
    out += struct.pack("<I", 0)
    out += struct.pack("<3H", 16, 16, 16)
    out += struct.pack("<3I", *(data_at + i * len(plane) for i in range(3)))
    out += struct.pack("<3I", *([len(plane)] * 3))
    return out + plane * 3


class PrepDrawing(unittest.TestCase):
    def test_crop_mask_and_edges(self):
        src = facade([70, 290])
        line, edges = prep_drawing.prep(src, crop=(20, 20, 380, 299), masks=[(300, 270, 398, 298)])
        self.assertEqual(line.size, (360, 279))
        self.assertEqual(set(line.getdata()) <= {0, 255}, True)
        self.assertGreater(line.histogram()[0], 0, "linework kept the lines")
        # Title block at source (300..398, 270..298) is blanked: crop coordinates (280.., 250..).
        self.assertEqual(line.crop((285, 252, 355, 275)).getextrema(), (255, 255))
        self.assertGreater(edges.histogram()[255], 0)

    def test_cli_writes_files(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t, "elev.png")
            facade([70]).save(src)
            rc = quiet(prep_drawing.main, [str(src), f"{t}/o/line.png", "--edges", f"{t}/o/edges.png", "--despeckle", "2"])
            self.assertEqual(rc, 0)
            self.assertTrue(Path(t, "o/line.png").is_file() and Path(t, "o/edges.png").is_file())

    def test_transparent_background_reads_as_white(self):
        img = Image.new("RGBA", (60, 40), (0, 0, 0, 0))
        ImageDraw.Draw(img).line((5, 20, 55, 20), fill=(0, 0, 0, 255), width=3)
        line, _ = prep_drawing.prep(img)
        self.assertEqual(line.getpixel((5, 5)), 255)
        self.assertEqual(line.getpixel((30, 20)), 0)

    def test_colour_key_transparency_reads_as_white(self):
        img = Image.new("RGB", (60, 40), (0, 0, 0))
        ImageDraw.Draw(img).line((5, 20, 55, 20), fill=(30, 30, 30), width=3)
        buf = io.BytesIO()
        img.save(buf, "PNG", transparency=(0, 0, 0))  # black is the transparent colour key
        buf.seek(0)
        line, _ = prep_drawing.prep(Image.open(buf))
        self.assertEqual(line.getpixel((5, 5)), 255)
        self.assertEqual(line.getpixel((30, 20)), 0)

    def test_despeckle_keeps_lines_thicker_than_n_and_drops_dots(self):
        img = Image.new("L", (80, 40), 255)
        d = ImageDraw.Draw(img)
        d.rectangle((5, 18, 75, 21), fill=0)  # 4 px line
        d.point((40, 5), fill=0)  # 1 px speck
        line, _ = prep_drawing.prep(img, min_size=2)
        self.assertEqual(line.getpixel((40, 19)), 0)
        self.assertEqual(line.getpixel((40, 5)), 255)

    def test_invert_reads_light_lines_on_dark(self):
        img = Image.new("RGB", (60, 40), "black")
        ImageDraw.Draw(img).rectangle((10, 10, 50, 30), outline="white", width=2)
        line, _ = prep_drawing.prep(img, invert=True)
        self.assertEqual(line.getpixel((2, 2)), 255, "background white")
        self.assertEqual(line.getpixel((10, 20)), 0, "line black")
        d = Path(tempfile.mkdtemp())
        img.save(d / "dark.png")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(prep_drawing.main([str(d / "dark.png"), str(d / "l.png"), "--invert"]), 0)
        with Image.open(d / "l.png") as out:
            self.assertEqual((out.getpixel((2, 2)), out.getpixel((10, 20))), (255, 0))

    def test_invert_keeps_transparent_margins_white(self):
        img = Image.new("RGBA", (80, 60), (0, 0, 0, 0))
        ImageDraw.Draw(img).rectangle((10, 10, 70, 50), fill=(0, 0, 0, 255), outline=(255, 255, 255, 255), width=2)
        line, _ = prep_drawing.prep(img, invert=True)
        self.assertEqual(line.getpixel((2, 2)), 255, "transparent margin white")
        self.assertEqual(line.getpixel((40, 30)), 255, "dark drawing background white")
        self.assertEqual(line.getpixel((10, 30)), 0, "wall line black")

    def test_despeckle_guidance_keeps_sloped_lines(self):
        # SKILL.md: keep N below the thinnest line width divided by 1.5; the square window takes sloped lines sooner.
        for n, kept in ((5, True), (7, False)):
            img = Image.new("RGB", (100, 100), "white")
            ImageDraw.Draw(img).line((10, 10, 90, 90), fill="black", width=8)
            line, _ = prep_drawing.prep(img, min_size=n)
            self.assertEqual(line.getpixel((50, 50)) == 0, kept, n)

    def test_despeckle_clears_marks_at_the_border(self):
        img = Image.new("RGB", (40, 40), "white")
        ImageDraw.Draw(img).rectangle((0, 0, 39, 1), fill="black")  # a 2 px stripe along the top edge
        ImageDraw.Draw(img).rectangle((10, 10, 29, 29), fill="black")  # a solid mark that stays
        line, _ = prep_drawing.prep(img, min_size=3)
        self.assertEqual(line.crop((0, 0, 40, 2)).getextrema(), (255, 255), "the border stripe is a speck like any other")
        self.assertEqual(line.getpixel((20, 20)), 0)

    def test_high_bit_images_are_refused(self):
        for mode, bg in (("I", 60000), ("F", 0.9)):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "8-bit"):
                prep_drawing.prep(Image.new(mode, (20, 20), bg))
        d = Path(tempfile.mkdtemp())
        files = {"grey16.png": png16(0, 1, b"\xea\x60"), "rgb16.png": png16(2, 3, b"\x30\x39\x5b\xa0\x87\x07"),
                 "rgb16-key.png": png16(2, 3, b"\x30\x39\x5b\xa0\x87\x07", trns=b"\x30\x39\x5b\xa0\x87\x07"),
                 "rgb16.ppm": b"P6 8 8 65535\n" + b"\x30\x39" * 192, "rgb16-plain.ppm": b"P3 1 1 65535\n1 2 3\n",
                 "rgb16-planar.tif": planar_tiff16()}
        for name, data in files.items():
            src = d / name
            src.write_bytes(data)
            Image.open(src).load()  # a valid PNG
            with self.subTest(name):
                err = io.StringIO()
                with redirect_stderr(err), redirect_stdout(io.StringIO()):
                    self.assertEqual(prep_drawing.main([str(src), str(d / "out.png")]), 1)
                    self.assertEqual(overlay_check.main([str(src), str(src), str(d / "ov")]), 1)
                self.assertEqual(err.getvalue().count("export the drawing as an 8-bit PNG"), 2, err.getvalue())
        self.assertFalse((d / "out.png").exists())

    def test_exif_rotation_and_unverifiable_formats(self):
        d = Path(tempfile.mkdtemp())
        img = Image.new("RGB", (60, 40), "white")
        ImageDraw.Draw(img).line((5, 20, 55, 20), fill="black", width=3)  # horizontal as stored
        exif = Image.Exif()
        exif[0x0112] = 6  # viewers rotate it 90 degrees clockwise
        img.save(d / "rot.jpg", exif=exif.tobytes(), quality=95)
        upright = drawing_image.open_drawing(d / "rot.jpg")
        self.assertEqual(upright.size, (40, 60))
        img.save(d / "draw.tga")  # outside the list, like JPEG 2000, whose 16-bit samples Pillow hides
        with self.assertRaisesRegex(ValueError, "TGA is not supported"):
            drawing_image.open_drawing(d / "draw.tga")

    def test_missing_source(self):
        self.assertEqual(quiet(prep_drawing.main, ["/nonexistent.png", "/tmp/x.png"]), 1)


class PrepDrawingEdges(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.src = self.t / "elev.png"
        facade([70]).save(self.src)

    def tearDown(self):
        shutil.rmtree(self.t)

    def test_crop_outside_the_image_is_refused(self):
        with self.assertRaisesRegex(ValueError, "runs outside the 400x300 image"):
            prep_drawing.prep(Image.open(self.src), crop=(0, 0, 500, 300))
        self.assertEqual(quiet(prep_drawing.main, [str(self.src), str(self.t / "l.png"), "--crop", "0,0,500,300"]), 1)

    def test_bad_boxes_and_ranges_are_refused(self):
        for args in (["--crop", "10,10,10,50"], ["--crop", "1,2,3"], ["--crop", "1.5,2,30,40"],
                     ["--threshold", "300"], ["--despeckle", "-1"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                quiet(prep_drawing.main, [str(self.src), str(self.t / "l.png"), *args])

    def test_source_linework_and_edges_must_differ(self):
        for args in ([str(self.src), str(self.src)], [str(self.src), str(self.t / "l.png"), "--edges", str(self.t / "l.png")]):
            with self.subTest(args=args):
                self.assertEqual(quiet(prep_drawing.main, args), 1)
        with Image.open(self.src) as im:
            self.assertEqual(im.size, (400, 300), "source untouched")

    def test_hard_links_and_case_aliases_count_as_the_source(self):
        link = self.t / "link.png"
        os.link(self.src, link)
        cases = [[str(self.src), str(link)], [str(self.src), str(self.t / "new.png"), "--edges", str(self.t / "NEW.png")]]
        if (self.t / "ELEV.png").exists():  # a case-insensitive disk, as macOS and Windows default to
            cases.append([str(self.src), str(self.t / "ELEV.png")])
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(quiet(prep_drawing.main, args), 1)
        with Image.open(self.src) as im:
            self.assertEqual(im.size, (400, 300), "source untouched")

    def test_case_and_unicode_rules_for_output_names(self):
        same, nfc, nfd = drawing_image.same_file, "fa\u00e7ade.png", "fac\u0327ade.png"
        self.assertTrue(same(self.t / nfc, self.t / nfd), "two new names in composed and decomposed form")
        self.assertTrue(same(self.t / "new.png", self.t / "NEW.png"))
        self.assertTrue(same(self.t / "\u039c\u03b1\u0390\u03bf\u03c5.png", self.t / "\u039c\u0391\u03aa\u0301\u039f\u03a5.PNG"),
                        "case and Unicode form differing together")
        self.assertTrue(same(self.src, self.t / "new-dir" / ".." / self.src.name), "an alias through a directory not yet made")
        if not (self.t / "ELEV.png").exists():  # a case-sensitive disk: an existing file and a new case variant differ
            self.assertFalse(same(self.src, self.t / "ELEV.png"))

    def test_despeckle_has_no_hidden_ceiling(self):
        with mock.patch.object(prep_drawing.ImageFilter, "MaxFilter", side_effect=AssertionError("rank filter ran")), \
                mock.patch.object(prep_drawing.ImageFilter, "MinFilter", side_effect=AssertionError("rank filter ran")):
            self.assertEqual(quiet(prep_drawing.main, [str(self.src), str(self.t / "l.png"), "--despeckle", "500",
                                                       "--edges", str(self.t / "e.png")]), 0)
        with Image.open(self.t / "l.png") as line, Image.open(self.t / "e.png") as edges:
            self.assertEqual(line.getextrema(), (255, 255), "a window wider than the image removes every mark")
            self.assertEqual(edges.getextrema(), (0, 0))

    def test_oversized_scan_fails_with_a_message(self):
        err = io.StringIO()
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000), redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = prep_drawing.main([str(self.src), str(self.t / "l.png")])
        self.assertEqual(rc, 1)
        self.assertIn("downscale the scan", err.getvalue())


class OverlayCheck(unittest.TestCase):
    def test_identical_is_full_coverage(self):
        img = facade([70, 290])
        _, _, cov, prec = overlay_check.check(img, img.copy())
        self.assertGreater(cov, 0.99)
        self.assertGreater(prec, 0.99)

    def test_missing_window_lowers_coverage_and_shows_red(self):
        _, diff, cov, _ = overlay_check.check(facade([70, 290]), facade([70]))
        self.assertLess(cov, 0.95)
        red = diff.crop((290, 80, 331, 131))
        self.assertIn((230, 30, 30), set(red.getdata()), "the missing window is drawn red")

    def test_extra_window_lowers_precision(self):
        _, _, _, prec = overlay_check.check(facade([70]), facade([70, 290]))
        self.assertLess(prec, 0.95)

    def test_out_of_range_options_are_refused(self):
        with tempfile.TemporaryDirectory() as t:
            ref = Path(t, "r.png")
            facade([70]).save(ref)
            for args in (["--tolerance", "-1"], ["--opacity", "2"], ["--min-coverage", "1.5"]):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    quiet(overlay_check.main, [str(ref), str(ref), f"{t}/o", *args])

    def test_render_is_resized_to_reference(self):
        ref = facade([70, 290])
        _, _, cov, _ = overlay_check.check(ref, ref.resize((800, 600)))
        self.assertGreater(cov, 0.9)

    def test_aspect_mismatch_warns(self):
        ref = Image.new("RGB", (160, 90), "white")
        err = io.StringIO()
        with redirect_stderr(err):
            overlay_check.check(ref, Image.new("RGB", (150, 100), "white"))
        self.assertIn("aspect ratios differ", err.getvalue())

    def test_min_coverage_gate(self):
        with tempfile.TemporaryDirectory() as t:
            facade([70, 290]).save(f"{t}/ref.png")
            facade([70]).save(f"{t}/ren.png")
            args = [f"{t}/ref.png", f"{t}/ren.png", f"{t}/chk"]
            self.assertEqual(quiet(overlay_check.main, args), 0)
            self.assertEqual(quiet(overlay_check.main, args + ["--min-coverage", "0.99"]), 1)
            self.assertTrue(Path(t, "chk/overlay.png").is_file() and Path(t, "chk/diff.png").is_file())


    def test_edgeless_reference_is_unscorable(self):
        for size in ((200, 100), (1, 100)):  # blank, and too thin to have an interior
            with tempfile.TemporaryDirectory() as t:
                Image.new("RGB", size, "white").save(f"{t}/ref.png")
                facade([70]).save(f"{t}/ren.png")
                err = io.StringIO()
                with redirect_stderr(err), redirect_stdout(io.StringIO()):
                    rc = overlay_check.main([f"{t}/ref.png", f"{t}/ren.png", f"{t}/chk", "--min-coverage", "1"])
                self.assertEqual(rc, 1, size)
                self.assertIn("no edges", err.getvalue())

# Response shape from the Interactions API docs (https://aistudio.google.com/docs/image-generation,
# read 2026-12-13). Not yet validated against a live call: no key in CI. Re-check on a docs change.
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
DOC_RESPONSE = {"id": "int_123", "steps": [
    {"type": "model_output", "content": [{"type": "text", "text": "Here you go"}, {"type": "image", "data": PNG}]}]}


class GeminiRender(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.img = Path(self.t, "clay.png")
        facade([70]).save(self.img)

    def tearDown(self):
        shutil.rmtree(self.t)

    def run_main(self, argv, key="k", **patches):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": key}), redirect_stderr(err), redirect_stdout(io.StringIO()):
            with mock.patch.object(gemini_render, "call", **patches) as call:
                rc = gemini_render.main(argv)
        return rc, err.getvalue(), call

    def test_key_with_spaces_or_control_characters_is_refused_without_echo(self):
        for key in ("bad key-secret", "bad\x07key-secret", "k\u00e9y-secret"):
            with self.subTest(key=repr(key)):
                rc, err, call = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"], key=key, return_value=DOC_RESPONSE)
                self.assertEqual(rc, 2)
                self.assertNotIn("secret", err)
                call.assert_not_called()

    def test_key_with_whitespace_at_either_end_is_refused(self):
        for key in ("k-secret\n", " k-secret", "k-secret\t", "k-secret "):
            with self.subTest(key=repr(key)):
                rc, err, call = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"], key=key, return_value=DOC_RESPONSE)
                self.assertEqual(rc, 2)
                self.assertNotIn("secret", err)
                call.assert_not_called()

    def test_network_and_json_failures_exit_1_on_one_line(self):
        for boom in (ConnectionResetError("reset"), json.JSONDecodeError("x", "doc", 0), TimeoutError(),
                     http.client.IncompleteRead(b"x")):
            with self.subTest(boom=type(boom).__name__):
                rc, err, _ = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"], side_effect=boom)
                self.assertEqual(rc, 1)
                self.assertNotIn("Traceback", err)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertFalse(Path(self.t, "o.png").exists())

    def test_pretty_printed_http_error_is_one_closed_line(self):
        body = b'{\n  "error": {\n    "code": 429,\n    "message": "quota exhausted"\n  }\n}\n'
        boom = urllib.error.HTTPError("u", 429, "busy", {}, io.BytesIO(body))
        rc, err, _ = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"], side_effect=boom)
        self.assertEqual(rc, 1)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("quota exhausted", err)
        self.assertTrue(boom.fp.closed, "the response is closed, not left to the garbage collector")

    def test_http_error_with_a_truncated_body_exits_1_on_one_line(self):
        boom = urllib.error.HTTPError("u", 503, "busy", {}, None)
        with mock.patch.object(boom, "read", side_effect=http.client.IncompleteRead(b"x")):
            rc, err, _ = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"], side_effect=boom)
        self.assertEqual(rc, 1)
        self.assertIn("HTTP 503", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_error_response_says_why(self):
        rc, err, _ = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"],
                                   return_value={"id": "int_9", "error": {"message": "quota exhausted"}})
        self.assertEqual(rc, 1)
        self.assertIn("quota exhausted", err)
        self.assertIn("int_9", err)

    def test_non_image_response_bytes_are_refused(self):
        resp = {"id": "i", "steps": [{"type": "model_output", "content": [
            {"type": "image", "data": base64.b64encode(b"<html>nope</html>").decode()}]}]}
        rc, _, _ = self.run_main([str(Path(self.t, "o.png")), "--prompt", "p"], return_value=resp)
        self.assertEqual(rc, 1)
        self.assertFalse(Path(self.t, "o.png").exists())

    def test_missing_or_empty_prompt_file_exits_1(self):
        empty = Path(self.t, "empty.txt")
        empty.write_text("  \n")
        for pf in (Path(self.t, "nope.txt"), empty):
            with self.subTest(pf=pf.name):
                rc, err, call = self.run_main([str(Path(self.t, "o.png")), "--prompt-file", str(pf)], return_value=DOC_RESPONSE)
                self.assertEqual(rc, 1)
                self.assertNotIn("Traceback", err)
                call.assert_not_called()

    def test_mime_comes_from_the_bytes_and_paths_may_hold_equals(self):
        odd = Path(self.t, "a=b.jpg")
        odd.write_bytes(self.img.read_bytes())  # a PNG with a .jpg name
        rc, _, call = self.run_main([str(Path(self.t, "o.png")), "--image", f"{odd}=plan view", "--prompt", "p"], return_value=DOC_RESPONSE)
        self.assertEqual(rc, 0)
        part = call.call_args.args[0]["input"][0]
        self.assertEqual(part["mime_type"], "image/png")

    def test_request_labels_every_image_in_order(self):
        data = self.img.read_bytes()
        body, text = gemini_render.build_request("m", [(self.img, "clay render: keep geometry", data), (self.img, "mood only", data)],
                                                 "Render it.", "16:9", "2K")
        self.assertTrue(text.startswith("Image 1: clay render: keep geometry.\nImage 2: mood only.\n\nRender it."))
        self.assertEqual([i["type"] for i in body["input"]], ["image", "image", "text"])
        self.assertEqual(body["response_format"], {"type": "image", "mime_type": "image/png", "aspect_ratio": "16:9", "image_size": "2K"})

    def test_image_needs_a_role(self):
        with self.assertRaises(SystemExit):
            quiet(gemini_render.main, [f"{self.t}/o.png", "--image", str(self.img), "--prompt", "x"])

    def test_dry_run_needs_no_key_and_elides_data(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stdout(out):
            rc = gemini_render.main([f"{self.t}/o.png", "--image", f"{self.img}=clay", "--prompt", "x", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("base64 chars>", out.getvalue())
        self.assertNotIn(base64.b64encode(self.img.read_bytes()).decode()[:40], out.getvalue())

    def test_missing_key_exits_2_without_calling(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(gemini_render, "call") as call:
            rc = quiet(gemini_render.main, [f"{self.t}/o.png", "--prompt", "x"])
        self.assertEqual(rc, 2)
        call.assert_not_called()

    def test_writes_image_and_record_without_the_key(self):
        out = Path(self.t, "r/pass1.png")
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "secret-key-value"}), \
                mock.patch.object(gemini_render, "call", return_value=DOC_RESPONSE) as call:
            rc = quiet(gemini_render.main, [str(out), "--image", f"{self.img}=clay: keep geometry", "--prompt", "Render."])
        self.assertEqual(rc, 0)
        self.assertEqual(call.call_args.args[1], "secret-key-value")
        self.assertEqual(out.read_bytes(), b"\x89PNG\r\n\x1a\nfake")
        record = Path(f"{out}.json").read_text()
        self.assertNotIn("secret-key-value", record)
        rec = json.loads(record)
        self.assertEqual(rec["interaction_id"], "int_123")
        self.assertEqual(rec["images"][0]["role"], "clay: keep geometry")
        self.assertEqual(len(rec["images"][0]["sha256"]), 64)

    def test_no_image_in_response_fails_with_model_text(self):
        resp = {"steps": [{"type": "model_output", "content": [{"type": "text", "text": "I can't do that"}]}]}
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), mock.patch.object(gemini_render, "call", return_value=resp), \
                redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = gemini_render.main([f"{self.t}/o.png", "--prompt", "x"])
        self.assertEqual(rc, 1)
        self.assertIn("I can't do that", err.getvalue())

    def test_key_goes_only_in_the_header(self):
        img = Path(self.t) / "a.png"
        Image.new("RGB", (4, 4)).save(img)
        sent = {}

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout):
            sent["url"], sent["headers"], sent["body"] = req.full_url, dict(req.header_items()), req.data
            return Resp(json.dumps(DOC_RESPONSE).encode())

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k-secret"}), \
                mock.patch("urllib.request.urlopen", fake_urlopen), redirect_stdout(io.StringIO()):
            rc = gemini_render.main([str(Path(self.t) / "o.png"), "--image", f"{img}=plan", "--prompt", "p"])
        self.assertEqual(rc, 0)
        self.assertEqual(sent["headers"].get("X-goog-api-key"), "k-secret")
        self.assertNotIn("k-secret", sent["url"])
        self.assertNotIn(b"k-secret", sent["body"])

    def test_http_error_exits_1(self):
        err = io.StringIO()
        boom = gemini_render.urllib.error.HTTPError(gemini_render.ENDPOINT, 403, "Forbidden", {}, io.BytesIO(b"denied"))
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch.object(gemini_render, "call", side_effect=boom), redirect_stderr(err):
            rc = gemini_render.main([str(Path(self.t) / "o.png"), "--prompt", "p"])
        self.assertEqual(rc, 1)
        self.assertIn("HTTP 403: denied", err.getvalue())

    def test_refuses_to_overwrite_an_input(self):
        img = Path(self.t) / "pass1.png"
        Image.new("RGB", (4, 4)).save(img)
        with mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()):
            rc = gemini_render.main([str(img), "--image", f"{img}=previous pass", "--prompt", "p"])
        self.assertEqual(rc, 1)
        call.assert_not_called()

    def test_refuses_to_overwrite_an_input_through_a_hard_link(self):
        img = Path(self.t) / "pass1.png"
        Image.new("RGB", (4, 4)).save(img)
        out = Path(self.t) / "pass2.png"
        os.link(img, out)
        with mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()):
            rc = gemini_render.main([str(out), "--image", f"{img}=previous pass", "--prompt", "p"])
        self.assertEqual(rc, 1)
        call.assert_not_called()

    def test_refuses_a_linked_record(self):
        out = Path(self.t) / "pass.png"
        Image.new("RGB", (4, 4)).save(out)
        for name, link in (("dangling", lambda r: r.symlink_to(Path(self.t) / "new.png")),
                           ("symlink", lambda r: r.symlink_to(out)), ("hardlink", lambda r: os.link(out, r))):
            with self.subTest(name):
                rec = Path(f"{out}.json")
                link(rec)
                with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                        mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()):
                    rc = gemini_render.main([str(out), "--prompt", "p"])
                rec.unlink()
                self.assertEqual(rc, 1)
                call.assert_not_called()

    def test_occupied_record_path_is_refused_before_the_call(self):
        out = Path(self.t) / "pass.png"
        Path(f"{out}.json").mkdir()
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()):
            rc = gemini_render.main([str(out), "--prompt", "p"])
        self.assertEqual(rc, 1)
        call.assert_not_called()
        self.assertFalse(out.exists())

    def test_existing_output_or_record_is_refused(self):
        for name in ("pass.png", "pass.png.json"):
            with self.subTest(name):
                d = Path(tempfile.mkdtemp())
                (d / name).write_text("old")
                with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                        mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()):
                    rc = gemini_render.main([str(d / "pass.png"), "--prompt", "p"])
                self.assertEqual(rc, 1)
                call.assert_not_called()
                self.assertEqual((d / name).read_text(), "old")

    def test_unusable_destination_is_refused_before_the_call(self):
        blocker = Path(self.t) / "afile"
        blocker.write_text("x")
        long = Path(self.t) / ("n" * 250 + ".png")  # the image name fits, its .json record does not
        for out in (blocker / "pass.png", long):
            with self.subTest(str(out)[-20:]):
                with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                        mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()):
                    rc = gemini_render.main([str(out), "--prompt", "p"])
                self.assertEqual(rc, 1)
                call.assert_not_called()
                self.assertFalse(os.path.lexists(long))

    def test_reserved_files_are_written_whatever_the_umask(self):
        out = Path(self.t) / "pass.png"
        resp = {"id": "i1", "outputs": [{"type": "image", "data": base64.b64encode(b"\x89PNG\r\n\x1a\nDATA").decode()}]}
        old = os.umask(0o222)
        try:
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), mock.patch.object(gemini_render, "call", return_value=resp), \
                    mock.patch.object(gemini_render, "last_image", return_value=resp["outputs"][0]["data"]), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rc = gemini_render.main([str(out), "--prompt", "p"])
        finally:
            os.umask(old)
        self.assertEqual(rc, 0)
        self.assertEqual(out.read_bytes(), b"\x89PNG\r\n\x1a\nDATA")
        self.assertEqual(json.loads(Path(f"{out}.json").read_text())["interaction_id"], "i1")

    def test_terminated_run_leaves_no_files(self):
        out = Path(self.t) / "pass.png"
        before = signal.getsignal(signal.SIGTERM)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch.object(gemini_render, "call", side_effect=lambda *_: os.kill(os.getpid(), signal.SIGTERM)), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            gemini_render.main([str(out), "--prompt", "p"])
        self.assertFalse(out.exists() or Path(f"{out}.json").exists())
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_cancel_while_reserving_leaves_no_files(self):
        out = Path(self.t) / "pass.png"
        before = signal.getsignal(signal.SIGTERM)
        real_open = open

        def open_then_cancel(*args, **kw):
            fh = real_open(*args, **kw)
            os.kill(os.getpid(), signal.SIGTERM)  # after the file exists, before main holds the handle
            return fh

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), mock.patch("builtins.open", open_then_cancel), \
                mock.patch.object(gemini_render, "call") as call, redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as ex:
            gemini_render.main([str(out), "--prompt", "p"])
        self.assertEqual(ex.exception.code, 143)
        call.assert_not_called()
        self.assertFalse(out.exists() or Path(f"{out}.json").exists())
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_failed_call_leaves_no_files(self):
        out = Path(self.t) / "pass.png"
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch.object(gemini_render, "call", side_effect=TimeoutError), redirect_stderr(io.StringIO()):
            rc = gemini_render.main([str(out), "--prompt", "p"])
        self.assertEqual(rc, 1)
        self.assertFalse(out.exists() or Path(f"{out}.json").exists())

    def test_record_hashes_the_bytes_that_were_sent(self):
        out = Path(self.t) / "pass.png"
        real = gemini_render.build_request
        sent = []

        def build_then_swap(*args):
            body, text = real(*args)
            sent.append(base64.b64decode(body["input"][0]["data"]))
            Image.new("RGB", (9, 9), "red").save(self.img)  # the file changes after it was read
            return body, text

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), mock.patch.object(gemini_render, "build_request", build_then_swap), \
                mock.patch.object(gemini_render, "call", return_value=DOC_RESPONSE), redirect_stdout(io.StringIO()):
            rc = gemini_render.main([str(out), "--image", f"{self.img}=clay", "--prompt", "p"])
        self.assertEqual(rc, 0)
        record = json.loads(Path(f"{out}.json").read_text())
        self.assertEqual(record["images"][0]["sha256"], hashlib.sha256(sent[0]).hexdigest())

    def test_refuses_to_overwrite_the_prompt_file(self):
        out = Path(self.t, "pass.png")
        prompt = Path(f"{out}.json")
        prompt.write_text("Render it.")
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch.object(gemini_render, "call", return_value=DOC_RESPONSE) as call, redirect_stderr(io.StringIO()):
            rc = gemini_render.main([str(out), "--prompt-file", str(prompt)])
        self.assertEqual(rc, 1)
        call.assert_not_called()
        self.assertEqual(prompt.read_text(), "Render it.")

    def test_unsupported_image_type(self):
        img = Path(self.t) / "a.tif"
        img.write_bytes(b"x")
        err = io.StringIO()
        with redirect_stderr(err):
            rc = gemini_render.main([str(Path(self.t) / "o.png"), "--image", f"{img}=plan", "--prompt", "p", "--dry-run"])
        self.assertEqual(rc, 1)
        self.assertIn("PNG, JPEG or WebP", err.getvalue())

    def test_too_many_images(self):
        args = [f"{self.t}/o.png", "--prompt", "x"] + ["--image", f"{self.img}=r"] * 15
        self.assertEqual(quiet(gemini_render.main, args), 1)


def run_blender(*args):
    return subprocess.run([BLENDER, "-b", "--python-exit-code", "1", "-P", str(SCRIPTS / "blender_clay_depth.py"), "--", *args],
                          capture_output=True, text=True, timeout=600)


MAKE_IFC = """
import sys, numpy as np
from ifcopenshell.api import root, unit, context, geometry, spatial, aggregate, project
args = sys.argv[sys.argv.index("--") + 1:]  # ox oy path [turn degrees]
ox, oy, path, turn = float(args[0]), float(args[1]), args[2], float(args[3]) if len(args) > 3 else 0.0
f = project.create_file()
proj = root.create_entity(f, ifc_class="IfcProject", name="p")
unit.assign_unit(f)
ctx = context.add_context(f, context_type="Model")
body = context.add_context(f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=ctx)
site = root.create_entity(f, ifc_class="IfcSite", name="s")
aggregate.assign_object(f, relating_object=proj, products=[site])
wall = root.create_entity(f, ifc_class="IfcWall", name="w")
spatial.assign_container(f, relating_structure=site, products=[wall])
c, s = np.cos(np.radians(turn)), np.sin(np.radians(turn))
m = np.eye(4); m[0][0], m[0][1], m[1][0], m[1][1] = c, -s, s, c; m[0][3], m[1][3] = ox, oy
geometry.edit_object_placement(f, product=site, matrix=m.copy(), is_si=True)
geometry.edit_object_placement(f, product=wall, matrix=m, is_si=True)
rep = geometry.add_wall_representation(f, context=body, length=12, height=9, thickness=8)
geometry.assign_representation(f, product=wall, representation=rep)
f.write(path)
"""


@unittest.skipUnless(BLENDER, "Blender not installed")
class BlenderClayDepth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = Path(tempfile.mkdtemp())
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(FIXTURES / "camera.json"),
                        "--out", str(cls.t / "full"), "--save", str(cls.t / "scene.blend"))
        assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.t)

    def test_outputs(self):
        with Image.open(self.t / "full/clay.png") as clay, Image.open(self.t / "full/depth.png") as depth:
            size, (lo, hi) = clay.size, depth.convert("L").getextrema()
        self.assertEqual(size, (960, 540))
        self.assertEqual(lo, 0, "background is far (black)")
        self.assertGreater(hi, 200, "nearest geometry is near-white")
        cam = json.loads((self.t / "full/camera.json").read_text())
        self.assertLess(cam["depth_near"], cam["depth_far"])
        self.assertTrue((self.t / "scene.blend").is_file())

    def test_bad_massing_and_camera_values_fail(self):
        spec = json.loads((FIXTURES / "massing.json").read_text())
        cam = json.loads((FIXTURES / "camera.json").read_text())
        cases = {"recess0": (dict(spec, opening_recess=0), cam), "storeys0": (dict(spec, storeys=0, openings=[]), cam),
                 "storeys_frac": (dict(spec, storeys=1.5, openings=[]), cam),
                 "lookat_self": (spec, dict(cam, target=cam["location"])), "cam_type": (spec, dict(cam, type="orthographic"))}
        for name, (m, c) in cases.items():
            with self.subTest(name):
                (self.t / f"bad_{name}.json").write_text(json.dumps(m))
                (self.t / f"badcam_{name}.json").write_text(json.dumps(c))
                r = run_blender("--massing", str(self.t / f"bad_{name}.json"), "--camera", str(self.t / f"badcam_{name}.json"),
                                "--out", str(self.t / f"bad_{name}"))
                self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-1500:])
                self.assertIn("blender_clay_depth:", r.stderr)
                self.assertFalse((self.t / f"bad_{name}/depth.png").exists())

    def test_model_flags_that_would_be_ignored_or_destructive_fail(self):
        glb = self.t / "m.glb"
        glb.write_bytes(b"glTF")
        obj = self.t / "m.obj"
        obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        before = (self.t / "scene.blend").read_bytes()
        cases = {"scale_glb": ["--model", str(glb), "--scale", "0.001"], "up_glb": ["--model", str(glb), "--up", "Z"],
                 "scale_zero": ["--model", str(obj), "--scale", "0"],
                 "save_over_model": ["--model", str(self.t / "scene.blend"), "--save", str(self.t / "scene.blend")],
                 "save_over_model_via_new_dir": ["--model", str(self.t / "scene.blend"), "--save", str(self.t / "new-dir" / ".." / "scene.blend")]}
        for name, args in cases.items():
            with self.subTest(name):
                r = run_blender(*args, "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / f"flag_{name}"))
                self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-1500:])
                self.assertIn("blender_clay_depth:", r.stderr)
        self.assertEqual((self.t / "scene.blend").read_bytes(), before, "the source model is untouched")

    def test_shadow_catcher_is_left_out(self):
        # A shadow catcher cube between the camera and the house: if it counted, the clay pass would show it.
        blend = self.t / "catcher.blend"
        r = subprocess.run([BLENDER, "-b", str(self.t / "scene.blend"), "--python-exit-code", "1", "--python-expr",
                            "import bpy; bpy.ops.mesh.primitive_cube_add(size=6, location=(14, -7, 1.6)); "
                            "bpy.context.active_object.is_shadow_catcher = True; "
                            f"bpy.ops.wm.save_as_mainfile(filepath={str(blend)!r})"], capture_output=True, text=True, timeout=600)
        self.assertTrue(blend.is_file(), r.stderr[-2000:])
        r = run_blender("--model", str(blend), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "catcher"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        with Image.open(self.t / "full/clay.png") as a, Image.open(self.t / "catcher/clay.png") as b:
            diff = ImageChops.difference(a.convert("L"), b.convert("L"))
        self.assertLessEqual(diff.getextrema()[1], 2, "the clay pass matches the scene without the catcher")

    def test_georeferenced_ifc_reports_bonsais_offset(self):
        mk = self.t / "mkifc.py"
        mk.write_text(MAKE_IFC)
        ifc = self.t / "far.ifc"
        r = subprocess.run([BLENDER, "-b", "--python-exit-code", "1", "-P", str(mk), "--", "500000", "5000000", str(ifc)],
                           capture_output=True, text=True, timeout=600)
        if "No module named 'ifcopenshell'" in r.stderr:
            self.skipTest("Bonsai not enabled in Blender")
        self.assertTrue(ifc.is_file(), r.stderr[-2000:])
        # The camera in IFC coordinates sees nothing: Bonsai moved the model near the origin. The failure says so.
        far = {"location": [500022, 4999982, 4], "target": [500006, 5000004, 4], "resolution": [320, 180]}
        (self.t / "camfar.json").write_text(json.dumps(far))
        r = run_blender("--model", str(ifc), "--camera", str(self.t / "camfar.json"), "--out", str(self.t / "far1"))
        self.assertEqual(r.returncode, 1, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("see the offset note above", r.stderr)
        self.assertIn('"ifc_coordinates": true', r.stdout)
        note = re.search(r"moved this georeferenced IFC by -\[([^\]]+)\] m", r.stdout)
        self.assertIsNotNone(note, r.stdout[-2000:])
        off = [float(v) for v in note.group(1).split(",")]
        self.assertAlmostEqual(off[0], 500000, delta=100)
        # Subtracting the printed offset puts the camera where Bonsai put the model; camera.json records the offset.
        shift = lambda v: [a - b for a, b in zip(v, off)]
        near = dict(far, location=shift(far["location"]), target=shift(far["target"]))
        (self.t / "camnear.json").write_text(json.dumps(near))
        r = run_blender("--model", str(ifc), "--camera", str(self.t / "camnear.json"), "--out", str(self.t / "far2"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads((self.t / "far2/camera.json").read_text())["ifc_offset_m"], off)
        # Or the camera stays in IFC coordinates and the script moves it, keeping the originals.
        (self.t / "camifc.json").write_text(json.dumps(dict(far, ifc_coordinates=True)))
        r = run_blender("--model", str(ifc), "--camera", str(self.t / "camifc.json"), "--out", str(self.t / "far3"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        rec = json.loads((self.t / "far3/camera.json").read_text())
        self.assertEqual(rec["ifc_location"], far["location"])
        for a, b in zip(rec["location"], near["location"]):
            self.assertAlmostEqual(a, b, places=3)
        # A non-IFC model refuses the flag rather than ignoring it.
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(self.t / "camifc.json"),
                        "--out", str(self.t / "far4"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("ifc_coordinates", r.stderr)

    def test_ifc_coordinates_on_a_local_ifc_replays_against_the_saved_scene(self):
        mk = self.t / "mkifc.py"
        mk.write_text(MAKE_IFC)
        ifc = self.t / "local.ifc"
        r = subprocess.run([BLENDER, "-b", "--python-exit-code", "1", "-P", str(mk), "--", "0", "0", str(ifc)],
                           capture_output=True, text=True, timeout=600)
        if "No module named 'ifcopenshell'" in r.stderr:
            self.skipTest("Bonsai not enabled in Blender")
        self.assertTrue(ifc.is_file(), r.stderr[-2000:])
        cam = {"location": [22, -18, 4], "target": [6, 4, 4], "resolution": [320, 180], "ifc_coordinates": True}
        (self.t / "camlocal.json").write_text(json.dumps(cam))
        r = run_blender("--model", str(ifc), "--camera", str(self.t / "camlocal.json"), "--out", str(self.t / "local1"),
                        "--save", str(self.t / "local.blend"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertNotIn("ifc_coordinates", json.loads((self.t / "local1/camera.json").read_text()))
        r = run_blender("--model", str(self.t / "local.blend"), "--camera", str(self.t / "local1/camera.json"),
                        "--out", str(self.t / "local2"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])

    def test_rotated_georeferenced_ifc_takes_ifc_coordinates(self):
        # A site turned 90 degrees: subtracting the offset alone would aim the camera wrong; ifc_coordinates does not.
        mk = self.t / "mkifc.py"
        mk.write_text(MAKE_IFC)
        ifc = self.t / "turned.ifc"
        r = subprocess.run([BLENDER, "-b", "--python-exit-code", "1", "-P", str(mk), "--", "500000", "5000000", str(ifc), "90"],
                           capture_output=True, text=True, timeout=600)
        if "No module named 'ifcopenshell'" in r.stderr:
            self.skipTest("Bonsai not enabled in Blender")
        self.assertTrue(ifc.is_file(), r.stderr[-2000:])
        # The unturned test's camera, turned 90 degrees about the wall's origin with the model.
        cam = {"location": [500018, 5000022, 4], "target": [499996, 5000006, 4], "resolution": [320, 180],
               "ifc_coordinates": True}
        (self.t / "camturned.json").write_text(json.dumps(cam))
        r = run_blender("--model", str(ifc), "--camera", str(self.t / "camturned.json"), "--out", str(self.t / "turned"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        rec = json.loads((self.t / "turned/camera.json").read_text())
        self.assertNotEqual(rec["ifc_x_axis"], [1.0, 0.0], "Bonsai turned the model")
        with Image.open(self.t / "turned/depth.png") as d:
            self.assertGreater(d.convert("L").getextrema()[1], 0, "the camera sees the wall")
        self.assertNotIn("ifc_coordinates", rec, "the record is in Blender coordinates")
        moved = [a - b for a, b in zip(cam["location"], rec["ifc_offset_m"])]
        self.assertGreater(max(abs(a - b) for a, b in zip(moved, rec["location"])), 1,
                           "the camera was turned with the model, not only shifted")
        # camera.json replays to the same view.
        r = run_blender("--model", str(ifc), "--camera", str(self.t / "turned/camera.json"), "--out", str(self.t / "turned2"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        with Image.open(self.t / "turned/depth.png") as a, Image.open(self.t / "turned2/depth.png") as b:
            self.assertLessEqual(ImageChops.difference(a.convert("L"), b.convert("L")).getextrema()[1], 2)

    def test_fractional_camera_values_round_trip(self):
        cam = dict(json.loads((FIXTURES / "camera.json").read_text()), shift_x=0.12345678)
        (self.t / "camfrac.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(self.t / "camfrac.json"),
                        "--out", str(self.t / "frac"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        shift = json.loads((self.t / "frac/camera.json").read_text())["shift_x"]
        self.assertEqual(shift, struct.unpack("f", struct.pack("f", 0.12345678))[0], "the float32 Blender stored, not a 6-digit rounding")

    def test_geometry_check_catches_a_missing_window(self):
        spec = json.loads((FIXTURES / "massing.json").read_text())
        spec["openings"] = [o for o in spec["openings"] if not (o["storey"] == 1 and o["offset"] == 5.1)]
        Path(self.t / "drift.json").write_text(json.dumps(spec))
        r = run_blender("--massing", str(self.t / "drift.json"), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "drift"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        ref = Image.open(self.t / "full/clay.png")
        _, _, same, _ = overlay_check.check(ref, ref.copy())
        _, _, cov, _ = overlay_check.check(ref, Image.open(self.t / "drift/clay.png"))
        self.assertLess(cov, same - 0.01, f"coverage {cov:.3f} vs {same:.3f}")

    def test_bad_wall_index_fails(self):
        spec = json.loads((FIXTURES / "massing.json").read_text())
        spec["openings"] = [dict(spec["openings"][0], wall=9)]
        Path(self.t / "bad.json").write_text(json.dumps(spec))
        r = run_blender("--massing", str(self.t / "bad.json"), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "bad"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("wall 9", r.stderr + r.stdout)

    def test_blend_saved_as_jpeg_still_writes_png(self):
        jpeg = self.t / "jpeg.blend"
        expr = ("import bpy; bpy.context.scene.render.image_settings.file_format = 'JPEG'; "
                f"bpy.ops.wm.save_as_mainfile(filepath={str(jpeg)!r})")
        subprocess.run([BLENDER, "-b", str(self.t / "scene.blend"), "--python-expr", expr],
                       capture_output=True, timeout=300, check=True)
        r = run_blender("--model", str(jpeg), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "jpeg"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for name in ("clay.png", "depth.png"):
            self.assertEqual((self.t / "jpeg" / name).read_bytes()[:4], b"\x89PNG", name)

    def blend_with(self, name, expr):
        path = self.t / f"{name}.blend"
        subprocess.run([BLENDER, "-b", str(self.t / "scene.blend"), "--python-expr",
                        f"import bpy, mathutils; {expr}; bpy.ops.wm.save_as_mainfile(filepath={str(path)!r})"],
                       capture_output=True, timeout=300, check=True)
        return path

    def test_saved_render_region_does_not_change_framing(self):
        path = self.blend_with("region", "r = bpy.context.scene.render; r.use_border = r.use_crop_to_border = True; "
                                         "r.border_max_x = 0.5; r.pixel_aspect_x = 2.0")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "region"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for name in ("clay.png", "depth.png"):
            with Image.open(self.t / "region" / name) as im:
                self.assertEqual(im.size, (960, 540), name)

    def test_geometry_hidden_from_render_fails(self):
        path = self.blend_with("hidden", "[setattr(o, 'hide_render', True) for o in bpy.data.objects if o.type == 'MESH']")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "hidden"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("depth pass is empty", r.stderr + r.stdout)

    def pixels(self, path):
        with Image.open(path) as im:
            return im.convert("RGB").tobytes()

    def test_saved_scene_settings_do_not_change_the_passes(self):
        path = self.blend_with("settings", "s = bpy.context.scene; s.view_settings.exposure = -12; "
                                           "s.render.use_multiview = True; s.render.views_format = 'STEREO_3D'")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "settings"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for name in ("clay.png", "depth.png"):
            self.assertEqual(self.pixels(self.t / "settings" / name), self.pixels(self.t / "full" / name), name)

    def test_saved_output_settings_do_not_change_the_passes(self):
        path = self.blend_with("output", "s = bpy.context.scene; im = s.render.image_settings; "
                                         "im.color_management = 'OVERRIDE'; im.view_settings.exposure = -10; im.exr_codec = 'DWAA'")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "output"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for name in ("clay.png", "depth.png"):
            self.assertEqual(self.pixels(self.t / "output" / name), self.pixels(self.t / "full" / name), name)

    def test_collection_excluded_in_the_view_layer_stays_out(self):
        path = self.blend_with("excluded", "s = bpy.context.scene; c = bpy.data.collections.new('ref'); s.collection.children.link(c); "
                                           "meshes = [o for o in s.collection.all_objects if o.type == 'MESH']; "
                                           "[(u.objects.unlink(o)) for o in meshes for u in list(o.users_collection)]; "
                                           "[c.objects.link(o) for o in meshes]; "
                                           "bpy.context.view_layer.layer_collection.children['ref'].exclude = True")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "excluded"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("depth pass is empty", r.stderr + r.stdout)

    def test_world_fog_does_not_fake_geometry(self):
        path = self.blend_with("fog", "w = bpy.context.scene.world; w.use_nodes = True; nt = w.node_tree; "
                                      "v = nt.nodes.new('ShaderNodeVolumeAbsorption'); v.inputs['Density'].default_value = 1.0; "
                                      "nt.links.new(v.outputs[0], nt.nodes['World Output'].inputs['Volume'])")
        cam = dict(json.loads((FIXTURES / "camera.json").read_text()), target=[60, -60, 1.6])
        Path(self.t / "away2.json").write_text(json.dumps(cam))
        r = run_blender("--model", str(path), "--camera", str(self.t / "away2.json"), "--out", str(self.t / "fog"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("depth pass is empty", r.stderr + r.stdout)

    def test_flat_facade_stays_flat(self):
        spec = {"floor_height": 3.0, "storeys": 3, "footprint": [[0, 0], [12, 0], [12, 8], [0, 8]]}
        Path(self.t / "flat.json").write_text(json.dumps(spec))
        cam = {"location": [6, -25, 4.5], "target": [6, 0, 4.5], "lens_mm": 100, "resolution": [320, 180]}
        Path(self.t / "flatcam.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(self.t / "flat.json"), "--camera", str(self.t / "flatcam.json"), "--out", str(self.t / "flat"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        with Image.open(self.t / "flat/depth.png") as im:
            lo, hi = im.convert("L").crop((100, 50, 220, 130)).getextrema()
        self.assertLessEqual(hi - lo, 2, "a plane square to the camera is one depth")
        rec = json.loads((self.t / "flat/camera.json").read_text())
        self.assertLess(rec["depth_near"], rec["depth_far"])

    def test_camera_json_records_the_camera_blender_used(self):
        cam = {"location": [6, -25, 4.5], "target": [6, 0, 4.5], "lens_mm": 0.5, "resolution": [160, 90]}
        Path(self.t / "tinylens.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(self.t / "tinylens.json"),
                        "--out", str(self.t / "tinylens"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        rec = json.loads((self.t / "tinylens/camera.json").read_text())
        self.assertEqual((rec["lens_mm"], rec["type"], rec["shift_x"], rec["resolution"]), (1.0, "PERSP", 0.0, [160, 90]))

    def test_shallow_relief_spans_the_depth_range(self):
        spec = {"floor_height": 3.0, "storeys": 3, "footprint": [[0, 0], [12, 0], [12, 8], [0, 8]]}
        Path(self.t / "relief.json").write_text(json.dumps(spec))
        cam = {"location": [6, -25, 4.5], "target": [6, 0, 4.5], "lens_mm": 100, "resolution": [320, 180]}
        Path(self.t / "reliefcam.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(self.t / "relief.json"), "--camera", str(self.t / "reliefcam.json"),
                        "--out", str(self.t / "relief0"), "--save", str(self.t / "relief0.blend"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        path = self.t / "relief.blend"
        subprocess.run([BLENDER, "-b", str(self.t / "relief0.blend"), "--python-expr",
                        "import bpy; bpy.ops.mesh.primitive_cube_add(size=1, location=(6, -0.01, 4.5)); "
                        "bpy.context.object.scale = (4, 0.02, 4); "
                        f"bpy.ops.wm.save_as_mainfile(filepath={str(path)!r})"], capture_output=True, timeout=300, check=True)
        r = run_blender("--model", str(path), "--camera", str(self.t / "reliefcam.json"), "--out", str(self.t / "relief"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        with Image.open(self.t / "relief/depth.png") as im:
            g = im.convert("L")
            self.assertGreaterEqual(g.getpixel((160, 90)), 240, "the 2 cm panel is near white")
            self.assertLessEqual(g.getpixel((20, 90)), 15, "the wall behind it is near black")

    def test_saved_scene_keeps_clay_settings(self):
        again = self.t / "again.png"
        expr = ("import bpy; s = bpy.context.scene; "
                "print('STATE', s.name, s.render.engine, s.render.film_transparent, s.render.image_settings.file_format, s.render.filepath); "
                f"s.render.filepath = {str(again)!r}; bpy.ops.render.render(write_still=True)")
        r = subprocess.run([BLENDER, "-b", str(self.t / "scene.blend"), "--python-expr", expr], capture_output=True, text=True, timeout=300)
        state = next(line for line in r.stdout.splitlines() if line.startswith("STATE")).split()
        self.assertEqual(state[1:5], ["archviz", "BLENDER_WORKBENCH", "False", "PNG"])
        self.assertTrue(state[5].endswith("clay.png"), state[5])
        self.assertEqual(self.pixels(again), self.pixels(self.t / "full/clay.png"), "rendering the saved scene reproduces clay.png")

    def test_animated_model_renders_at_its_saved_frame(self):
        # Off the frame (500 m up) at frame 1, in place at frame 30, saved at frame 30.
        path = self.blend_with("animated", "s = bpy.context.scene; ms = [o for o in s.objects if o.type == 'MESH']; "
                                           "[(setattr(o, 'location', o.location + mathutils.Vector((0, 0, 500))), o.keyframe_insert('location', frame=1), "
                                           "setattr(o, 'location', o.location - mathutils.Vector((0, 0, 500))), o.keyframe_insert('location', frame=30)) for o in ms]; "
                                           "s.frame_set(30)")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "animated"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        base, got = (json.loads((self.t / d / "camera.json").read_text()) for d in ("full", "animated"))
        self.assertAlmostEqual(got["depth_near"], base["depth_near"], places=2)
        self.assertAlmostEqual(got["depth_far"], base["depth_far"], places=2)

    def test_geometry_the_camera_does_not_see_stays_out(self):
        move = ("s = bpy.context.scene; c = bpy.data.collections.new('ref'); s.collection.children.link(c); "
                "meshes = [o for o in s.collection.all_objects if o.type == 'MESH']; "
                "[(u.objects.unlink(o)) for o in meshes for u in list(o.users_collection)]; "
                "[c.objects.link(o) for o in meshes]; lc = bpy.context.view_layer.layer_collection.children['ref']")
        cases = {"holdout": f"{move}; lc.holdout = True",
                 "indirect": f"{move}; lc.indirect_only = True",
                 "nocamera": "[setattr(o, 'visible_camera', False) for o in bpy.data.objects if o.type == 'MESH']",
                 # also linked into the master collection: Blender's resolved flag, not the first path found, decides
                 "twopaths": f"{move}; [s.collection.objects.link(o) for o in meshes]; lc.indirect_only = True"}
        for name, expr in cases.items():
            with self.subTest(name):
                path = self.blend_with(name, expr)
                r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / name))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("depth pass is empty", r.stderr + r.stdout)

    def assert_same_range(self, name):
        base, got = (json.loads((self.t / d / "camera.json").read_text()) for d in ("full", name))
        self.assertAlmostEqual(got["depth_near"], base["depth_near"], places=2)
        self.assertAlmostEqual(got["depth_far"], base["depth_far"], places=2)

    def test_geometry_parented_to_a_light_stays_in_place(self):
        path = self.blend_with("lightparent", "s = bpy.context.scene; ms = [o for o in s.objects if o.type == 'MESH']; "
                                              "l = bpy.data.objects.new('lamp', bpy.data.lights.new('lamp', 'POINT')); s.collection.objects.link(l); "
                                              "l.location = (0, 0, 100); "
                                              "[(setattr(o, 'location', o.location - mathutils.Vector((0, 0, 100))), setattr(o, 'parent', l)) for o in ms]")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "lightparent"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assert_same_range("lightparent")

    def test_first_render_enabled_view_layer_is_used(self):
        path = self.blend_with("layers", "s = bpy.context.scene; c = bpy.data.collections.new('ref'); s.collection.children.link(c); "
                                          "meshes = [o for o in s.collection.all_objects if o.type == 'MESH']; "
                                          "[(u.objects.unlink(o)) for o in meshes for u in list(o.users_collection)]; "
                                          "[c.objects.link(o) for o in meshes]; vl = bpy.context.view_layer; s.view_layers.new('shown'); "
                                          "vl.layer_collection.children['ref'].exclude = True; vl.use = False")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "layers"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assert_same_range("layers")

    def test_simplify_and_fps_follow_the_saved_scene(self):
        # Simplify at level 0 keeps a level-3 subdivision from rounding the building; fps reaches time-driven geometry.
        path = self.blend_with("simplify", "s = bpy.context.scene; "
                                           "[o.modifiers.new('sub', 'SUBSURF').__setattr__('render_levels', 3) for o in s.objects if o.type == 'MESH']; "
                                           "s.render.use_simplify = True; s.render.simplify_subdivision_render = 0; s.render.fps = 60; s.render.fps_base = 1.001")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "simplify"),
                        "--save", str(self.t / "simplify-out.blend"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        for name in ("clay.png", "depth.png"):
            self.assertEqual(self.pixels(self.t / "simplify" / name), self.pixels(self.t / "full" / name), name)
        r = subprocess.run([BLENDER, "-b", str(self.t / "simplify-out.blend"), "--python-expr",
                            "import bpy; r = bpy.context.scene.render; print('FPS', r.fps, r.fps_base)"], capture_output=True, text=True, timeout=300)
        self.assertIn("FPS 60 1.00", r.stdout)

    def test_wall_thinner_than_half_a_pixel_has_depth(self):
        spec = {"floor_height": 3.0, "storeys": 1, "footprint": [[0, 0], [0.012, 0], [0.012, 1], [0, 1]]}
        Path(self.t / "thin.json").write_text(json.dumps(spec))
        cam = {"location": [0.006, -10, 1.5], "target": [0.006, 0, 1.5], "type": "ORTHO", "ortho_scale": 4, "resolution": [128, 128]}
        Path(self.t / "thincam.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(self.t / "thin.json"), "--camera", str(self.t / "thincam.json"), "--out", str(self.t / "thin"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        with Image.open(self.t / "thin/depth.png") as im:
            self.assertGreater(im.convert("L").getextrema()[1], 0, "the strip has depth")

    def test_unit_scale_other_than_one_is_refused(self):
        path = self.blend_with("mm", "bpy.context.scene.unit_settings.scale_length = 0.001")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "mm"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unit scale 0.001 is not supported", r.stderr + r.stdout)

    def test_background_scene_is_refused(self):
        path = self.blend_with("bgset", "bpy.context.scene.background_set = bpy.data.scenes.new('bg')")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "bgset"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("background scene 'bg' is not supported", r.stderr + r.stdout)

    def test_depth_range_ignores_occluded_geometry(self):
        # A cube hidden behind the building: it must not stretch the depth range.
        path = self.blend_with("occluded", "bpy.ops.mesh.primitive_cube_add(size=1, location=(-2, 15, 1.5))")
        r = run_blender("--model", str(path), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "occluded"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        base, got = (json.loads((self.t / d / "camera.json").read_text()) for d in ("full", "occluded"))
        self.assertEqual((got["depth_near"], got["depth_far"]), (base["depth_near"], base["depth_far"]))
        self.assertEqual(self.pixels(self.t / "occluded/depth.png"), self.pixels(self.t / "full/depth.png"))

    def test_off_frame_model_fails_despite_world_shading(self):
        path = self.blend_with("world", "w = bpy.context.scene.world; w.use_nodes = True; "
                                        "bg = w.node_tree.nodes['Background']; bg.name = 'Sky'; "
                                        "bg.inputs['Color'].default_value = (0.5, 0.5, 0.5, 1)")
        cam = dict(json.loads((FIXTURES / "camera.json").read_text()), target=[22, 10, 1.6], lens_mm=100, shift_y=0)
        Path(self.t / "aside2.json").write_text(json.dumps(cam))
        r = run_blender("--model", str(path), "--camera", str(self.t / "aside2.json"), "--out", str(self.t / "world"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("depth pass is empty", r.stderr + r.stdout)

    def test_geometry_outside_the_frame_fails(self):
        # In front of the camera (positive depth) but outside a narrow 100 mm frame.
        cam = dict(json.loads((FIXTURES / "camera.json").read_text()), target=[22, 10, 1.6], lens_mm=100, shift_y=0)
        Path(self.t / "aside.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(self.t / "aside.json"),
                        "--out", str(self.t / "aside"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("depth pass is empty", r.stderr + r.stdout)

    def test_opening_outside_its_storey_fails(self):
        base = json.loads((FIXTURES / "massing.json").read_text())
        for i, (bad, msg) in enumerate([({"storey": 3}, "storey 3"), ({"offset": -1}, "offset -1"),
                                        ({"sill": 2.5}, "does not fit")]):
            spec = dict(base, openings=[dict(base["openings"][0], **bad)])
            Path(self.t / f"bad{i}.json").write_text(json.dumps(spec))
            r = run_blender("--massing", str(self.t / f"bad{i}.json"), "--camera", str(FIXTURES / "camera.json"),
                            "--out", str(self.t / f"bad{i}"))
            self.assertNotEqual(r.returncode, 0, bad)
            self.assertIn(msg, r.stderr + r.stdout)

    def test_failed_rerun_keeps_the_previous_outputs(self):
        out = self.t / "rerun"
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(FIXTURES / "camera.json"), "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        before = {n: (out / n).read_bytes() for n in ("clay.png", "depth.png", "camera.json")}
        cam = dict(json.loads((FIXTURES / "camera.json").read_text()), target=[60, -60, 1.6])
        Path(self.t / "away.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(self.t / "away.json"), "--out", str(out))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual({n: (out / n).read_bytes() for n in before}, before)
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(before), "no staging left behind")

    def test_failed_save_or_blocked_output_keeps_the_previous_outputs(self):
        out = self.t / "keep"
        args = ["--massing", str(FIXTURES / "massing.json"), "--camera", str(FIXTURES / "camera.json"), "--out", str(out)]
        self.assertEqual(run_blender(*args).returncode, 0)
        before = {n: (out / n).read_bytes() for n in ("clay.png", "depth.png", "camera.json")}
        blocker = self.t / "file"
        blocker.write_text("x")  # --save under a regular file cannot be created
        r = run_blender(*args, "--save", str(blocker / "scene.blend"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual({n: (out / n).read_bytes() for n in before}, before)
        (out / "camera.json").unlink()
        (out / "camera.json").mkdir()
        r = run_blender(*args)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is a directory", r.stderr + r.stdout)
        self.assertEqual({n: (out / n).read_bytes() for n in ("clay.png", "depth.png")},
                         {n: before[n] for n in ("clay.png", "depth.png")})
        self.assertTrue((out / "camera.json").is_dir())

    def test_save_must_be_a_separate_blend(self):
        out = self.t / "save-collision"
        out.mkdir(parents=True, exist_ok=True)
        alias = self.t / "alias.blend"
        alias.symlink_to(out / "Camera.json")  # on a case-insensitive disk this is camera.json
        for save in (out / "camera.json", out / "scene.png", alias):
            with self.subTest(save=save.name):
                r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(FIXTURES / "camera.json"),
                                "--out", str(out), "--save", str(save))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("must be a .blend path", r.stderr + r.stdout)
                self.assertFalse(save.exists() or (out / "camera.json").exists())

    def test_save_creates_its_directory(self):
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(FIXTURES / "camera.json"),
                        "--out", str(self.t / "o"), "--save", str(self.t / "new/dir/scene.blend"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertTrue((self.t / "new/dir/scene.blend").is_file())

    def test_camera_facing_away_fails(self):
        cam = dict(json.loads((FIXTURES / "camera.json").read_text()), target=[60, -60, 1.6])
        Path(self.t / "away.json").write_text(json.dumps(cam))
        r = run_blender("--massing", str(FIXTURES / "massing.json"), "--camera", str(self.t / "away.json"), "--out", str(self.t / "away"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("depth pass is empty", r.stderr + r.stdout)


MAKE_FCSTD = """
import FreeCAD, Part, os
doc = FreeCAD.newDocument("house")
body = doc.addObject("Part::Box", "Body"); body.Length, body.Width, body.Height = 12000, 8000, 9000
win = doc.addObject("Part::Box", "Window"); win.Length, win.Width, win.Height = 1800, 500, 1500
win.Placement.Base = FreeCAD.Vector(1500, -250, 3900)
cut = doc.addObject("Part::Cut", "House"); cut.Base, cut.Tool = body, win
body.Visibility = win.Visibility = False
doc.recompute()
doc.saveAs(os.environ["ARCHVIZ_FCSTD"])
"""


@unittest.skipUnless(FREECAD, "FreeCAD not installed")
class FreecadExport(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        mk = self.t / "make.py"
        mk.write_text(MAKE_FCSTD)
        self.fcstd = self.t / "house.FCStd"
        r = subprocess.run([FREECAD, str(mk)], env=dict(os.environ, ARCHVIZ_FCSTD=str(self.fcstd)), capture_output=True, text=True, timeout=300)
        self.assertTrue(self.fcstd.is_file(), r.stdout[-2000:] + r.stderr[-2000:])

    def tearDown(self):
        shutil.rmtree(self.t)

    def export(self, out):
        return subprocess.run([FREECAD, str(SCRIPTS / "freecad_export.py")], capture_output=True, text=True, timeout=300,
                              env=dict(os.environ, ARCHVIZ_IN=str(self.fcstd), ARCHVIZ_OUT=str(out)))

    def test_export_leaves_neighbouring_files_alone(self):
        neighbour = self.t / "house.obj.partial.obj"  # the old fixed staging name; any user file must survive
        neighbour.write_text("keep me")
        r = self.export(self.t / "house.obj")
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertEqual(neighbour.read_text(), "keep me")
        self.assertEqual(sorted(p.name for p in self.t.iterdir() if p.name.startswith(".")), [], "staging dir removed")

    def test_obj_export_renders_in_blender(self):
        r = self.export(self.t / "house.obj")
        self.assertTrue((self.t / "house.obj").is_file(), r.stdout[-2000:] + r.stderr[-2000:])
        if not BLENDER:
            self.skipTest("Blender not installed")
        # FreeCAD writes millimetres, Z up: the documented --up Z --scale 0.001 puts the house where the fixture camera looks.
        r = run_blender("--model", str(self.t / "house.obj"), "--up", "Z", "--scale", "0.001",
                        "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "r"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertGreater(Image.open(self.t / "r/depth.png").convert("L").getextrema()[1], 200)

    def test_ifc_export_renders_through_bonsai(self):
        r = self.export(self.t / "house.ifc")
        self.assertIn("ISO-10303-21", (self.t / "house.ifc").read_text()[:200], r.stderr[-2000:])
        if not BLENDER:
            self.skipTest("Blender not installed")
        # Bonsai reads the IFC's own units and axes, so no --up or --scale.
        r = run_blender("--model", str(self.t / "house.ifc"), "--camera", str(FIXTURES / "camera.json"), "--out", str(self.t / "i"))
        if "needs the Bonsai extension" in r.stderr + r.stdout:
            self.skipTest("Bonsai not enabled in Blender")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        with Image.open(self.t / "i/depth.png") as d:
            self.assertGreater(d.convert("L").getextrema()[1], 200)

    def test_obj_follows_container_visibility(self):
        mk = self.t / "parts.py"
        mk.write_text("""
import FreeCAD, os
doc = FreeCAD.newDocument("parts")
hidden = doc.addObject("App::Part", "Hidden"); far = doc.addObject("Part::Box", "Far"); hidden.addObject(far)
far.Placement.Base = FreeCAD.Vector(50000, 0, 0); hidden.Visibility = False
shown = doc.addObject("App::Part", "Shown"); box = doc.addObject("Part::Box", "Box"); shown.addObject(box)
outer = doc.addObject("App::Part", "Outer"); inner = doc.addObject("App::Part", "Inner"); outer.addObject(inner)
body = doc.addObject("PartDesign::Body", "Body"); inner.addObject(body)
pad = doc.addObject("PartDesign::AdditiveBox", "Pad"); body.addObject(pad)
outer.Placement = FreeCAD.Placement(FreeCAD.Vector(30000, 0, 0), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 90))
inner.Placement.Base = FreeCAD.Vector(3000, 0, 0)
doc.recompute()
doc.saveAs(os.environ["ARCHVIZ_FCSTD"])
""")
        self.fcstd = self.t / "parts.FCStd"
        subprocess.run([FREECAD, str(mk)], env=dict(os.environ, ARCHVIZ_FCSTD=str(self.fcstd)), capture_output=True, timeout=300)
        r = self.export(self.t / "parts.obj")
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        verts = [tuple(map(float, ln.split()[1:4])) for ln in (self.t / "parts.obj").read_text().splitlines() if ln.startswith("v ")]
        self.assertEqual(len(set(verts)), 16, "the two visible boxes once each: no hidden part, origin planes or second copy")
        near = [v for v in verts if v[0] < 100]
        nested = [v for v in verts if v[0] >= 100]
        self.assertEqual(len(set(near)), 8, "Box sits at the origin")
        # Inner's 3000 mm along X, turned 90 degrees by Outer, lands on +Y; Outer then moves it to x = 30000.
        self.assertEqual({round(v[0]) for v in nested}, {29990, 30000})
        self.assertEqual({round(v[1]) for v in nested}, {3000, 3010})
        self.assertLess(max(v[0] for v in verts), 40000, "the hidden part stays out")

    def test_obj_skips_wires_and_refuses_a_model_without_faces(self):
        mk = self.t / "wires.py"
        mk.write_text("""
import FreeCAD, Part, os
doc = FreeCAD.newDocument("wires")
wire = doc.addObject("Part::Feature", "Wire"); wire.Shape = Part.makeLine(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(90000, 0, 0))
if os.environ["ARCHVIZ_BOX"] == "1":
    doc.addObject("Part::Box", "Box")
doc.recompute()
doc.saveAs(os.environ["ARCHVIZ_FCSTD"])
""")
        out = self.t / "wires.obj"
        for box in ("1", "0"):
            self.fcstd = self.t / f"wires{box}.FCStd"
            subprocess.run([FREECAD, str(mk)], env=dict(os.environ, ARCHVIZ_FCSTD=str(self.fcstd), ARCHVIZ_BOX=box), capture_output=True, timeout=300)
            r = self.export(out)
            if box == "1":
                self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
                before = out.read_text()
                verts = [ln for ln in before.splitlines() if ln.startswith("v ")]
                self.assertEqual(len(set(verts)), 8, "the box only; the wire stays out")
            else:
                self.assertNotEqual(r.returncode, 0, "a model with only a wire has nothing to mesh")
                self.assertEqual(out.read_text(), before, "the previous export is untouched")

    def build(self, name, body):
        mk = self.t / f"{name}.py"
        mk.write_text("import FreeCAD, Part, Mesh, os\ndoc = FreeCAD.newDocument('d')\n" + body +
                      "\ndoc.recompute()\ndoc.saveAs(os.environ['ARCHVIZ_FCSTD'])\n")
        self.fcstd = self.t / f"{name}.FCStd"
        r = subprocess.run([FREECAD, str(mk)], env=dict(os.environ, ARCHVIZ_FCSTD=str(self.fcstd)), capture_output=True, text=True, timeout=300)
        self.assertTrue(self.fcstd.is_file(), r.stdout[-2000:] + r.stderr[-2000:])

    def test_obj_carries_links_and_meshes_and_skips_spaces(self):
        self.build("mixed", """
import Arch
unit = doc.addObject("App::Part", "Unit"); box = doc.addObject("Part::Box", "Box"); unit.addObject(box)
link = doc.addObject("App::Link", "Copy"); link.LinkedObject = unit; link.Placement.Base = FreeCAD.Vector(30000, 0, 0)
scan = doc.addObject("Mesh::Feature", "Scan"); scan.Mesh = Mesh.createBox(1000, 1000, 1000)
scan.Placement.Base = FreeCAD.Vector(0, 0, 20000)
room = doc.addObject("Part::Box", "Room"); room.Placement.Base = FreeCAD.Vector(0, -60000, 0)
Arch.makeSpace(room); room.Visibility = False
""")
        out = self.t / "mixed.obj"
        r = self.export(out)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        verts = {tuple(round(float(x)) for x in ln.split()[1:4]) for ln in out.read_text().splitlines() if ln.startswith("v ")}
        self.assertEqual({v for v in verts if v[0] < 100 and v[2] < 100}, {(x, y, z) for x in (0, 10) for y in (0, 10) for z in (0, 10)})
        self.assertEqual({v[0] for v in verts if v[0] > 20000}, {30000, 30010}, "the link's copy, at the link's place")
        self.assertTrue(any(v[2] > 19000 for v in verts), "the mesh, at its placement")
        self.assertGreater(min(v[1] for v in verts), -1000, "the Arch space (a room volume) stays out")

    def test_a_broken_model_fails_instead_of_exporting(self):
        self.build("broken", """
b = doc.addObject("Part::Box", "B")
c = doc.addObject("Part::Cut", "Cut"); c.Base = b; c.Tool = None
b.Visibility = False
""")
        r = self.export(self.t / "broken.obj")
        self.assertNotEqual(r.returncode, 0, "a feature that cannot recompute must not export as if it were fine")
        self.assertFalse((self.t / "broken.obj").exists())
        self.fcstd = self.t / "garbage.FCStd"
        self.fcstd.write_bytes(b"garbage\n")
        r = self.export(self.t / "garbage.obj")
        self.assertNotEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertFalse((self.t / "garbage.obj").exists())

    def test_a_broken_object_in_a_hidden_part_does_not_block_the_export(self):
        self.build("hiddenbroken", """
part = doc.addObject("App::Part", "Old")
b = doc.addObject("Part::Box", "B"); part.addObject(b)
c = doc.addObject("Part::Cut", "Cut"); c.Base = b; c.Tool = None; part.addObject(c)
b.Visibility = False; part.Visibility = False
doc.addObject("Part::Box", "Keep")
""")
        out = self.t / "hiddenbroken.obj"
        r = self.export(out)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("v ", out.read_text())

    def test_a_visible_broken_object_used_by_a_hidden_one_still_blocks(self):
        self.build("usedbroken", """
b = doc.addObject("Part::Box", "B"); b.Visibility = False
root = doc.addObject("Part::Cut", "RootCut"); root.Base = b; root.Tool = None
grp = doc.addObject("App::DocumentObjectGroup", "Variants")
v = doc.addObject("Part::Cut", "Variant"); v.Base = root; v.Tool = None; grp.addObject(v)
grp.Visibility = False; root.Visibility = True
doc.addObject("Part::Box", "Keep")
""")
        r = self.export(self.t / "usedbroken.obj")
        self.assertNotEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("RootCut", r.stderr)
        self.assertFalse((self.t / "usedbroken.obj").exists())

    def test_ifc_leaves_hidden_roots_out(self):
        self.build("hidden", """
a = doc.addObject("Part::Box", "Visible")
b = doc.addObject("Part::Box", "HiddenHelper"); b.Placement.Base = FreeCAD.Vector(8000, 0, 0); b.Visibility = False
""")
        r = self.export(self.t / "hidden.ifc")
        text = (self.t / "hidden.ifc").read_text()
        self.assertIn("'Visible'", text, r.stderr[-2000:])
        self.assertNotIn("HiddenHelper", text)

    def test_unsupported_output(self):
        r = self.export(self.t / "house.dwg")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
