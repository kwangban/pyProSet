# KeyPlanAreaRegions — Design Document

## Purpose

`create_area_regions` is a pyRevit pushbutton in the **pyProSet** extension's
`key_plan` panel. A key plan family uses one **Yes/No instance parameter per
area** (`AREA A`, `AREA B`, …) to switch that area's hatch on or off in each
project. Drawing a filled region for every area and binding its visibility by
hand is slow when a project has dozens of areas. This button does it in one
click:

- one **2 9/16" × 1/4" filled region** of the **Keyplan Area** type per area parameter
- each region's **Visible** property bound to exactly one parameter (1:1)
- a **text note** with the area name centered in each region (always visible)

The regions are raw material. Once they exist, move and reshape them into the
actual key plan areas.

---

## UX Workflow

1. Open the key plan family (`.rfa`) in the family editor and activate the 2D
   view to draw in.
2. Click **Area Regions** on the pyProSet tab, `key_plan` panel.
3. **Checklist**: every Yes/No instance parameter is listed as
   `parameter → label` (e.g. `AREA A.1 → A.1`), in natural-sort order.
   Parameters whose names start with a known prefix (`AREA`, `SECTOR`, `ZONE`,
   `KP`, `KEY PLAN`) start checked. Everything else is listed unchecked.
   Check or uncheck as needed, then click **Create Regions**.
4. **Delete prompt** (only if needed): if the active view contains filled
   regions that are not bound to any parameter, a Yes/No dialog asks whether to
   delete them (and any text notes sitting inside them).
5. **Filled region type prompt** (only if needed): if the family has no filled
   region type named **Keyplan Area**, pick which of its filled region types
   the regions use. Cancel stops with no changes.
6. **Text type prompt** (only if needed): if existing text notes use more than
   one type, pick which one the labels use.
7. The regions are created in a block to the **left** of the existing view
   content, and a report is printed.
8. A single **Ctrl+Z** undoes everything.

Re-running is safe: parameters that already have a bound region are skipped,
so only newly added parameters get regions.

### Example

The family has 56 `AREA …` parameters, 6 regions already bound to 6 of them,
and 2 stray unbound regions.

| Step | Result |
|---|---|
| Checklist | all 56 checked → confirm |
| Delete prompt | "Delete 2 unbound filled region(s)…" → Yes |
| Create | 50 regions in 4 columns (14 rows each), labels `G`, `H`, … |
| End state | 56 regions, each bound to exactly one parameter |

---

## Configuration

`# CONFIGURE` block at the top of `script.py`:

| Constant | Default | Meaning |
|---|---|---|
| `REGION_WIDTH_IN` | `2.5625` | Region width, inches (2 9/16") |
| `REGION_HEIGHT_IN` | `0.25` | Region height, inches (1/4") |
| `GAP_IN` | `0.125` | Space between neighbouring regions |
| `CLEARANCE_IN` | `0.5` | Space between the block and existing content |
| `ROWS_PER_COLUMN` | `14` | Rows before wrapping to the next column |
| `PREFIXES` | `AREA, SECTOR, ZONE, KP, KEY PLAN` | Words stripped from labels and used to pre-check rows |
| `REGION_TYPE_NAME` | `Keyplan Area` | Filled region type to use; the user picks one if it is missing |

Inches are converted to feet (`/ 12`) because the Revit API works in feet.
Family views are drawn at full size (1:1), so these are the printed sizes for
annotation families.

---

## Code Layout

| File | Contents |
|---|---|
| `lib/key_plan_utils.py` | Pure Python: labels, natural sort, reconciliation, layout math |
| `pyProSet.tab/key_plan.panel/create_area_regions.pushbutton/script.py` | Revit glue: collectors, dialogs, transaction |
| `tests/test_key_plan_utils.py` | pytest suite for every `lib/` function |

---

## Algorithm

### 1. Guards
- `doc.IsFamilyDocument` must be **True**.
- The active view must not be a `View3D`, a `ViewSchedule` or a view template,
  because filled regions only exist in 2D views.

### 2. Collect parameters
```python
fp.IsInstance and fp.Definition.GetDataType() == DB.SpecTypeId.Boolean.YesNo
```
`GetDataType()` / `SpecTypeId` exist in every supported version (Revit
2022–2027), so there is no version branch. The older `ParameterType` API was
removed in 2023 and is not used.

### 3. Labels and natural sort (`derive_label`, `natural_sort_key`)

**Label**: strip the first matching prefix word (case-insensitive) plus any
separators after it (space, `_`, `-`, `:`, `.`):

```
^(?:KEY PLAN|SECTOR|AREA|ZONE|KP)(?:[\s_\-:.]+|(?=\d))
```

A prefix counts only when it is followed by a separator or a digit:

| Parameter | Label | Pre-checked? |
|---|---|---|
| `AREA A.1` | `A.1` | yes |
| `Sector_3` | `3` | yes |
| `ZONE-B` | `B` | yes |
| `AREA1` | `1` | yes |
| `A` | `A` | no (no prefix) |
| `AREAS` | `AREAS` | no (prefix is part of a longer word) |
| `AREA` | `AREA` | no (nothing after the prefix, full name kept) |

**Natural sort**: the label is split into runs of digits and runs of letters.
Digit runs compare as numbers. Letter runs compare by **length first**, then
alphabetically. This gives:

```
A, B, … Z, AA, AB, …        (Z before AA)
A, A.1, A.2, … A.10         (numeric, not text, order)
```

Each run is encoded as a 3-tuple, `(0, number, "")` or `(1, length, TEXT)`,
so Python never compares an `int` to a `str`.

### 4. Reconcile with existing regions (`plan_regions`)

For every `FilledRegion` in the document:

```python
vis   = fr.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM)
assoc = fm.GetAssociatedFamilyParameter(vis)   # FamilyParameter or None
```

| Region state | Action |
|---|---|
| Bound to a selected parameter | Parameter is **done** and skipped |
| Bound to a selected parameter that has 2+ regions | Done, plus a **warning** in the report; nothing is changed |
| Bound to a parameter that was not selected | **Kept**, untouched |
| Unbound and in the active view | **Delete candidate** |
| Unbound and in another view | Ignored |

Text notes whose insertion point (`TextNote.Coord`) falls inside an unbound
region's bounding box are added to the delete list, so no stray labels remain.

**Delete prompt**: deleting is the default action, but it always asks first,
because a key plan drawing may legitimately contain unbound regions (such as
a building outline hatch). Choosing **No** keeps them, and they are treated as
existing content for placement.

### 5. Element types
- **Filled region type**: the `FilledRegionType` named `REGION_TYPE_NAME`
  (**Keyplan Area**), found with `find_name()`. The match ignores case and
  leading/trailing spaces. The type is used as it is; its fill pattern and
  color are not changed.
  - Not found: `forms.ask_for_one_item` lists the family's filled region types
    (sorted by name) and the user picks one. Cancel stops with no changes.
  - No filled region types at all: alert and stop.
  - The report names the type used and notes when the user picked it.
- **Text type**: `rank_by_frequency` over the type IDs of the existing text
  notes.
  - One type: use it.
  - Several types: ask the user, with the most common listed first.
  - None: use `doc.GetDefaultElementTypeId(ElementTypeGroup.TextNoteType)`.

### 6. Placement (`compute_slots`)

All placement math is in a 2D view-plane system, so "left" always means
screen-left, whatever the view's orientation:

```
u = point · view.RightDirection     (screen right = +u)
v = point · view.UpDirection        (screen up    = +v)
```

1. **Content bounds**: the union of `get_BoundingBox(view)` for every element
   in the view (all 8 corners projected to u/v). Skipped: reference planes,
   levels (`DatumPlane`), sketch planes, elements without a category, and
   elements about to be deleted. Reference planes and levels would otherwise
   stretch the bounds far past the drawing.
2. **Block size**:
   ```
   ncols       = ceil(count / ROWS_PER_COLUMN)
   block_width = ncols·W + (ncols − 1)·GAP
   ```
3. **Block position**: the right edge sits `CLEARANCE` left of the content and
   the top is aligned with the content's top:
   ```
   x0 = content.left − CLEARANCE − block_width
   y0 = content.top
   ```
   In an empty view the origin is used as the content edge.
4. **Slots** fill top-to-bottom, then left-to-right, in natural-sort order:
   ```
   col = i // ROWS_PER_COLUMN        row = i % ROWS_PER_COLUMN
   left  = x0 + col·(W + GAP)        top = y0 − row·(H + GAP)
   ```

Converting back to model space:

```
XYZ = u·RightDirection + v·UpDirection + depth·ViewDirection
```

`depth` is taken from the view's `SketchPlane` (or `view.Origin` as a fallback)
so the curves lie in the view's drawing plane.

### 7. Create, bind and label

`FilledRegion.Create(doc, typeId, viewId, IList<CurveLoop>)` only accepts curve
loops. Each rectangle is a `CurveLoop` of 4 `Line.CreateBound` segments.

```python
region = DB.FilledRegion.Create(doc, region_type.Id, view.Id, loops)
vis    = region.get_Parameter(DB.BuiltInParameter.IS_VISIBLE_PARAM)
fm.AssociateElementParameterToFamilyParameter(vis, family_param)

opts = DB.TextNoteOptions(text_type_id)
opts.HorizontalAlignment = DB.HorizontalTextAlignment.Center
opts.VerticalAlignment   = DB.VerticalTextAlignment.Middle
DB.TextNote.Create(doc, view.Id, center, label, opts)
```

With center/middle alignment, the insertion point is the center of the text,
so the label is centered in the region. The text note is **not** bound to any
parameter, so it always shows.

**Transactions**: everything runs in one `Transaction` ("Create Key Plan Area
Regions"), so one Ctrl+Z undoes it all. Each area runs in its own
`SubTransaction`. If any step for an area fails (for example, the region is
created but binding fails), that area is rolled back on its own and listed
under **Failed**, and the other areas are still created.

### 8. Report
The pyRevit output window lists: created (parameter → label), skipped
(already bound), deleted or kept unbound regions, duplicate-binding warnings,
and failures with the error message.

---

## Known Limitations

| Limitation | Notes |
|---|---|
| Text notes in **model** families | Text notes in the family editor only show when the family is loaded into a project if it is an annotation family (e.g. Generic Annotation). In a model family the labels are only visible while editing. |
| Reruns place new regions further left | Regions created earlier count as existing content, so later additions go left of them rather than continuing the earlier column. |
| Long labels | At 2 9/16" wide, labels fit comfortably at typical text sizes. Very long parameter names with no recognised prefix may still overrun. |
| Unrecognised prefixes | A naming scheme such as `WING East` gets no label stripping. Add the word to `PREFIXES`. |
| No live Revit tests | `lib/` is fully unit-tested. The Revit glue in `script.py` must be checked in a test family (see below). |

---

## Manual Test Checklist (in Revit)

Build a scratch family:

1. A small "key plan box" of detail lines in the view.
2. 10–15 Yes/No instance parameters, mostly `AREA x`, plus one `Show North
   Arrow` and one unprefixed `B.2`.
3. Three filled regions bound to three `AREA` parameters.
4. Two unbound filled regions, one with a text note inside it.
5. Text notes in two different types.
6. A filled region type named `Keyplan Area`.

Then check:

- [ ] The checklist pre-checks only the prefixed names and shows the right labels.
- [ ] The delete prompt reports 2 regions and 1 label. Yes deletes them; No keeps them.
- [ ] With `Keyplan Area` present: no type prompt, the new regions use it, and the report names it.
- [ ] After renaming `Keyplan Area`: the type picker appears, the chosen type is used, and Cancel makes no changes.
- [ ] The text type prompt appears and the chosen type is used.
- [ ] New regions appear left of the box, top-aligned, in natural order, 2 9/16" × 1/4".
- [ ] Each new region's Visible has the right parameter (the "=" button in Properties).
- [ ] Labels are centered and stay visible when their area is toggled off.
- [ ] A second run reports everything as skipped.
- [ ] One Ctrl+Z undoes the whole run.
