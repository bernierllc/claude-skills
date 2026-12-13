---
name: archviz-toolkit
description: Use when producing AI renderings of buildings from architectural drawings (plans, elevations, sections, sketches, 3D models) and mood boards, as the Architectural Visualization Specialist agent does. Scripts that clean drawings into linework and control edge maps, build quick massing and render clay and depth passes from a fixed camera in Blender (IFC through Bonsai), convert FreeCAD models, overlay a render on its reference to catch moved or invented openings, and optionally call the Gemini image API (Nano Banana) with the user's own key, writing a handover record per image.
version: 1.0.0
author: Bernier LLC
---

# Archviz toolkit

The mechanical half of architectural visualization. The judgment (pipeline choice, prompts, the
material schedule, approving geometry) belongs to the **Architectural Visualization Specialist**
agent in bernierllc/agency-agents (`design/design-architectural-visualization.md`). The agent checks
for this skill and asks for `aec install skill archviz-toolkit` when it is missing.

Resolve the skill folder once per session: `d` is the folder holding the `SKILL.md` you loaded, so the instructions and the scripts are one copy. When your harness shows that file's path, replace the first four lines below with `d=` and that folder, quoted, even if another install exists. Only when it does not, those lines find the aec install (a project install wins over the global one):

```bash
d="$HOME/.claude/skills/archviz-toolkit"   # global install
if top="$(git rev-parse --show-toplevel 2>/dev/null)" && [ -f "$top/.claude/skills/archviz-toolkit/SKILL.md" ]; then
  d="$top/.claude/skills/archviz-toolkit"   # project install
fi
printf 'd=%q; S="$d/scripts"\n' "$d"   # prints a shell-escaped assignment
```

A harness may run each call in a fresh shell, so start every later call that uses `$d` or `$S` with the line this printed. Never rerun the discovery lines: the printed line keeps the copy you chose.

| Agent step | Script | Needs |
|---|---|---|
| 2. Prepare the drawings | `prep_drawing.py` | `uv` |
| Plan only, or a 3D model exists: clay render and depth pass from the final camera | `blender_clay_depth.py` | Blender (+ Bonsai for `.ifc`) |
| Model is in FreeCAD | `freecad_export.py`, then `blender_clay_depth.py` | FreeCAD, Blender |
| 4/5. Geometry check after every pass | `overlay_check.py` | `uv` |
| Generation with a reference-image model, if the user wants it | `gemini_render.py` | user's `GEMINI_API_KEY` |

`uv run` installs Pillow for the two image scripts on first use; nothing else to set up for them.

## 1. Prepare a drawing

```bash
uv run "$S/prep_drawing.py" elevation.png work/linework.png \
  --crop 120,80,2400,1500 --mask 1900,1300,2400,1500 --edges work/edges.png
```

- `--crop` keeps one view; `--mask` (repeatable, source coordinates) blanks title blocks, dimension strings and legends the model would otherwise render as objects.
- `work/linework.png` is black lines on white: the reference image, and the input to a control model's own Canny or lineart preprocessor. `work/edges.png` is a thresholded edge map, white on black, for a quick look; condition a control pipeline on its own preprocessor's output, not on this file.
- Inputs are 8-bit PNG, JPEG, TIFF, BMP, GIF, WebP or PPM; 16-bit, float and other formats are refused (here and in `overlay_check.py`): export the drawing as an 8-bit PNG or JPEG. Images are read upright as viewers show them (EXIF rotation applied), so `--crop` and `--mask` coordinates are as you see the image. A `--crop` running outside the image is refused with the image's size. Scans over Pillow's limit (about 179 megapixels) are refused: downscale to 300 dpi. The source, the linework and `--edges` must be different files.
- A drawing with light lines on a dark background (a CAD model-space export) needs `--invert`; without it the linework comes out white on black. Transparent margins stay white either way.
- Raise `--threshold` (default 200) for faint pencil scans; lower it when hatching survives as grey mush.
- `--despeckle N` removes every dark mark thinner than N px, rounded up to odd, and that includes thin lines. The window is square, so a sloped line (a roof pitch) goes when its width is under about 1.4 x N: keep N below the thinnest line width divided by 1.5, and open the linework afterwards.

## 2. Clay render and depth pass (Blender)

Same camera for every pass: this is what makes the overlay check and control conditioning valid.

```bash
blender -b --python-exit-code 1 -P "$S/blender_clay_depth.py" -- \
  --massing work/massing.json --camera work/camera.json --out work/cam1 --save work/scene.blend
# or an existing model:
#   --model building.ifc                         (needs Bonsai)
#   --model building.blend | .glb | .gltf | .fbx
#   --model building.obj --up Z --scale 0.001    (FreeCAD/CAD OBJ or STL: Z up, millimetres)
```

Writes `clay.png` (grey clay on white, studio light, shadows and cavity), `depth.png` (white near, black far,
linear between the nearest and farthest surface the render shows, with a 2% margin so the farthest surface stays above the black background; a view with under a millimetre of relief is all white), and `camera.json` (the camera used, plus the depth
range and Blender version). The three are written together: a failed run, including a failed `--save`, leaves the previous ones in `--out` as they were. `--save` (a `.blend` path) keeps the scene so the user can adjust it in Blender.

**Massing spec** (from a plan, when no 3D model exists). Metres; footprint points in plan order;
wall `i` runs from point `i` to point `i+1`; `offset` is measured along the wall from its start point;
`storey` is 0-based; `sill` is above that storey's floor. Each opening must fit inside its wall and its storey (`sill + height <= floor_height`); the script fails otherwise, so model a double-height opening as one opening per storey.

```json
{
  "floor_height": 3.0,
  "storeys": 3,
  "footprint": [[0, 0], [12, 0], [12, 8], [0, 8]],
  "opening_recess": 0.25,
  "openings": [
    {"wall": 0, "storey": 0, "offset": 5.0, "sill": 0.0, "width": 1.2, "height": 2.3},
    {"wall": 0, "storey": 1, "offset": 1.5, "sill": 0.9, "width": 1.8, "height": 1.5}
  ]
}
```

Flat roofs only in this version. Heights the drawings don't give are assumptions: write them in the
handover (agent rule 6).

**Camera** (Blender world coordinates, metres, Z up):

```json
{"location": [22, -18, 1.6], "target": [6, 4, 1.6], "lens_mm": 28, "shift_y": 0.15, "resolution": [1920, 1080]}
```

Keep `location` and `target` at the same height and use `shift_y` to frame the building: that keeps
verticals vertical (two-point perspective). `"type": "ORTHO"` with `ortho_scale` gives a straight-on
elevation view. The script fails when the render shows no geometry (camera facing away, model outside the frame or hidden from render).

A georeferenced `.ifc` (coordinates far from the origin) is moved near the origin by Bonsai on import, and turned when its site or building is rotated, so a camera in the IFC's own coordinates sees nothing; the script prints the offset. Add `"ifc_coordinates": true` to give `location` and `target` in the IFC's coordinates (metres): the script converts them with Bonsai's own transform. `camera.json` then records the Blender values used, the originals as `ifc_location` and `ifc_target`, and Bonsai's `ifc_offset_m` and `ifc_x_axis`. The key applies to `--model` `.ifc` only.

From a `.blend`, both passes show the geometry the first render-enabled view layer sends to the camera, at the saved frame: excluded, render-hidden, holdout, shadow-catcher, indirect-only and camera-invisible objects stay out. The passes are about shape, so:

- Materials are ignored: a transparent or alpha-masked object renders solid. Hide it from render to leave it out.
- A holdout is left out, not cut through what stands behind it.
- Drivers that read properties of the saved scene, and members of an instanced collection hidden from the camera, are not followed; the render may then differ from the saved scene's own.
- Background scenes are refused; link their collections into the main scene.
- A unit scale other than 1 is refused: camera and depth are in metres, read as Blender units.
- Cycles distance culling (Simplify) is not applied: Workbench cannot follow it, so both passes show the culled objects.
- Clay (Workbench) and depth (Cycles) sample pixels separately, so geometry thinner than a pixel can show in one pass and not the other. The empty-frame check uses the depth pass.

Install: `brew install --cask blender` (or blender.org). Bonsai, for IFC:
`blender --online-mode -c extension install --sync --enable bonsai`.

## 3. FreeCAD models

```bash
ARCHVIZ_IN=house.FCStd ARCHVIZ_OUT=work/house.obj freecadcmd "$S/freecad_export.py"   # then --up Z --scale 0.001
ARCHVIZ_IN=house.FCStd ARCHVIZ_OUT=work/house.ifc freecadcmd "$S/freecad_export.py"   # then --model house.ifc (Bonsai)
```

Prefer `.ifc` when the model uses the BIM workbench (walls, windows, storeys survive); `.obj` for plain
Part geometry. OBJ exports every visible object with a shape, once; objects inside a hidden group or App::Part stay out, as do origin axes and planes; OBJ carries solids, surfaces and meshes (imported STL or scans), App::Link copies included; wires, sketches, points and Arch spaces (room volumes) are skipped, a visible object that fails to recompute stops the export (a hidden one is skipped with the rest), and a model with no faces fails without touching an existing export; each lands where its containers place it. `freecadcmd` treats extra arguments as
files to open, so paths go in the environment. On macOS it is
`/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd`. Install: `brew install --cask freecad`.

## 4. Geometry check after every pass

```bash
uv run "$S/overlay_check.py" work/cam1/clay.png renders/pass2.png work/check2
```

- Reference is the approved clay render (or drawing linework) **from the same camera**; the render is resized to match.
- `diff.png`: red = in the reference, missing from the render (lost or moved opening); cyan = only in the render (invented element, or texture); black = match.
- The numbers only flag gross drift. One missing window on a nine-opening facade moved `reference coverage` from 1.000 to 0.983 in this skill's tests, so no threshold catches a single opening: **open `diff.png` and walk the agent's preserve list** before approving a pass. Photoreal texture lowers `render precision`, so read cyan in the image too.
- `--min-coverage` exits 1 below a value, for gross failures in a scripted loop (wrong camera, lost storey).

## 5. Gemini image API (optional, the user's key, paid)

Offer it; never assume it. Offer when the job fits the reference-image route (concept or client mood
images, small drift acceptable) and the user wants the agent to generate rather than paste prompts into
Gemini themselves. Say that each call spends their Gemini quota, and that they set their own key:
`export GEMINI_API_KEY=...` in their shell (https://aistudio.google.com/apikey). Never ask for the key in
chat, never write it to a file the repo tracks, never put it in a handover. For exact-fidelity work, say
that a control-conditioned pipeline holds geometry better and the API is for concept passes.

```bash
python3 "$S/gemini_render.py" renders/pass1.png \
  --image "work/cam1/clay.png=clay render from the final camera: keep its geometry, camera and framing exactly" \
  --image "elevation.png=front elevation: confirm window and door positions and sizes" \
  --image "moods/timber.jpg=mood reference: materials and palette only, not its building" \
  --prompt-file prompts/pass1.txt --aspect 16:9 --size 2K
```

- `--image PATH=ROLE`, in order: the script writes `Image N: ROLE.` lines ahead of the prompt, so no reference reaches the model unlabeled (agent rule 4). Up to 14 images.
- Edit passes: pass the previous output as Image 1 with a role like "the previous pass: change only what the prompt says", and write to a new output path: the script never overwrites, so an existing output or record is refused before the call.
- `--dry-run` prints the request with image data elided: no key, no spend. Use it to show the user what will be sent.
- Default model `gemini-nano-banana-3` via the Interactions API (`Api-Revision: 2026-05-20`), checked 2026-12-13. Models change: confirm on the docs page before promising a feature, and pass `--model` to use another.
- Exit 2: no key set, or a key with any whitespace or control character, a trailing newline included (the key is never printed). Exit 1: anything else, with one line saying why: an existing output, an unreadable or empty prompt, an input that is not PNG, JPEG or WebP (judged by its bytes), an HTTP or network error, or no image returned (the API's error or status, the model's text and the interaction id are printed). The API refuses oversized requests with an HTTP error; downscale large scans before sending them.

## 6. Handover record

`gemini_render.py` writes `<output>.json` beside each image: model, API revision, the full labeled
prompt, each reference image's path, role and sha256, settings and the interaction id. For other
pipelines (ControlNet, Flux) write the same fields by hand, plus seed, control type and weight. Hand
over the images, these records, `camera.json`, the massing spec or model, and the assumptions list.

## Verify the skill

```bash
uv run --with pillow python -B -m unittest discover -s "$d/tests" -v
```

Blender, Bonsai and FreeCAD tests skip when those are not installed; CI runs the rest.

## Not in this version

- Pitched roofs, balconies and setbacks in the massing spec (model them in Blender, FreeCAD or SketchUp and pass `--model`).
- ControlNet/Flux runners: those run in the user's ComfyUI or diffusers setup, conditioned on `depth.png` or on `linework.png` through the control model's own preprocessor.
- Multi-turn Gemini sessions (`previous_interaction_id`); each call is one request with labeled images.
