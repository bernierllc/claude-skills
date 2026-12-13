"""Export a FreeCAD model to .obj (mesh, for blender_clay_depth.py) or .ifc (BIM).

freecadcmd passes extra arguments on as files to open, so paths come from the environment:

  ARCHVIZ_IN=house.FCStd ARCHVIZ_OUT=out/house.obj freecadcmd freecad_export.py

.obj exports every visible object that has a shape, walking down from the document's top-level
objects: a hidden group or App::Part hides everything in it, origin axes and planes are skipped, and
a PartDesign Body counts as one solid (FreeCAD hides the operands a feature consumes, so visible means
"the finished parts"). .ifc hands the root objects to FreeCAD's IFC
exporter, which walks site/building/storey groups itself.
"""
import os
import shutil
import sys
import tempfile

import FreeCAD


def fail(msg):
    print(f"freecad_export: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    src, out = os.environ.get("ARCHVIZ_IN"), os.environ.get("ARCHVIZ_OUT")
    if not src or not out:
        fail("set ARCHVIZ_IN (an .FCStd) and ARCHVIZ_OUT (.obj or .ifc)")
    if not os.path.isfile(src):
        fail(f"no such file: {src}")
    doc = FreeCAD.openDocument(os.path.abspath(src))
    doc.recompute()
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    ext = os.path.splitext(out)[1].lower()
    if ext not in (".obj", ".ifc"):
        fail(f"unsupported output {ext}; use .obj or .ifc")
    # Export into a private directory beside the target and replace only on success: exporters can
    # return without writing (IFC without IfcOpenShell), and a stale file would then pass as new.
    tmp = tempfile.mkdtemp(prefix=".freecad_export-", dir=os.path.dirname(out))
    try:
        export(doc, ext, os.path.join(tmp, os.path.basename(out)), out)
    finally:
        shutil.rmtree(tmp)


def visible_shapes(objs, seen):
    """Each visible shape once, top-down: a child's own Visibility flag stays True when its container is hidden."""
    for o in objs:
        if o.Name in seen or not o.Visibility or o.isDerivedFrom("App::Origin"):
            continue
        seen.add(o.Name)
        if o.hasExtension("App::GroupExtension") and not o.isDerivedFrom("PartDesign::Body"):
            yield from visible_shapes(o.Group, seen)  # App::Part and groups: their Shape repeats the children's
        elif hasattr(o, "Shape") and not o.Shape.isNull() and o.Shape.Faces:  # a mesh needs faces: wires, sketches, points stay out
            yield o


def export(doc, ext, staged, final):
    if ext == ".obj":
        import Mesh
        tops = [o for o in doc.Objects if not o.getParentGroup() and not o.getParentGeoFeatureGroup()]
        objs = list(visible_shapes(tops, set()))
        if not objs:
            fail("no visible objects with faces (wires, sketches and points do not export to OBJ)")
        world = []  # Mesh.export uses each object's own placement, which drops the App::Part containers above it
        for o in objs:
            shape = o.Shape.copy()
            shape.Placement = o.getGlobalPlacement()
            world.append(doc.addObject("Part::Feature", "archviz_world"))  # never saved: the document is not written
            world[-1].Shape = shape
        Mesh.export(world, staged)
    elif ext == ".ifc":
        try:
            from importers import exportIFC  # FreeCAD 1.0+
        except ImportError:
            import exportIFC  # FreeCAD 0.21
        roots = [o for o in doc.Objects if not o.InList]
        exportIFC.export(roots, staged)
    if ext == ".obj" and os.path.isfile(staged) and not any(l.startswith("f ") for l in open(staged)):
        fail(f"export wrote no faces to {final}; the previous file is unchanged")
    if not os.path.isfile(staged) or not os.path.getsize(staged):
        fail(f"export wrote nothing to {final} (for IFC, check that IfcOpenShell is available in FreeCAD)")
    os.replace(staged, final)
    print(f"wrote {final}")


main()
