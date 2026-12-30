# CLAUDE.md — pyProSet extension rules

## Commit conventions
- No "Co-Authored-By" trailers in commit messages. Commits are attributed to the user only.

## IronPython compatibility
Scripts inside `pyProSet.tab/` run in IronPython 2.7 inside Revit. `lib/` must also
be IronPython-compatible so the same code runs in both Revit and tests:
- No f-strings (use `.format()`)
- No walrus operator (`:=`)
- No type annotations (`: str`, `-> bool`, etc.)
- No `pathlib` — use `os.path`
- `class Foo(object):` not just `class Foo:`

## Repository layout contract
- `pyProSet.tab/` — pyRevit extension content. pyRevit auto-discovers `*.tab` at the
  repo root when cloned as a registered extension.
- `lib/` — pure Python utilities. pyRevit adds this to `sys.path` automatically.
  No imports from `pyrevit`, `Autodesk.Revit.DB`, or any package not in stdlib here
  (stubs handle the Revit API boundary; see `lib/shared_param_utils.py`).
- `tests/` — pytest suite that runs in CPython 3. Only `pytest` is required; no extra deps.
- `sample_params/` — starter CSV files for end users. `CP_Parameters.csv` lists the 18
  default CP_* parameters used with `add_stratus_params`.

## script.py files are thin glue
Each pushbutton `script.py` should:
1. Call `lib/` functions for any parsing or validation logic
2. Then call Revit API via pyRevit (`from pyrevit import DB, forms`)
3. Nothing else — no business logic directly in `script.py`

## CSV-driven parameter import (add_stratus_params)
The `add_stratus_params` button reads which parameters to import from a user-selected CSV.
CSV columns: `Name`, `DataType`, `Instance` (Yes/No), `Group`, `SPFile` (optional).

**`SPFile` column**: filename or absolute path of the shared parameter `.txt` file
that contains this parameter. Blank (or column absent) → use the primary file selected
at startup. A bare filename is resolved relative to the primary SP file's directory;
if not found there, the user is prompted to locate it. Allows parameters from multiple
shared parameter files to coexist in one CSV.

**Group -> Revit API mapping** (version-aware; unknown names fall back to Construction):

| CSV Group    | Pre-2022                              | 2022+                        |
|---|---|---|
| Constraints  | PG_CONSTRAINTS                        | GroupTypeId.Constraints      |
| Construction | PG_CONSTRUCTION                       | GroupTypeId.Construction     |
| Set          | PG_SETS                               | GroupTypeId.Sets             |
| Data         | PG_DATA                               | GroupTypeId.Data             |
| Identity Data| PG_IDENTITY_DATA                      | GroupTypeId.IdentityData     |

`find_definition()` (not `load_definition()`) is used in this button — it searches ALL
groups in the `.txt` file so the caller does not need to know which group a parameter
belongs to.

## Weight parameter detection pattern
`add_stratus_params` detects a formula source by keyword matching:
- Strip the `CP_` prefix and lowercase the suffix to get the keyword.
- Match against existing family parameter names (substring, case-insensitive).
- **Primary keyword search**: exclude `output_names` entirely (`fp.Definition.Name not in
  output_names`). This prevents `CP_Weight` from picking `CP_BOM_Weight` as its source.
- **Synonym fallback** (mass targets only — keywords like "bom weight" that match nothing):
  allow `output_names` params but put them first in the candidate list, sorted alphabetically
  within each group (CSV params first, native family params second). This causes `CP_BOM_Weight`
  to chain to `CP_Weight` (preferred over native `CP_Fab Weight`) when the primary keyword
  search finds nothing.
- **`source_is_force` guard**: when the source is another CSV param, skip `_is_force()` and
  treat the source as lbm (no `/32.174`). CSV params are always defined as Mass in the shared
  parameter file; calling `_is_force()` on a freshly added shared param triggers the
  `ASSUME_WEIGHT_SOURCE_IS_LBF = True` fallback, producing a false-positive lbf conversion.
- Respect per-unit flag: `is_per_unit()` must match between candidate and target
  (e.g. `CP_Weight_Per_Foot` only matches per-unit candidates).
- **Revit's "Weight" (Discipline: Structural, Type: Weight)** is a distinct API type
  from "Force" (`SpecTypeId.Weight` vs `SpecTypeId.Force`) but both report in lbf.
  `_is_force()` checks both.
- Apply `/32.174` only when: target DataType is `mass` AND source `_is_force()` is True.

## CONFIGURE block convention
Fixed business constants (conversion factors) live in a `# CONFIGURE` block at the top
of `script.py`. File paths that vary per user are prompted at runtime via `forms.pick_file()`.

## Unit testing pattern
`lib/` modules detect the Revit API at import time (`try: from Autodesk.Revit.DB import ...`).
When the import fails (outside Revit), stubs defined in the same file are used instead.
Tests call `lib/` functions with `app=None` or `app=StubApp()` to exercise the stub path.
Do not introduce mocking libraries or additional pip packages.

## Two-transaction pattern for AddParameter + SetFormula
Revit requires a transaction commit before newly-added parameters can be referenced
in formulas. Always use two separate transactions:

```python
# T1 — add parameters
t1 = DB.Transaction(doc, "Add Parameters")
t1.Start()
doc.FamilyManager.AddParameter(defn, group, is_instance)
t1.Commit()

# Re-fetch handle — stale handles from inside a committed transaction are unsafe
fp = next(p for p in doc.FamilyManager.GetParameters() if p.Definition.Name == name)

# T2 — set formulas (native-source first, CSV-source second — see below)
t2 = DB.Transaction(doc, "Set Formulas")
t2.Start()
doc.FamilyManager.SetFormula(fp, formula_string)
t2.Commit()
```

If T2 fails (e.g. unit-type mismatch), roll it back and report which formulas need
manual entry — the parameters added in T1 are still saved.

### T2 iteration order — breaking circular chains

When re-stamping a family that already has wrong formulas (e.g. `CP_Weight =
CP_BOM_Weight / 32.174`), the order in which `SetFormula` calls are made matters.
IronPython 2.7 dict iteration is unordered; if `CP_BOM_Weight = CP_Weight` is
attempted while `CP_Weight` still references `CP_BOM_Weight`, Revit detects a
circular dependency and rolls back the entire T2 — leaving both formulas unchanged.

Always sort the formula assignments in T2 so **native-source formulas run first**
(their source is NOT a CSV param) before **CSV-source formulas** (their source IS
another CP_* param):

```python
_sorted = sorted(
    formula_assignments.items(),
    key=lambda x: any(x[1].startswith(n) for n in output_names),
    # False (native source) sorts before True (CSV source)
)
for param_name, formula in _sorted:
    doc.FamilyManager.SetFormula(fp, formula)
```

This ensures `CP_Weight = CP_Fab Weight` is applied before `CP_BOM_Weight =
CP_Weight`, so the old circular reference is broken first.

## SharedParametersFilename gotcha
`load_definition()` and `find_definition()` temporarily set `app.SharedParametersFilename`
to open the file, then **always restore it** in a `finally` block before returning.
After they return, the shared parameter file is no longer active.

Revit's `FamilyManager.AddParameter()` requires the file to still be active at call
time. Always re-set the path immediately before each `AddParameter`:

```python
defn = find_definition(app, sp_path, param_name)
app.SharedParametersFilename = sp_path   # re-set — find_definition restored original
fp = doc.FamilyManager.AddParameter(defn, group, is_instance)
```

Forgetting this step produces the misleading error "Shared parameter creation failed."

## stamp_view_families — project-level bulk stamper

`stamp_view_families` works in a Revit **project** doc (guard: `doc.IsFamilyDocument`
must be False — the inverse of `add_stratus_params`). It uses:

- `FilteredElementCollector(doc, view.Id).OfClass(FamilyInstance)` to collect all
  loadable family instances in the active view, deduplicated to unique `Family` objects.
- `Family.IsInPlace` and `Family.IsEditable` to skip in-place and system families.
- `doc.EditFamily(family)` → returns a `Document` (the family in edit mode).
- The same T1 + T2 transaction pattern and `SharedParametersFilename` re-set as
  `add_stratus_params`, but each transaction opens on `family_doc`, not `doc`.
- `family_doc.LoadFamily(doc, _FamilyLoadOptions())` to reload the modified family.
  `_FamilyLoadOptions` implements `IFamilyLoadOptions`; `out` params in IronPython
  are exposed as `.Value` attributes on clr.Reference objects:
  ```python
  class _FamilyLoadOptions(DB.IFamilyLoadOptions):
      def OnFamilyFound(self, familyInUse, overwriteParameterValues):
          overwriteParameterValues.Value = True
          return True
      def OnSharedFamilyFound(self, sharedFamily, familyInUse, source, overwriteParameterValues):
          source.Value = DB.FamilySource.Family
          overwriteParameterValues.Value = True
          return True
  ```
- No interactive multi-match picker in batch mode: first-alpha candidate wins;
  ambiguity is noted in the final report.

## quick_dims_spacing — dimension spacing tool

`quick_dims_spacing` works in a Revit **project** view (guard: `doc.IsFamilyDocument`
must be False). It uses:

- `uidoc.Selection.GetElementIds()` + `isinstance(elem, DB.Dimension)` to filter the
  pre-selected elements down to Dimension objects.
- **Stacking direction**: `dim.Curve.Direction.CrossProduct(view.ViewDirection).Normalize()`
  gives the direction perpendicular to the dimension line in the view plane.
- **Scale formula**: `model_spacing = PAPER_SPACING_INCHES × view.Scale / 12` converts
  a fixed paper-space gap to model feet. `view.Scale` is an integer (e.g. 48 for 1/4"=1').
- **Sorting**: each dim's current stack offset = `dim.Curve.Origin.DotProduct(stack_dir)`.
  Dims are sorted by offset; the innermost stays fixed and the rest are moved to
  `base_offset + i × model_spacing`.
- **Moving**: `DB.ElementTransformUtils.MoveElement(doc, dim.Id, vector)`.
- **`dim_dir` canonicalization**: after `dims[0].Curve.Direction.Normalize()`, check
  `dim_dir.DotProduct(view.RightDirection)` and negate if negative. This ensures "Left"
  always means screen-left regardless of how Revit stored the dim's curve direction.
- **Text placement**: after `MoveElement`, re-read `dim.Curve` to get updated endpoints.
  Identify the left/right endpoint by dot product with `dim_dir`, then set
  `dim.TextPosition = endpoint.Add(dim_dir.Multiply(±overhang))`. This places the text
  outside the tick marks rather than nudging it from centre.
  Read-only on multi-segment dims — failures caught per element.
- Single named transaction wraps all moves and text placements → one Ctrl+Z undoes all.

CONFIGURE constants in this button:
```python
PAPER_SPACING_INCHES       = 0.375    # 3/8" between adjacent dim lines on paper
TEXT_OVERHANG_PAPER_INCHES = 0.0625  # 1/16" gap from tick mark to text edge on paper
```

No `lib/` utilities are used — all logic is Revit-API-specific and lives in `script.py`.
See `docs/QuickDimsSpacing_design.md` for the full design rationale.

## create_area_regions — key plan filled regions

`create_area_regions` (key_plan panel) works in the **family editor** (guard:
`doc.IsFamilyDocument` must be True; active view must not be 3D or a schedule).
Pure logic lives in `lib/key_plan_utils.py`, tested by `tests/test_key_plan_utils.py`.

- **Yes/No detection**: `fp.Definition.GetDataType() == DB.SpecTypeId.Boolean.YesNo`.
  Supported range is Revit 2022–2027, so no `ParameterType` fallback is needed.
- **1:1 rule**: a region's binding is read with
  `fm.GetAssociatedFamilyParameter(fr.get_Parameter(BuiltInParameter.IS_VISIBLE_PARAM))`.
  Parameters already bound to a region are skipped. Unbound regions in the active
  view are deleted **only after a Yes/No prompt** (keep this prompt).
- **Binding**: `fm.AssociateElementParameterToFamilyParameter(vis_param, family_param)`.
- **Region type**: use the filled region type named `REGION_TYPE_NAME` ("Keyplan Area",
  matched with `find_name()`), as it is. If it is missing, ask the user to pick one of
  the family's filled region types. Never create or modify a type.
- **Labels**: `derive_label()` strips a leading `PREFIXES` word plus separators.
  Text notes are never bound to a parameter (they always show).
- **Placement**: view-plane coordinates (u = `RightDirection`, v = `UpDirection`).
  The block of regions sits `CLEARANCE` left of the union of element bounding
  boxes, skipping `ReferencePlane` / `DatumPlane` / `SketchPlane`.
- **Transactions**: one `Transaction` overall plus a `SubTransaction` per area,
  so a failed area rolls back cleanly without losing the others.
- Do not use `ElementId.IntegerValue` (removed in newer Revit versions). Use
  `ElementId` objects directly as keys.

See `docs/KeyPlanAreaRegions_design.md`.

## Formula type mismatch
Revit's formula engine enforces dimensional consistency. If the source parameter is
dimensionless (`NUMBER`) and the target is `MASS` in the shared param file, Revit
rejects the formula with "invalid formula string."

Fix: open the `.txt` file and change the target parameter's `DATATYPE` from `MASS`
to `NUMBER`. The `StubExternalDefinition.DataType` attribute exposes this field in
tests (read from column 4 of the `PARAM` line).
