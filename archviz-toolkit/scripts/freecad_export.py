"""Export a FreeCAD model to .obj (mesh, for blender_clay_depth.py) or .ifc (BIM).

freecadcmd passes extra arguments on as files to open, so paths come from the environment:

  ARCHVIZ_IN=house.FCStd ARCHVIZ_OUT=out/house.obj freecadcmd freecad_export.py

.obj exports every visible object that has a shape (FreeCAD hides the operands a feature
consumes, so visible means "the finished parts"). .ifc hands the root objects to FreeCAD's IFC
exporter, which walks site/building/storey groups itself.
"""
import os
import sys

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
    # Export to a fresh sibling and replace only on success: exporters can return without writing
    # (IFC without IfcOpenShell), and a stale file at `out` would then pass as new.
    final, out = out, f"{out}.partial{ext}"
    if os.path.exists(out):
        os.remove(out)
    if ext == ".obj":
        import Mesh
        objs = [o for o in doc.Objects if o.Visibility and hasattr(o, "Shape") and not o.Shape.isNull()]
        if not objs:
            fail("no visible objects with a shape")
        Mesh.export(objs, out)
    elif ext == ".ifc":
        try:
            from importers import exportIFC  # FreeCAD 1.0+
        except ImportError:
            import exportIFC  # FreeCAD 0.21
        roots = [o for o in doc.Objects if not o.InList]
        exportIFC.export(roots, out)
    else:
        fail(f"unsupported output {ext}; use .obj or .ifc")
    if not os.path.isfile(out) or not os.path.getsize(out):
        fail(f"export wrote nothing to {final} (for IFC, check that IfcOpenShell is available in FreeCAD)")
    os.replace(out, final)
    print(f"wrote {final}")


main()
