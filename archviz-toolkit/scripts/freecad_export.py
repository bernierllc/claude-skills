"""Export a FreeCAD model to .obj (mesh, for blender_clay_depth.py) or .ifc (BIM).

freecadcmd passes extra arguments on as files to open, so paths come from the environment:

  ARCHVIZ_IN=house.FCStd ARCHVIZ_OUT=out/house.obj freecadcmd freecad_export.py

.obj exports every visible object that has a shape, walking down from the document's top-level
objects: a hidden group or App::Part hides everything in it, origin axes and planes are skipped, and
a PartDesign Body counts as one solid (FreeCAD hides the operands a feature consumes, so visible means
"the finished parts"). .ifc hands the visible root objects to FreeCAD's IFC
exporter, which walks site/building/storey groups itself. Any error exits 1, leaving an existing export as it was.
"""
import os
import shutil
import sys
import tempfile
import traceback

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
    hidden = hidden_members(doc)
    broken = [o.Label for o in doc.Objects if "Invalid" in o.State and o.Visibility and o.Name not in hidden]
    if broken:  # a failed recompute leaves the shape stale or empty: the export would not match the model
        fail(f"these visible objects fail to recompute; fix them in FreeCAD first: {', '.join(broken)}")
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


def hidden_members(doc):
    """Names of objects inside a hidden group or App::Part: they keep their own Visibility, but the export leaves them out."""
    out = set()

    def add(objs):
        for o in objs:
            if o.Name not in out:
                out.add(o.Name)
                if o.hasExtension("App::GroupExtension"):
                    add(o.Group)
    for o in doc.Objects:
        if o.hasExtension("App::GroupExtension") and not o.Visibility:
            add(o.Group)  # membership only: an object a hidden one merely uses stays in
    return out


def visible_shapes(objs, seen):
    """Each visible solid, surface or mesh once, top-down: a child's own Visibility stays True when its container is hidden."""
    import Part
    for o in objs:
        if (o.Name in seen or not o.Visibility or o.isDerivedFrom("App::Origin")
                or getattr(o, "IfcType", "") == "Space"):  # a room's volume would fill the interior solid
            continue
        seen.add(o.Name)
        if o.hasExtension("App::GroupExtension") and not o.isDerivedFrom("PartDesign::Body"):
            yield from visible_shapes(o.Group, seen)  # App::Part and groups: their Shape repeats the children's
        elif o.isDerivedFrom("Mesh::Feature"):
            if o.Mesh.CountFacets:
                yield o
        elif hasattr(o, "Shape") and Part.getShape(o).Faces:  # wires, sketches and points stay out
            yield o


def world_object(doc, o):
    """A copy of o's geometry placed in world coordinates, as a temporary object (the document is never saved)."""
    import Part
    if o.isDerivedFrom("Mesh::Feature"):
        mesh = o.Mesh.copy()
        mesh.Placement = o.getGlobalPlacement()
        w = doc.addObject("Mesh::Feature", o.Name)
        w.Mesh = mesh
    else:
        if hasattr(o, "getGlobalPlacement"):
            shape = o.Shape.copy()
            shape.Placement = o.getGlobalPlacement()
        else:  # App::Link: its shape carries the link's own placement; add the containers above it
            shape = Part.getShape(o)
            parent = o.getParentGeoFeatureGroup()
            if parent:
                shape.Placement = parent.getGlobalPlacement().multiply(shape.Placement)
        w = doc.addObject("Part::Feature", o.Name)
        w.Shape = shape
    w.Label = o.Label  # the OBJ's object names are the model's, so a saved scene stays readable
    return w


def export(doc, ext, staged, final):
    if ext == ".obj":
        import Mesh
        tops = [o for o in doc.Objects if not o.getParentGroup() and not o.getParentGeoFeatureGroup()]
        objs = list(visible_shapes(tops, set()))
        if not objs:
            fail("no visible objects with faces (wires, sketches and points do not export to OBJ)")
        # Mesh.export uses each object's own placement, which drops the App::Part containers above it
        Mesh.export([world_object(doc, o) for o in objs], staged)
    elif ext == ".ifc":
        try:
            from importers import exportIFC  # FreeCAD 1.0+
        except ImportError:
            import exportIFC  # FreeCAD 0.21
        roots = [o for o in doc.Objects if not o.InList and o.Visibility]  # hidden helpers and variants stay out
        exportIFC.export(roots, staged)
    if ext == ".obj" and os.path.isfile(staged) and not any(l.startswith("f ") for l in open(staged)):
        fail(f"export wrote no faces to {final}; the previous file is unchanged")
    if not os.path.isfile(staged) or not os.path.getsize(staged):
        fail(f"export wrote nothing to {final} (for IFC, check that IfcOpenShell is available in FreeCAD)")
    os.replace(staged, final)
    print(f"wrote {final}")


try:
    main()
except SystemExit:
    raise
except Exception as e:  # freecadcmd reports an uncaught error and still exits 0, which would read as success
    traceback.print_exc()
    fail(f"{type(e).__name__}: {e}")
