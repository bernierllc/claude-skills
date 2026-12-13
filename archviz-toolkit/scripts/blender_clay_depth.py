"""Clay render and depth pass from one fixed camera, for geometry passes and control conditioning.

Run inside Blender (headless):

  blender -b --python-exit-code 1 -P blender_clay_depth.py -- \
      --massing spec.json | --model building.ifc|.blend|.obj|.glb|.gltf|.fbx|.stl \
      --camera camera.json --out out/ [--save out/scene.blend]

Writes out/clay.png (grey clay, studio light, shadows), out/depth.png (white = near, black = far,
linear between the nearest and farthest geometry), and out/camera.json (the camera actually used).
.ifc needs the Bonsai extension enabled in Blender. See SKILL.md for the spec and camera formats.
"""
import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np  # bundled with Blender
from mathutils import Vector

# OBJ and STL carry no axis or unit, so --up and --scale apply to them; glTF and FBX record their own.
MODEL_IMPORTERS = {
    ".obj": lambda p, ax, sc: bpy.ops.wm.obj_import(filepath=p, global_scale=sc, **ax),
    ".stl": lambda p, ax, sc: bpy.ops.wm.stl_import(filepath=p, global_scale=sc, **ax),
    ".glb": lambda p, ax, sc: bpy.ops.import_scene.gltf(filepath=p),
    ".gltf": lambda p, ax, sc: bpy.ops.import_scene.gltf(filepath=p),
    ".fbx": lambda p, ax, sc: bpy.ops.import_scene.fbx(filepath=p),
}
AXES = {"Y": {"forward_axis": "NEGATIVE_Z", "up_axis": "Y"}, "Z": {"forward_axis": "Y", "up_axis": "Z"}}


def fail(msg):
    print(f"blender_clay_depth: {msg}", file=sys.stderr)
    sys.exit(1)


def clear_scene():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)


def load_model(path, up="Y", scale=1.0):
    ext = path.suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))  # its cameras and lights stay: constraints and drivers may use them
        units = bpy.context.scene.unit_settings.scale_length
        if abs(units - 1.0) > 1e-9:  # the camera file and depth range are metres, read as Blender units
            fail(f"unit scale {units:g} is not supported; set Scene Properties > Units > Unit Scale to 1, "
                 "or export to .obj or .stl and pass --scale")
        return
    clear_scene()
    if ext == ".ifc":
        if not hasattr(bpy.ops, "bim") or not hasattr(bpy.ops.bim, "load_project"):
            fail("loading .ifc needs the Bonsai extension: "
                 "blender --online-mode -c extension install --sync --enable bonsai")
        bpy.ops.bim.load_project(filepath=str(path))
        return ifc_offset()
    if ext not in MODEL_IMPORTERS:
        fail(f"unsupported model type {ext}; use .ifc, .blend, {', '.join(MODEL_IMPORTERS)}")
    MODEL_IMPORTERS[ext](str(path), AXES[up], scale)


def ifc_offset():
    """Metres Bonsai subtracted from a georeferenced IFC's coordinates (its false origin), or None."""
    g = getattr(bpy.context.scene, "BIMGeoreferenceProperties", None)
    if not g or not g.has_blender_offset:
        return None
    import ifcopenshell.util.unit
    from bonsai.bim.ifc import IfcStore
    m = ifcopenshell.util.unit.calculate_unit_scale(IfcStore.get_file())  # metres per project unit
    off = [round(v * m, 4) for v in (float(g.blender_offset_x), float(g.blender_offset_y), float(g.blender_offset_z))]
    axis = [float(g.blender_x_axis_abscissa), float(g.blender_x_axis_ordinate)]
    print(f"blender_clay_depth: Bonsai moved this georeferenced IFC by -{off} m"
          f"{f' and turned it to x axis {axis}' if axis != [1.0, 0.0] else ''}; to give the camera in IFC "
          'coordinates, add "ifc_coordinates": true to the camera JSON')
    return {"ifc_offset_m": off, "ifc_x_axis": axis}


def ifc_camera(cam, loaded):
    """The camera with location and target moved from IFC coordinates (metres) into the frame Bonsai loaded the model in."""
    cam = {k: v for k, v in cam.items() if k != "ifc_coordinates"}  # consumed: camera.json holds Blender coordinates
    if not loaded:
        return cam  # no false origin: IFC and Blender coordinates agree
    from ifcopenshell.util.geolocation import enh2xyz  # the transform Bonsai applies on import
    to = lambda p: [float(v) for v in enh2xyz(*map(float, p), *loaded["ifc_offset_m"], *loaded["ifc_x_axis"])]  # noqa: E731
    return dict(cam, ifc_location=cam["location"], ifc_target=cam["target"],
                location=to(cam["location"]), target=to(cam["target"]))


def signed_area(pts):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2


def whole(v, what):
    if isinstance(v, bool) or not float(v).is_integer():
        fail(f"{what} must be a whole number, not {v!r}")
    return int(v)


def build_massing(spec):
    """Extrude the footprint to storeys * floor_height and recess each opening into its wall."""
    clear_scene()
    pts = [tuple(map(float, p)) for p in spec["footprint"]]
    if len(pts) < 3:
        fail("footprint needs at least 3 points")
    fh, storeys = float(spec.get("floor_height", 3.0)), whole(spec.get("storeys", 1), "storeys")
    if fh <= 0 or storeys < 1:
        fail("floor_height must be positive and storeys at least 1")
    height = fh * storeys
    mesh = bpy.data.meshes.new("massing")
    n = len(pts)
    verts = [(x, y, 0.0) for x, y in pts] + [(x, y, height) for x, y in pts]
    faces = [list(range(n))[::-1], list(range(n, 2 * n))] + [[i, (i + 1) % n, (i + 1) % n + n, i + n] for i in range(n)]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    body = bpy.data.objects.new("massing", mesh)
    bpy.context.collection.objects.link(body)
    if signed_area(pts) < 0:  # clockwise footprint: flip faces so normals point out
        bpy.context.view_layer.objects.active = body
        body.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.flip_normals()
        bpy.ops.object.mode_set(mode="OBJECT")
    # shortcut: flat roofs only; pitched roofs need a roof field and ridge geometry, add when a brief needs one.
    recess = float(spec.get("opening_recess", 0.25))
    if recess <= 0:  # a zero-depth cutter removes nothing: every opening would vanish without an error
        fail("opening_recess must be positive (metres the openings are set into the wall)")
    for i, op in enumerate(spec.get("openings", [])):
        w = whole(op["wall"], f"opening {i}: wall")
        if not 0 <= w < n:
            fail(f"opening {i}: wall {w} not in 0..{n - 1}")
        p0, p1 = Vector(pts[w]), Vector(pts[(w + 1) % n])
        u = (p1 - p0).normalized()
        width, oh, off = float(op["width"]), float(op["height"]), float(op["offset"])
        storey, sill = whole(op.get("storey", 0), f"opening {i}: storey"), float(op.get("sill", 0.0))
        # A bad value would put the cutter in open air: no error, just a missing opening.
        if width <= 0 or oh <= 0:
            fail(f"opening {i}: width and height must be positive")
        if off < 0 or off + width > (p1 - p0).length + 1e-6:
            fail(f"opening {i}: offset {off} + width {width} is outside wall {w} (length {(p1 - p0).length:g})")
        if not 0 <= storey < storeys:
            fail(f"opening {i}: storey {storey} not in 0..{storeys - 1}")
        if sill < 0 or sill + oh > fh + 1e-6:
            fail(f"opening {i}: sill {sill} + height {oh} does not fit the {fh:g} m floor")
        c2 = p0 + u * (off + width / 2)
        z = storey * fh + sill + oh / 2
        # Centred on the wall line, recess * 2 deep: cuts `recess` into the solid, the rest is in air.
        bpy.ops.mesh.primitive_cube_add(size=1, location=(c2.x, c2.y, z))
        cutter = bpy.context.active_object
        cutter.scale = (width, recess * 2, oh)
        cutter.rotation_euler = (0, 0, math.atan2(u.y, u.x))
        mod = body.modifiers.new(f"opening{i}", "BOOLEAN")
        mod.operation, mod.object, mod.solver = "DIFFERENCE", cutter, "EXACT"
        bpy.context.view_layer.objects.active = body
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.data.objects.remove(cutter, do_unlink=True)


def add_camera(cam):
    data = bpy.data.cameras.new("camera")
    obj = bpy.data.objects.new("camera", data)
    bpy.context.collection.objects.link(obj)
    loc, target = Vector(cam["location"]), Vector(cam["target"])
    if (target - loc).length < 1e-6:
        fail("camera target is the same point as its location; it needs a direction to look in")
    kind = str(cam.get("type", "PERSP")).upper()
    if kind not in ("PERSP", "ORTHO"):
        fail(f"camera type {cam['type']!r} is not supported; use PERSP or ORTHO")
    obj.location = loc
    obj.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()
    if kind == "ORTHO":
        data.type, data.ortho_scale = "ORTHO", float(cam.get("ortho_scale", 20))
    else:
        data.lens = float(cam.get("lens_mm", 35))
    data.shift_x, data.shift_y = float(cam.get("shift_x", 0)), float(cam.get("shift_y", 0))
    data.clip_end = 10000
    scene = bpy.context.scene
    scene.camera = obj
    scene.render.resolution_x, scene.render.resolution_y = cam.get("resolution", [1920, 1080])
    scene.render.resolution_percentage = 100
    # What Blender actually uses: it clamps values (lens_mm below 1 renders at 1).
    f = float  # Blender's own values, unrounded, so replaying camera.json reproduces the camera exactly
    used = {"type": data.type, "shift_x": f(data.shift_x), "shift_y": f(data.shift_y),
            "resolution": [scene.render.resolution_x, scene.render.resolution_y]}
    if data.type == "ORTHO":
        used["ortho_scale"] = f(data.ortho_scale)
    else:
        used["lens_mm"] = f(data.lens)
    return used


def camera_visible(view_layer, layer_collection=None, seen=None):
    """Geometry the view layer renders to the camera, found by datablock identity, not name.

    Walks collections that are not excluded or render-hidden; holdout and indirect-only come from Blender's
    own resolution for the layer, so an object in two collections gets the flag the renderer gives it.
    Cameras and lights stay out: the script sets its own camera and lighting.
    """
    seen = [] if seen is None else seen
    lc = layer_collection or view_layer.layer_collection
    if lc.exclude or lc.collection.hide_render:
        return seen
    for o in lc.collection.objects:
        if (o.type not in {"CAMERA", "LIGHT", "LIGHT_PROBE"} and not o.hide_render and o.visible_camera
                and not o.is_holdout and not o.is_shadow_catcher and not o.holdout_get(view_layer=view_layer)
                and not o.indirect_only_get(view_layer=view_layer) and not any(o == x for x in seen)):
            seen.append(o)
    for child in lc.children:
        camera_visible(view_layer, child, seen)
    return seen


def own_scene(src):
    """Render in a new scene this script owns, holding the source's camera-visible geometry but none of its settings.

    A loaded .blend's render, output, colour-management, world (fog, volumes) and compositing settings
    stay in its own scene, so they cannot change the passes. Rounds of patching individual settings
    kept missing one; owning the scene removes the class.
    """
    if src.background_set:
        fail(f"background scene {src.background_set.name!r} is not supported; link its collections into {src.name!r}")
    layer = next((v for v in src.view_layers if v.use), None)
    if layer is None:
        fail(f"scene {src.name!r} has no view layer enabled for rendering")
    objs = camera_visible(layer)
    dst = bpy.data.scenes.new("archviz")
    for o in objs:
        dst.collection.objects.link(o)
    bpy.context.window.scene = dst
    # Scene settings that change evaluated geometry (time, modifier levels) follow the source.
    for name in ("frame_map_old", "frame_map_new", "fps", "fps_base", "use_simplify", "simplify_subdivision_render"):
        setattr(dst.render, name, getattr(src.render, name))
    dst.frame_set(src.frame_current, subframe=src.frame_subframe)  # animated models render as saved
    dst.world = bpy.data.worlds.new("archviz")  # fresh world: the source's fog and volumes stay behind
    control_output(dst)
    return dst


def control_output(scene):
    """Pin every setting whose new-scene default would change framing or pixel values."""
    r = scene.render
    r.use_border, r.use_crop_to_border = False, False
    r.pixel_aspect_x = r.pixel_aspect_y = 1.0
    r.dither_intensity = 0
    r.use_multiview = False  # stereo would write clay_L.png/clay_R.png instead of the documented files
    r.use_compositing = r.use_sequencer = False
    r.use_single_layer = True
    r.image_settings.color_management = "FOLLOW_SCENE"
    vs = scene.view_settings
    vs.exposure, vs.gamma, vs.use_curve_mapping = 0.0, 1.0, False
    set_view_transform(scene, ["Standard"])
    vs.look = "None"


def set_view_transform(scene, names):
    for name in names:
        try:
            scene.view_settings.view_transform = name
            return
        except TypeError:
            continue


def render_clay(scene, path):
    img = scene.render.image_settings
    img.file_format, img.color_mode, img.color_depth = "PNG", "RGB", "8"
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light, sh.color_type, sh.single_color = "STUDIO", "SINGLE", (0.8, 0.8, 0.8)
    sh.show_shadows, sh.show_cavity = True, True
    scene.render.film_transparent = False
    if scene.world is None:
        scene.world = bpy.data.worlds.new("world")
    scene.world.color = (1, 1, 1)
    bpy.context.view_layer.material_override = None
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def render_depth(scene, path):
    """Render camera-space distance (metres) to a float EXR, then map the rendered range into an 8-bit PNG.

    Range and coverage come from the render itself, so occluded, hidden or off-frame geometry and the
    saved world shading cannot change them.
    """
    mat = bpy.data.materials.new("depth")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    camdata, emit, out = (nt.nodes.new(t) for t in ("ShaderNodeCameraData", "ShaderNodeEmission", "ShaderNodeOutputMaterial"))
    nt.links.new(camdata.outputs["View Z Depth"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    layer = bpy.context.view_layer
    layer.material_override = mat
    scene.render.film_transparent = True  # coverage is alpha, not brightness
    scene.render.engine = "CYCLES"
    c = scene.cycles
    c.device, c.samples, c.use_denoising = "CPU", 4, False
    c.sample_clamp_direct = c.sample_clamp_indirect = 0.0
    img = scene.render.image_settings
    img.file_format, img.color_mode, img.color_depth, img.exr_codec = "OPEN_EXR", "RGBA", "32", "ZIP"  # lossless
    with tempfile.TemporaryDirectory() as tmp:
        scene.render.filepath = str(Path(tmp) / "depth.exr")
        bpy.ops.render.render(write_still=True)
        exr = bpy.data.images.load(scene.render.filepath, check_existing=False)
        w, h = exr.size
        px = np.empty(w * h * 4, dtype=np.float32)
        exr.pixels.foreach_get(px)
        bpy.data.images.remove(exr)
    # Leave the scene as the clay pass set it, so --save keeps an editable scene, not the depth setup.
    layer.material_override = None
    bpy.data.materials.remove(mat)
    scene.render.film_transparent = False
    scene.render.engine = "BLENDER_WORKBENCH"
    img.file_format, img.color_mode, img.color_depth = "PNG", "RGB", "8"
    px = px.reshape(h, w, 4)
    alpha = px[..., 3]
    hit = alpha > 0  # any coverage: a wall thinner than half a pixel still shows in clay
    if not hit.any():
        fail("depth pass is empty: no rendered geometry in the frame; check camera location, target and object visibility "
             "(for a georeferenced IFC, see the offset note above)")
    z = px[..., 0] / np.where(hit, alpha, 1.0)  # Blender stores premultiplied colour; edge pixels are partly background
    near, far = float(z[hit].min()), float(z[hit].max())
    span = far - near
    pad = max(span * 0.02, 1e-4)  # 2% keeps the farthest surface above the black background
    near, far = max(near - pad, 0.0), far + pad
    flat = span < 1e-3  # under a millimetre is float noise on a surface square to the camera: one depth, white
    d = np.where(hit, 1.0 if flat else (far - z) / (far - near), 0.0)
    png = bpy.data.images.new("depth_png", w, h, alpha=False)
    png.colorspace_settings.name = "Non-Color"  # store the values as-is, no display transform
    png.pixels.foreach_set(np.dstack([d, d, d, np.ones_like(d)]).astype(np.float32).ravel())
    png.filepath_raw, png.file_format = str(path), "PNG"
    png.save()
    bpy.data.images.remove(png)
    return near, far


def publish(stage, out, names):
    """Move the staged files into out together; if one move fails, put the previous files back."""
    kept, placed = [], []
    try:
        for n in names:
            if os.path.lexists(out / n):  # files only: main refused directories before rendering
                os.replace(out / n, stage / f"previous-{n}")
                kept.append(n)
        for n in names:
            os.replace(stage / n, out / n)
            placed.append(n)
    except OSError as e:
        for n in placed:
            os.unlink(out / n)
        for n in kept:
            os.replace(stage / f"previous-{n}", out / n)
        fail(f"cannot write the outputs into {out} ({e}); the previous ones are unchanged")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="blender_clay_depth.py")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--massing", type=Path, help="JSON massing spec")
    src.add_argument("--model", type=Path, help="existing model file")
    ap.add_argument("--camera", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--up", choices=["Y", "Z"],
                    help="up axis of an .obj/.stl (default Y; FreeCAD, Revit and most CAD write Z)")
    ap.add_argument("--scale", type=float, help="unit scale for .obj/.stl (0.001 for millimetres)")
    ap.add_argument("--save", type=Path, help="also save the scene as .blend")
    a = ap.parse_args(argv)
    for p in (a.massing or a.model, a.camera):
        if not p.is_file():
            fail(f"no such file: {p}")
    cam = json.loads(a.camera.read_text())
    if cam.get("ifc_coordinates") and not (a.model and a.model.suffix.lower() == ".ifc"):
        fail('"ifc_coordinates" applies to a --model .ifc only')
    loaded = None
    if a.massing:
        build_massing(json.loads(a.massing.read_text()))
    else:
        if a.model.suffix.lower() not in (".obj", ".stl") and (a.up is not None or a.scale is not None):
            fail(f"--up and --scale apply to .obj and .stl only; {a.model.suffix} records its own axes and units")
        if a.save and a.save.resolve().exists() and os.path.samefile(a.save.resolve(), a.model):  # resolve: "new/../m.blend" is m.blend once new exists
            fail("--save would overwrite the source model; save to another path")
        if a.scale is not None and not a.scale > 0:  # also refuses nan
            fail(f"--scale must be positive, not {a.scale:g}")
        loaded = load_model(a.model, a.up or "Y", 1.0 if a.scale is None else a.scale)
    scene = own_scene(bpy.context.scene)
    if cam.get("ifc_coordinates"):
        cam = ifc_camera(cam, loaded)
    cam = dict(cam, **add_camera(cam), **(loaded or {}))
    a.out.mkdir(parents=True, exist_ok=True)
    out = a.out.resolve()
    names = ("clay.png", "depth.png", "camera.json")
    for n in names:
        if (out / n).is_dir():
            fail(f"{out / n} is a directory; remove it or choose another --out")
    save = a.save and a.save.resolve()  # through any symlink: the file Blender will actually write
    if save and save.suffix.lower() != ".blend":  # so it can never be one of the outputs
        fail(f"--save {a.save} must be a .blend path other than the outputs")
    # Render into a private directory and publish the three together, so a failed rerun cannot leave
    # a new clay.png beside the previous camera's depth.png and camera.json.
    stage = Path(tempfile.mkdtemp(prefix=".archviz-", dir=out))
    try:
        render_clay(scene, stage / "clay.png")
        near, far = render_depth(scene, stage / "depth.png")
        (stage / "camera.json").write_text(json.dumps(dict(cam, depth_near=round(near, 4), depth_far=round(far, 4),
                                                             blender=bpy.app.version_string), indent=2) + "\n")
        scene.render.filepath = str(out / "clay.png")  # what --save keeps
        if save:  # before publishing, so a failed save leaves the previous outputs too
            save.parent.mkdir(parents=True, exist_ok=True)
            bpy.ops.wm.save_as_mainfile(filepath=str(save))
        publish(stage, out, names)
    finally:
        shutil.rmtree(stage, ignore_errors=True)  # best-effort: only staging copies and replaced old outputs remain
    print(f"wrote {out / 'clay.png'}, {out / 'depth.png'}, {out / 'camera.json'}")


main()
