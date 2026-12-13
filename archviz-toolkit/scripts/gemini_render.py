#!/usr/bin/env python3
"""Generate or edit a rendering with a Gemini image model (Nano Banana family). Stdlib only.

Every reference image carries a role, and the script writes "Image N: <role>" lines ahead of
your prompt, so no reference reaches the model unlabeled. Next to the output it writes a JSON
record (model, API revision, full prompt, each image's role and sha256, settings) for the handover.

Paid API: each call spends the user's Gemini quota. Run only with the user's own key in
GEMINI_API_KEY and after they agreed to use the API for this job.

  GEMINI_API_KEY=... python3 gemini_render.py out/pass1.png \
      --image "out/clay.png=clay render from the final camera: keep its geometry, camera and framing exactly" \
      --image "moods/timber.jpg=mood reference: materials and palette only, not its building" \
      --prompt-file prompts/pass1.txt --aspect 16:9 --size 2K

Checked against https://aistudio.google.com/docs/image-generation (Interactions API) on 2026-12-13.
"""
import argparse
import base64
import binascii
import hashlib
import http.client
import json
import os
import signal
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"
DEFAULT_MODEL = "gemini-nano-banana-3"
MAX_IMAGES = 14


def image_arg(text):
    splits = [i for i, c in enumerate(text) if c == "="]
    i = next((i for i in splits if Path(text[:i]).is_file()), splits[0] if splits else -1)
    path, sep, role = text[:i], "=" if i >= 0 else "", text[i + 1:] if i >= 0 else ""
    if not sep or not role.strip():
        raise argparse.ArgumentTypeError("expected PATH=ROLE, for example 'elev.png=front elevation: follow its geometry'")
    return Path(path), role.strip()


def sniff(data):
    """The image type the bytes are, whatever the file is named; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def build_request(model, images, prompt, aspect=None, size=None):
    """Return (body, labeled_prompt). images is [(path, role, data)]; data is the bytes to send."""
    labels = "\n".join(f"Image {i}: {role}." for i, (_, role, _) in enumerate(images, 1))
    text = f"{labels}\n\n{prompt}" if labels else prompt
    inputs = []
    for path, _, data in images:
        mime = sniff(data)
        if not mime:
            raise ValueError(f"{path}: use PNG, JPEG or WebP")
        inputs.append({"type": "image", "mime_type": mime, "data": base64.b64encode(data).decode()})
    inputs.append({"type": "text", "text": text})
    fmt = {"type": "image", "mime_type": "image/png"}
    if aspect:
        fmt["aspect_ratio"] = aspect
    if size:
        fmt["image_size"] = size
    return {"model": model, "input": inputs, "response_format": fmt}, text


def last_image(resp):
    """Base64 data of the last image the model returned, or None."""
    found = None
    for step in resp.get("steps", []):
        if step.get("type") != "model_output":
            continue
        for block in step.get("content", []):
            if block.get("type") == "image":
                found = block.get("data")
    return found


def model_text(resp):
    return " ".join(b.get("text", "") for s in resp.get("steps", []) if s.get("type") == "model_output"
                    for b in s.get("content", []) if b.get("type") == "text")


def no_image_reason(resp):
    """Why a response carried no image: the API's error or status, the model's text, and the interaction id."""
    parts = [f"interaction {resp.get('id')}"] if resp.get("id") else []
    err = resp.get("error")
    if err:
        parts.append(f"error: {err.get('message', err) if isinstance(err, dict) else err}")
    if resp.get("status"):
        parts.append(f"status: {resp['status']}")
    parts.append(f"model said: {model_text(resp)[:1000] or '(nothing)'}")
    return "; ".join(str(p) for p in parts)


def call(body, key, timeout=300):
    req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(), method="POST", headers={
        "x-goog-api-key": key, "Content-Type": "application/json", "Api-Revision": API_REVISION})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path, help="output PNG; the record goes beside it as <out>.json")
    ap.add_argument("--image", type=image_arg, action="append", default=[], metavar="PATH=ROLE",
                    help="reference image and its role, in order; repeatable")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--prompt")
    g.add_argument("--prompt-file", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"default {DEFAULT_MODEL}; confirm in the docs before relying on it")
    ap.add_argument("--aspect", help="for example 16:9, 4:3, 1:1")
    ap.add_argument("--size", help="for example 1K, 2K, 4K (model-dependent)")
    ap.add_argument("--dry-run", action="store_true", help="print the request (image data elided) and exit; no key, no spend")
    a = ap.parse_args(argv)

    if len(a.image) > MAX_IMAGES:
        print(f"gemini_render: {len(a.image)} images; the API takes at most {MAX_IMAGES}", file=sys.stderr)
        return 1
    for path, _ in a.image:
        if not path.is_file():
            print(f"gemini_render: no such file: {path}", file=sys.stderr)
            return 1
    record = Path(f"{a.out}.json")
    # Never overwrite: each pass and its record are new files (this also keeps inputs and old passes safe).
    if any(os.path.lexists(p) for p in (a.out, record)):
        print(f"gemini_render: {a.out} or {record} already exists; write each pass to a new path", file=sys.stderr)
        return 1
    try:
        prompt = a.prompt if a.prompt is not None else a.prompt_file.read_text()
    except (OSError, UnicodeDecodeError) as e:
        print(f"gemini_render: cannot read --prompt-file {a.prompt_file} ({e})", file=sys.stderr)
        return 1
    if not prompt.strip():
        print("gemini_render: the prompt is empty", file=sys.stderr)
        return 1
    # Read each image once: the bytes sent and the bytes hashed for the record are the same bytes.
    images = [(p, r, p.read_bytes()) for p, r in a.image]
    try:
        body, text = build_request(a.model, images, prompt, a.aspect, a.size)
    except ValueError as e:
        print(f"gemini_render: {e}", file=sys.stderr)
        return 1
    hashes = [hashlib.sha256(data).hexdigest() for _, _, data in images]

    if a.dry_run:
        shown = dict(body, input=[dict(i, data=f"<{len(i['data'])} base64 chars>") if i["type"] == "image" else i for i in body["input"]])
        print(json.dumps(shown, indent=2))
        return 0

    key = os.environ.get("GEMINI_API_KEY", "")
    if key and not (key.isascii() and key.isprintable() and not any(c.isspace() for c in key)):
        print("gemini_render: GEMINI_API_KEY has spaces or control characters; ask the user to set it again "
              "with only the key. Do not print or echo it.", file=sys.stderr)
        return 2
    if not key:
        print("gemini_render: GEMINI_API_KEY is not set. Tell the user to run "
              "`export GEMINI_API_KEY=...` in their own shell with their key from https://aistudio.google.com/apikey. "
              "Do not ask for the key in chat or write it to a file.", file=sys.stderr)
        return 2
    # Reserve both files before the paid call: an unusable path fails here, and a run racing for the same name
    # gets this error instead of pairing its image with our record.
    # The open handles are what get written, so permissions cannot change between reservation and write.
    out_fh = rec_fh = None
    rc = 1
    # A cancel is held while a file is created but not yet tracked, and during cleanup; otherwise it unwinds
    # through the cleanup below.
    pending = []
    hold = lambda *_: pending.append(143)  # noqa: E731
    prev = signal.signal(signal.SIGTERM, hold)
    try:
        try:
            a.out.parent.mkdir(parents=True, exist_ok=True)
            out_fh = open(a.out, "xb")
            rec_fh = open(record, "x")
        except OSError as e:
            print(f"gemini_render: cannot create {a.out} and {record} as new files ({e}); write each pass to a new path", file=sys.stderr)
            return 1
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        if pending:
            sys.exit(143)
        rc = publish(a, body, key, hashes, text, out_fh, rec_fh)
    finally:
        signal.signal(signal.SIGTERM, hold)
        for path, fh in ((a.out, out_fh), (record, rec_fh)):
            if fh:
                fh.close()
                if rc:  # leave no empty or half-written pair behind; only files this run created
                    path.unlink(missing_ok=True)
        signal.signal(signal.SIGTERM, prev)
        if pending:
            sys.exit(143)
    return rc


def publish(a, body, key, hashes, text, out_fh, rec_fh):
    """Call the API and write the image and its record into the reserved files; return the exit code."""
    try:
        resp = call(body, key)
    except urllib.error.HTTPError as e:
        with e:
            try:
                why = " ".join(e.read().decode(errors="replace").split())[:2000]  # one line, however the JSON is indented
            except (OSError, http.client.HTTPException) as body_err:  # the error body itself was cut off
                why = f"(body unreadable: {type(body_err).__name__})"
        print(f"gemini_render: HTTP {e.code}: {why}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"gemini_render: request failed: {e.reason}", file=sys.stderr)
        return 1
    except TimeoutError:
        print("gemini_render: timed out waiting for the response", file=sys.stderr)
        return 1
    except (OSError, ValueError, http.client.HTTPException) as e:  # connection reset mid-read, or a body that is not JSON
        print(f"gemini_render: the response could not be read ({type(e).__name__})", file=sys.stderr)
        return 1
    if not isinstance(resp, dict):
        print("gemini_render: the response is not a JSON object", file=sys.stderr)
        return 1

    data = last_image(resp)
    if not data:
        print(f"gemini_render: no image in the response; {no_image_reason(resp)}", file=sys.stderr)
        return 1
    try:
        png = base64.b64decode(data, validate=True)
    except binascii.Error as e:
        print(f"gemini_render: response image is not valid base64 ({e}); interaction {resp.get('id')}", file=sys.stderr)
        return 1
    if not sniff(png):
        print(f"gemini_render: the response image is not PNG, JPEG or WebP; interaction {resp.get('id')}", file=sys.stderr)
        return 1
    meta = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "output": str(a.out), "model": a.model, "api_revision": API_REVISION, "endpoint": ENDPOINT,
        "aspect": a.aspect, "size": a.size, "interaction_id": resp.get("id"),
        "images": [{"index": i, "path": str(p), "role": r, "sha256": h}
                   for i, ((p, r), h) in enumerate(zip(a.image, hashes), 1)],
        "prompt": text,
    }
    try:
        out_fh.write(png)
        rec_fh.write(json.dumps(meta, indent=2) + "\n")
        out_fh.flush()
        rec_fh.flush()
    except OSError as e:
        print(f"gemini_render: could not write {a.out} and its record ({e}); interaction {resp.get('id')}", file=sys.stderr)
        return 1
    print(f"wrote {a.out} and {a.out}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
