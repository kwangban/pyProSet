# -*- coding: utf-8 -*-
"""Create one parameter-bound filled region (with a label) per key plan area.

Run inside the family editor with the view you want to draw in active.

Workflow
--------
1. Guard: must be a family document; active view must be a 2D view.
2. Collect every Yes/No *instance* family parameter.
3. Checklist: user confirms which parameters are key plan areas
   (names starting with a PREFIXES word are pre-checked).
4. Compare against existing filled regions:
   - a region bound to a selected parameter -> that parameter is done
   - an unbound region in the active view  -> delete candidate (user confirms)
5. Pick the solid filled region type and the text type.
6. Place the new regions in a block LEFT of the existing view content.
7. One transaction: delete confirmed elements, then for each parameter
   create region -> bind its Visible property -> add a centered label.
8. Print a report.

All non-Revit logic (labels, natural sort, reconciliation, layout math) is in
lib/key_plan_utils.py and covered by tests/test_key_plan_utils.py.
See docs/KeyPlanAreaRegions_design.md for the full design.
"""

__title__ = "Area\nRegions"
__doc__ = ("Create a 2 9/16\" x 1/4\" solid filled region for every Yes/No "
           "instance parameter, bind its visibility to that parameter, and "
           "label it with the area name.")

from System.Collections.Generic import List
from pyrevit import DB, forms, script

import key_plan_utils as kpu  # lib/

# ---------------------------------------------------------------------------
# CONFIGURE
# ---------------------------------------------------------------------------
REGION_WIDTH_IN  = 2.5625   # 2 9/16"
REGION_HEIGHT_IN = 0.25     # 1/4"
GAP_IN           = 0.125    # space between neighbouring regions
CLEARANCE_IN     = 0.5      # space between the block and existing content
ROWS_PER_COLUMN  = 14       # regions per column before wrapping left-to-right
PREFIXES         = kpu.DEFAULT_PREFIXES   # ("AREA", "SECTOR", "ZONE", "KP", "KEY PLAN")
SOLID_TYPE_NAME  = "Key Plan Solid"       # used only if no solid type exists
# ---------------------------------------------------------------------------

W         = REGION_WIDTH_IN / 12.0    # Revit internal units are feet
H         = REGION_HEIGHT_IN / 12.0
GAP       = GAP_IN / 12.0
CLEARANCE = CLEARANCE_IN / 12.0

doc    = __revit__.ActiveUIDocument.Document  # noqa: F821
output = script.get_output()

# ---------------------------------------------------------------------------
# 1. Guards
# ---------------------------------------------------------------------------
if not doc.IsFamilyDocument:
    forms.alert("Open a family (.rfa) in the family editor first.",
                exitscript=True)

view = doc.ActiveView
if (view is None or view.IsTemplate
        or isinstance(view, (DB.View3D, DB.ViewSchedule))):
    forms.alert("Activate a 2D view (plan, elevation or annotation view).\n"
                "Filled regions cannot be created in 3D views or schedules.",
                exitscript=True)

fm = doc.FamilyManager


# ---------------------------------------------------------------------------
# View-plane helpers (u = screen right, v = screen up; see key_plan_utils)
# ---------------------------------------------------------------------------
def _tuple(xyz):
    return (xyz.X, xyz.Y, xyz.Z)


RIGHT = _tuple(view.RightDirection)
UP    = _tuple(view.UpDirection)


def _view_depth():
    """Distance of the view's drawing plane along ViewDirection."""
    normal = view.ViewDirection
    try:
        if view.SketchPlane is not None:
            return view.SketchPlane.GetPlane().Origin.DotProduct(normal)
    except Exception:
        pass
    try:
        return view.Origin.DotProduct(normal)
    except Exception:
        return 0.0


DEPTH = _view_depth()


def to_xyz(u, v):
    """Convert view-plane (u, v) back to a model XYZ on the view's plane."""
    return (view.RightDirection.Multiply(u)
            .Add(view.UpDirection.Multiply(v))
            .Add(view.ViewDirection.Multiply(DEPTH)))


def to_uv(xyz):
    return kpu.project_to_view(_tuple(xyz), RIGHT, UP)


def bbox_corners_uv(bb):
    """All 8 corners of a BoundingBoxXYZ, projected to (u, v)."""
    tf = bb.Transform
    pts = []
    for x in (bb.Min.X, bb.Max.X):
        for y in (bb.Min.Y, bb.Max.Y):
            for z in (bb.Min.Z, bb.Max.Z):
                pts.append(to_uv(tf.OfPoint(DB.XYZ(x, y, z))))
    return pts


def element_name(elem):
    try:
        return elem.Name
    except Exception:
        return DB.Element.Name.GetValue(elem)


# ---------------------------------------------------------------------------
# 2. Collect Yes/No instance parameters
# ---------------------------------------------------------------------------
def _is_yes_no(fp):
    try:
        return fp.Definition.GetDataType() == DB.SpecTypeId.Boolean.YesNo
    except Exception:
        return False


yes_no_params = {}   # name -> FamilyParameter
for fp in fm.GetParameters():
    if fp.IsInstance and _is_yes_no(fp):
        yes_no_params[fp.Definition.Name] = fp

if not yes_no_params:
    forms.alert("This family has no Yes/No instance parameters.",
                exitscript=True)

# ---------------------------------------------------------------------------
# 3. Checklist: which parameters are key plan areas?
# ---------------------------------------------------------------------------
class _ParamRow(forms.TemplateListItem):
    """Checklist row displayed as 'AREA A.1  ->  A.1'."""
    @property
    def name(self):
        return u"{0}   →   {1}".format(self.item["name"], self.item["label"])


entries = kpu.build_param_entries(list(yes_no_params.keys()), PREFIXES)
rows = [_ParamRow(e, checked=e["checked"]) for e in entries]

picked = forms.SelectFromList.show(
    rows,
    title="Key plan areas: confirm parameters (parameter -> label)",
    multiselect=True,
    button_name="Create Regions",
    width=600,
)
if not picked:
    script.exit()

picked = sorted(picked, key=lambda e: kpu.natural_sort_key(e["label"]))
selected_names = [e["name"] for e in picked]
label_of = dict((e["name"], e["label"]) for e in picked)

# ---------------------------------------------------------------------------
# 4. Reconcile against existing filled regions
# ---------------------------------------------------------------------------
bindings = []
for fr in DB.FilteredElementCollector(doc).OfClass(DB.FilledRegion):
    vis = fr.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM)
    assoc = fm.GetAssociatedFamilyParameter(vis) if vis is not None else None
    bound_name = assoc.Definition.Name if assoc is not None else None
    # Bound regions count wherever they are; unbound ones only in this view.
    if bound_name is None and fr.OwnerViewId != view.Id:
        continue
    bindings.append((fr.Id, bound_name))

plan = kpu.plan_regions(selected_names, bindings)

# Labels sitting inside unbound regions are deleted along with them.
label_ids = []
if plan.unbound:
    rects = []
    for rid in plan.unbound:
        bb = doc.GetElement(rid).get_BoundingBox(view)
        if bb is not None:
            rects.append(kpu.merge_bounds(bbox_corners_uv(bb)))
    for note in DB.FilteredElementCollector(doc, view.Id).OfClass(DB.TextNote):
        uv = to_uv(note.Coord)
        if any(kpu.point_in_rect(uv, r) for r in rects):
            label_ids.append(note.Id)

if not plan.to_create and not plan.unbound:
    forms.alert("Every selected parameter already has a bound filled region.\n"
                "Nothing to do.", exitscript=True)

delete_ids = []
deletion_declined = False
if plan.unbound:
    ok = forms.alert(
        "Delete {0} unbound filled region(s) and {1} label(s) in this view?\n\n"
        "Choose No if any of them are part of the key plan drawing; they "
        "will be kept and the new regions placed around them."
        .format(len(plan.unbound), len(label_ids)),
        title="Unbound filled regions",
        yes=True, no=True,
    )
    if ok:
        delete_ids = list(plan.unbound) + label_ids
    else:
        deletion_declined = True

if not plan.to_create and not delete_ids:
    forms.alert("Nothing to do.", exitscript=True)

# ---------------------------------------------------------------------------
# 5. Resolve element types
# ---------------------------------------------------------------------------
solid_pattern_id = None
for fpe in DB.FilteredElementCollector(doc).OfClass(DB.FillPatternElement):
    if fpe.GetFillPattern().IsSolidFill:
        solid_pattern_id = fpe.Id
        break

region_types = list(DB.FilteredElementCollector(doc).OfClass(DB.FilledRegionType))
region_type = None
for rt in region_types:
    pat = doc.GetElement(rt.ForegroundPatternId)
    if pat is not None and pat.GetFillPattern().IsSolidFill:
        region_type = rt
        break

if plan.to_create and region_type is None and (
        solid_pattern_id is None or not region_types):
    forms.alert("No solid filled region type exists and one could not be "
                "made (no filled region type or solid fill pattern to start "
                "from).", exitscript=True)

delete_set = set(delete_ids)
text_type_id = None
if plan.to_create:
    existing_types = [n.GetTypeId()
                      for n in DB.FilteredElementCollector(doc).OfClass(DB.TextNote)
                      if n.Id not in delete_set]
    ranked = kpu.rank_by_frequency(existing_types)
    if len(ranked) == 1:
        text_type_id = ranked[0]
    elif len(ranked) > 1:
        by_name = {}
        choices = []
        for tid in ranked:          # most common first
            name = element_name(doc.GetElement(tid))
            by_name[name] = tid
            choices.append(name)
        choice = forms.ask_for_one_item(
            choices, default=choices[0],
            prompt="Existing text notes use several types. "
                   "Which one should the labels use?",
            title="Label text type")
        if choice is None:
            script.exit()
        text_type_id = by_name[choice]
    else:
        text_type_id = doc.GetDefaultElementTypeId(DB.ElementTypeGroup.TextNoteType)
        if text_type_id == DB.ElementId.InvalidElementId:
            forms.alert("No text type found in this family.", exitscript=True)

# ---------------------------------------------------------------------------
# 6. Placement: block left of existing content
# ---------------------------------------------------------------------------
content_pts = []
for el in (DB.FilteredElementCollector(doc, view.Id)
           .WhereElementIsNotElementType()):
    if el.Id in delete_set or el.Category is None:
        continue
    # Reference planes and levels extend far past the drawing; skip them.
    if isinstance(el, (DB.ReferencePlane, DB.DatumPlane, DB.SketchPlane)):
        continue
    bb = el.get_BoundingBox(view)
    if bb is not None:
        content_pts.extend(bbox_corners_uv(bb))

content_bounds = kpu.merge_bounds(content_pts)
slots = kpu.compute_slots(len(plan.to_create), content_bounds,
                          W, H, GAP, CLEARANCE, ROWS_PER_COLUMN)


def rect_loop(slot):
    """Closed rectangle as a CurveLoop: the input FilledRegion.Create needs."""
    corners = [to_xyz(slot["left"], slot["bottom"]),
               to_xyz(slot["right"], slot["bottom"]),
               to_xyz(slot["right"], slot["top"]),
               to_xyz(slot["left"], slot["top"])]
    loop = DB.CurveLoop()
    for i in range(4):
        loop.Append(DB.Line.CreateBound(corners[i], corners[(i + 1) % 4]))
    return loop


def make_solid_region_type():
    """Duplicate any filled region type and give it a solid foreground."""
    base = region_types[0]
    name = SOLID_TYPE_NAME
    existing = set(element_name(rt) for rt in region_types)
    n = 2
    while name in existing:
        name = "{0} {1}".format(SOLID_TYPE_NAME, n)
        n += 1
    new_type = doc.GetElement(base.Duplicate(name).Id)
    new_type.ForegroundPatternId = solid_pattern_id
    return new_type


# ---------------------------------------------------------------------------
# 7. Create, bind and label (one transaction = one Ctrl+Z)
# ---------------------------------------------------------------------------
created = []   # (param name, label)
failed = []    # (param name, error)

t = DB.Transaction(doc, "Create Key Plan Area Regions")
t.Start()
try:
    if delete_ids:
        doc.Delete(List[DB.ElementId](delete_ids))

    if plan.to_create and region_type is None:
        region_type = make_solid_region_type()

    for name, slot in zip(plan.to_create, slots):
        # Sub-transaction: a failure part-way through one area (e.g. region
        # created but binding failed) is undone without losing the others.
        st = DB.SubTransaction(doc)
        st.Start()
        try:
            loops = List[DB.CurveLoop]()
            loops.Add(rect_loop(slot))
            region = DB.FilledRegion.Create(doc, region_type.Id, view.Id, loops)

            vis = region.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM)
            fm.AssociateElementParameterToFamilyParameter(vis, yes_no_params[name])

            opts = DB.TextNoteOptions(text_type_id)
            opts.HorizontalAlignment = DB.HorizontalTextAlignment.Center
            opts.VerticalAlignment = DB.VerticalTextAlignment.Middle
            center = to_xyz(slot["center"][0], slot["center"][1])
            DB.TextNote.Create(doc, view.Id, center, label_of[name], opts)

            st.Commit()
            created.append((name, label_of[name]))
        except Exception as ex:
            st.RollBack()
            failed.append((name, str(ex)))

    t.Commit()
except Exception as ex:
    if t.HasStarted() and not t.HasEnded():
        t.RollBack()
    forms.alert("No changes were made:\n{0}".format(str(ex)), exitscript=True)

# ---------------------------------------------------------------------------
# 8. Report
# ---------------------------------------------------------------------------
output.print_md("## Key Plan Area Regions")
output.print_md("**Created:** {0} | **Skipped (already bound):** {1} | "
                "**Failed:** {2}".format(len(created), len(plan.done), len(failed)))

if created:
    output.print_table([[n, l] for n, l in created],
                       columns=["Parameter", "Label"], title="Created")
if plan.done:
    output.print_table([[n, label_of[n]] for n in plan.done],
                       columns=["Parameter", "Label"],
                       title="Skipped: already has a bound region")
if delete_ids:
    output.print_md("**Deleted:** {0} unbound region(s), {1} label(s).".format(
        len(plan.unbound), len(label_ids)))
elif deletion_declined:
    output.print_md("**Kept:** {0} unbound region(s) (deletion declined).".format(
        len(plan.unbound)))
if plan.duplicates:
    output.print_table(
        [[n, len(ids)] for n, ids in sorted(plan.duplicates.items())],
        columns=["Parameter", "Bound regions"],
        title="Warning: parameters bound to more than one region (left as-is)")
if failed:
    output.print_table([[n, e] for n, e in failed],
                       columns=["Parameter", "Error"], title="Failed")
