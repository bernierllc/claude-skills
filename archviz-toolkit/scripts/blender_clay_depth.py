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
from array import array
import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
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
        bpy.ops.wm.open_mainfile(filepath=str(path))
        for o in [o for o in bpy.data.objects if o.type in {"CAMERA", "LIGHT"}]:
            bpy.data.objects.remove(o, do_unlink=True)
        return
    clear_scene()
    if ext == ".ifc":
        if not hasattr(bpy.ops, "bim") or not hasattr(bpy.ops.bim, "load_project"):
            fail("loading .ifc needs the Bonsai extension: "
                 "blender --online-mode -c extension install --sync --enable bonsai")
        bpy.ops.bim.load_project(filepath=str(path))
        return
    if ext not in MODEL_IMPORTERS:
        fail(f"unsupported model type {ext}; use .ifc, .blend, {', '.join(MODEL_IMPORTERS)}")
    MODEL_IMPORTERS[ext](str(path), AXES[up], scale)


def signed_area(pts):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2


def build_massing(spec):
    """Extrude the footprint to storeys * floor_height and recess each opening into its wall."""
    clear_scene()
    pts = [tuple(map(float, p)) for p in spec["footprint"]]
    if len(pts) < 3:
        fail("footprint needs at least 3 points")
    fh, storeys = float(spec.get("floor_height", 3.0)), int(spec.get("storeys", 1))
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
    for i, op in enumerate(spec.get("openings", [])):
        w = int(op["wall"])
        if not 0 <= w < n:
            fail(f"opening {i}: wall {w} not in 0..{n - 1}")
        p0, p1 = Vector(pts[w]), Vector(pts[(w + 1) % n])
        u = (p1 - p0).normalized()
        width, oh, off = float(op["width"]), float(op["height"]), float(op["offset"])
        storey, sill = int(op.get("storey", 0)), float(op.get("sill", 0.0))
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
    obj.location = loc
    obj.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()
    if cam.get("type", "PERSP").upper() == "ORTHO":
        data.type, data.ortho_scale = "ORTHO", float(cam.get("ortho_scale", 20))
    else:
        data.lens = float(cam.get("lens_mm", 35))
    data.shift_x, data.shift_y = float(cam.get("shift_x", 0)), float(cam.get("shift_y", 0))
    data.clip_end = 10000
    scene = bpy.context.scene
    scene.camera = obj
    scene.render.resolution_x, scene.render.resolution_y = cam.get("resolution", [1920, 1080])
    scene.render.resolution_percentage = 100
    # A loaded .blend can carry a render region or pixel aspect that would change the framing camera.json records.
    scene.render.use_border, scene.render.use_crop_to_border = False, False
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
    scene.render.dither_intensity = 0  # dither noise would shift depth values and fake geometry in an empty frame
    # A loaded .blend keeps its own output format; the passes are documented as 8-bit RGB PNGs.
    img = scene.render.image_settings
    img.file_format, img.color_mode, img.color_depth = "PNG", "RGB", "8"
    return obj


def depth_range(cam_obj):
    scene = bpy.context.scene
    pts = [world_to_camera_view(scene, cam_obj, o.matrix_world @ Vector(c))
           for o in scene.objects if o.type == "MESH" and o.visible_get() and not o.hide_render for c in o.bound_box]
    front = [p for p in pts if p.z > 0]
    if not front:
        fail("no geometry in front of the camera; check camera location and target")
    # Prefer corners inside the frame; a mesh that spans the frame can have every corner outside it.
    framed = [p for p in front if 0 <= p.x <= 1 and 0 <= p.y <= 1] or front
    ds = [p.z for p in framed]
    near, far = min(ds), max(ds)
    pad = (far - near) * 0.02 or 0.1
    return max(near - pad, 0.0), far + pad


def set_view_transform(scene, names):
    for name in names:
        try:
            scene.view_settings.view_transform = name
            return
        except TypeError:
            continue


def render_clay(scene, path):
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light, sh.color_type, sh.single_color = "STUDIO", "SINGLE", (0.8, 0.8, 0.8)
    sh.show_shadows, sh.show_cavity = True, True
    scene.render.film_transparent = False
    if scene.world is None:
        scene.world = bpy.data.worlds.new("world")
    scene.world.color = (1, 1, 1)
    set_view_transform(scene, ["Standard"])
    scene.view_layers[0].material_override = None
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def render_depth(scene, cam_obj, path):
    near, far = depth_range(cam_obj)
    mat = bpy.data.materials.new("depth")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    camdata, maprange = nt.nodes.new("ShaderNodeCameraData"), nt.nodes.new("ShaderNodeMapRange")
    emit, out = nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeOutputMaterial")
    maprange.inputs["From Min"].default_value, maprange.inputs["From Max"].default_value = near, far
    maprange.inputs["To Min"].default_value, maprange.inputs["To Max"].default_value = 1.0, 0.0
    nt.links.new(camdata.outputs["View Z Depth"], maprange.inputs["Value"])
    nt.links.new(maprange.outputs["Result"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    scene.view_layers[0].material_override = mat
    scene.world.color = (0, 0, 0)
    if scene.world.use_nodes and scene.world.node_tree:
        bg = scene.world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Color"].default_value = (0, 0, 0, 1)
    scene.render.engine = "CYCLES"
    scene.cycles.device, scene.cycles.samples = "CPU", 4
    scene.cycles.use_denoising = False
    set_view_transform(scene, ["Raw", "Standard"])
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    scene.view_layers[0].material_override = None
    img = bpy.data.images.load(str(path), check_existing=False)
    px = array("f", [0.0]) * len(img.pixels)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    if max(px[0::4]) < 2 / 255:
        fail("depth pass is empty: no rendered geometry in the frame; check camera target and object visibility")
    return near, far


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="blender_clay_depth.py")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--massing", type=Path, help="JSON massing spec")
    src.add_argument("--model", type=Path, help="existing model file")
    ap.add_argument("--camera", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--up", choices=["Y", "Z"], default="Y",
                    help="up axis of an .obj/.stl (default Y; FreeCAD, Revit and most CAD write Z)")
    ap.add_argument("--scale", type=float, default=1.0, help="unit scale for .obj/.stl (0.001 for millimetres)")
    ap.add_argument("--save", type=Path, help="also save the scene as .blend")
    a = ap.parse_args(argv)
    for p in (a.massing or a.model, a.camera):
        if not p.is_file():
            fail(f"no such file: {p}")
    cam = json.loads(a.camera.read_text())
    if a.massing:
        build_massing(json.loads(a.massing.read_text()))
    else:
        load_model(a.model, a.up, a.scale)
    scene = bpy.context.scene
    cam_obj = add_camera(cam)
    a.out.mkdir(parents=True, exist_ok=True)
    out = a.out.resolve()
    render_clay(scene, out / "clay.png")
    near, far = render_depth(scene, cam_obj, out / "depth.png")
    (out / "camera.json").write_text(json.dumps(dict(cam, depth_near=round(near, 3), depth_far=round(far, 3),
                                                       blender=bpy.app.version_string), indent=2) + "\n")
    if a.save:
        bpy.ops.wm.save_as_mainfile(filepath=str(a.save.resolve()))
    print(f"wrote {out / 'clay.png'}, {out / 'depth.png'}, {out / 'camera.json'}")


main()
