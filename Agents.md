# Agents Guide

## Project Snapshot
- **Goal**: provide a `pyProSet` tab in the Revit ribbon with one-click tools for
  project setup workflows — shared parameter management, key plan configuration,
  family data standardization, and drafting utilities.
- **Why it matters**: runs inside Revit via IronPython; logic in `lib/` is testable
  in plain Python without Revit.

## Repo Layout
```
pyProSet/
├── pyProSet.tab/                  pyRevit extension — tab at repo root for direct clone
│   ├── add_shared_params_test.panel/
│   │   ├── add_stratus_params.pushbutton/
│   │   │   └── script.py          Family editor: CSV-driven import into a single open .rfa
│   │   └── stamp_view_families.pushbutton/
│   │       └── script.py          Project: bulk-stamps all loadable families in the active view
│   ├── dim_tools.panel/
│   │   └── quick_dims_spacing.pushbutton/
│   │       └── script.py          Project: evenly space selected dims; shift text L/R
│   └── key_plan.panel/
│       ├── Types.pushbutton/
│       │   └── script.py          Placeholder
│       └── create_area_regions.pushbutton/
│           └── script.py          Family editor: one bound, labelled filled region per area param
├── lib/
│   ├── shared_param_utils.py      Stub-aware shared param parser, CSV reader, make_formula()
│   └── key_plan_utils.py          Labels, natural sort, region reconciliation, layout math
├── tests/
│   ├── test_shared_param_utils.py Shared-param pytest suite — runs in CPython, no Revit needed
│   └── test_key_plan_utils.py     Key plan pytest suite — runs in CPython, no Revit needed
├── sample_params/
│   └── CP_Parameters.csv          Starter CSV with 17 default CP_* parameters
├── docs/
│   ├── AddStratusParams_design.md  Design doc: CSV workflow, SP file resolution, formulas
│   ├── KeyPlanAreaRegions_design.md Design doc: area regions, binding, placement, labels
│   ├── QuickDimsSpacing_design.md  Design doc: spacing math, stacking direction, limits
│   └── StampViewFamilies_design.md Design doc: bulk-stamp workflow, batch mode, reload
├── CLAUDE.md                      Rules for Claude Code agents
├── Agents.md                      This file
└── README.md
```

## IronPython Constraints
Scripts in `pyProSet.tab/` and `lib/` must be IronPython 2.7 compatible:
- No f-strings — use `.format()`
- No walrus operator (`:=`), no type annotations
- No `pathlib` — use `os.path`
- `class Foo(object):` not `class Foo:`

## CONFIGURE Block Convention
Fixed constants (conversion factors) go in a `# CONFIGURE` block at the top of
`script.py`. File paths that vary by machine or user are prompted at runtime via
`forms.pick_file()` — not stored as constants.

## CSV-Driven Workflow (add_stratus_params)
The button reads the parameter list from a user-selected CSV instead of hard-coding
parameter names. CSV columns: `Name`, `DataType`, `Instance` (Yes/No), `Group`.

The `sample_params/CP_Parameters.csv` file ships with the repo as a starting point;
users can edit it or substitute their own CSV at run time.

**`SPFile` column (optional)**: a bare filename (e.g. `BOM_Parameters.txt`) or
absolute path pointing to the shared parameter `.txt` file that contains this
parameter. Blank → primary SP file selected at startup. Resolved relative to the
primary SP file's directory; falls back to a `forms.pick_file()` prompt if not
found. Allows one CSV to span multiple SP files.

**Group -> Revit API mapping** (version-aware, falls back to Construction if unknown):

| CSV `Group`  | Revit pre-2022         | Revit 2022+              |
|---|---|---|
| Constraints  | PG_CONSTRAINTS         | GroupTypeId.Constraints  |
| Construction | PG_CONSTRUCTION        | GroupTypeId.Construction |
| Set          | PG_SETS                | GroupTypeId.Sets         |
| Data         | PG_DATA                | GroupTypeId.Data         |
| Identity Data| PG_IDENTITY_DATA       | GroupTypeId.IdentityData |

`find_definition()` (searches all groups in `.txt`) is used instead of `load_definition()`
(which requires knowing the group name up front).

## Git Deployment Loop
1. Edit scripts in `pyProSet.tab/` or `lib/`
2. Run `pytest tests/ -v` — confirm all tests pass
3. Commit and push to `main`
4. In Revit: pyRevit tab -> Reload

`startup.py` at the repo root runs `git pull --ff-only` automatically on every
pyRevit Reload, so the Extensions clone always tracks `main` without manual steps.
If pull fails (no network, merge conflict), it fails silently and the existing
code continues to load. Run `git pull` manually in the Extensions clone folder
(`%APPDATA%\pyRevit\Extensions\pyProSet.extension\`) and reload again to recover.

## How to Run Tests
```bash
pip install pytest
cd pyProSet
pytest tests/ -v
```
No Revit installation required. Tests exercise the stub path of `lib/shared_param_utils.py`.

## Weight Parameter Detection (Formula Chaining)
`add_stratus_params` derives a search keyword from each CP_* parameter name (strip `CP_`
prefix, lowercase, replace `_` with space) and matches it against existing family
parameter names.

- **Primary keyword search**: `output_names` is excluded entirely — prevents `CP_Weight`
  from picking `CP_BOM_Weight` as its source.
- **Synonym fallback** (mass targets, no primary hit): `output_names` params are allowed but
  sorted first in the candidate list. This gives `CP_BOM_Weight` → `CP_Weight` instead of
  `CP_BOM_Weight` → `CP_Fab Weight` when the primary keyword "bom weight" matches nothing.
- **`source_is_force` guard**: if the source param is in `output_names`, skip `_is_force()`
  and treat it as lbm (no `/32.174`). Newly added shared params of type Mass trigger the
  `ASSUME_WEIGHT_SOURCE_IS_LBF = True` fallback in `_is_force()`, producing a false positive.
- Use `is_per_unit()` to distinguish `CP_Weight` (not per-unit) from `CP_Weight_Per_Foot`
  (per-unit) so each only matches appropriate candidates.
- **Revit's "Weight" (Discipline: Structural, Type: Weight)** is a distinct API type
  from "Force" (`SpecTypeId.Weight` vs `SpecTypeId.Force`) but both report in lbf.
  `_is_force()` checks both.
- Apply `/32.174` only when: target CSV DataType is `mass` AND `_is_force()` is True
  for the matched source parameter.
- 0 matches -> no formula (noted in report for manual entry)
- 1 match -> auto-assign
- 2+ matches -> user picks from `forms.ask_for_one_item()` dialog

## Two-Transaction Pattern for AddParameter + SetFormula
Revit requires a transaction commit before newly-added parameters can be
referenced in formulas. Use two transactions and re-fetch parameter handles
between them:

```python
# T1 — add parameters, then commit
t1 = DB.Transaction(doc, "Add Parameters")
t1.Start()
doc.FamilyManager.AddParameter(defn, group, is_instance)
t1.Commit()

# Re-fetch — stale handles from inside a committed transaction are unsafe
fp = next(p for p in doc.FamilyManager.GetParameters() if p.Definition.Name == name)

# T2 — set formulas (native-source first; see ordering rule below)
t2 = DB.Transaction(doc, "Set Formulas")
t2.Start()
doc.FamilyManager.SetFormula(fp, formula_string)
t2.Commit()
```

If T2 fails, roll it back, save the family (T1 results kept), and report which
parameters need manual formula entry.

### T2 iteration order — breaking circular chains

IronPython 2.7 dict iteration is unordered. When re-stamping a family that already
has wrong formulas (e.g. `CP_Weight = CP_BOM_Weight / 32.174`), setting
`CP_BOM_Weight = CP_Weight` before `CP_Weight`'s old formula is cleared causes
Revit to detect a circular dependency and roll back all of T2.

Always sort T2 so **native-source formulas run first** (source NOT in `output_names`)
before **CSV-source formulas** (source in `output_names`):

```python
_sorted = sorted(
    formula_assignments.items(),
    key=lambda x: any(x[1].startswith(n) for n in output_names),
)
# False (native) sorts before True (CSV), so CP_Weight = CP_Fab Weight
# is set before CP_BOM_Weight = CP_Weight.
```

## SharedParametersFilename Gotcha
`find_definition()` sets `app.SharedParametersFilename` temporarily and **always
restores it** before returning.  After it returns, the shared parameter file is
no longer active.

`FamilyManager.AddParameter()` requires the file to be active at the moment it is
called.  Always re-set the path immediately before each `AddParameter` call:

```python
defn = find_definition(app, sp_path, param_name)
app.SharedParametersFilename = sp_path   # re-set — find_definition restored original
fp = doc.FamilyManager.AddParameter(defn, revit_group, is_instance)
```

Omitting this re-set produces the misleading Revit error "Shared parameter creation failed."

## Button Context: Family Editor vs Project

| Button | Context | Guard |
|---|---|---|
| `add_stratus_params` | Family editor (single `.rfa`) | `doc.IsFamilyDocument` must be **True** |
| `stamp_view_families` | Project (`.rvt`) | `doc.IsFamilyDocument` must be **False** |
| `quick_dims_spacing` | Project view | `doc.IsFamilyDocument` must be **False** |
| `create_area_regions` | Family editor, 2D active view | `doc.IsFamilyDocument` must be **True** |

`stamp_view_families` uses `EditFamily` / `LoadFamily` to open each family doc, apply the
same CSV parameter + formula logic, and reload. Key differences from `add_stratus_params`:
- `FilteredElementCollector(doc, view.Id).OfClass(FamilyInstance)` collects families.
- Transactions open on `family_doc`, not the project `doc`.
- `_FamilyLoadOptions` implements `IFamilyLoadOptions`; `out` params use `.Value`.
- No interactive picker on multi-match — first alphabetically wins; noted in report.

## Typical Tasks for Agents
- **Add a new pushbutton**: create a `<name>.pushbutton/` folder under the appropriate
  panel, add `script.py` (thin glue only — business logic goes in `lib/`)
- **Extend `lib/`**: add helpers to `lib/shared_param_utils.py` (or a new module),
  then add pytest tests before committing
- **Change the parameter list**: edit `sample_params/CP_Parameters.csv` — no Python
  changes needed
- **Add a new group**: extend `_GROUP_MAP` in both `script.py` files with the new group name

## Dimension Spacing Pattern (`quick_dims_spacing`)

All logic is Revit-API-specific and lives entirely in `script.py` — no `lib/` helpers
and no tests (cannot run without Revit). Key formulas:

```python
# Stacking direction (perpendicular to dim, in view plane)
stack_dir = dim.Curve.Direction.CrossProduct(view.ViewDirection).Normalize()

# Scale-aware model spacing
model_spacing = PAPER_SPACING_INCHES * view.Scale / 12   # feet

# Sort by current stack offset
offset = dim.Curve.Origin.DotProduct(stack_dir)

# Move
DB.ElementTransformUtils.MoveElement(doc, dim.Id, stack_dir.Multiply(delta))

# Text placement — outside the dimension extent
# (dim_dir is first canonicalized so it always points screen-right)
if pt0.DotProduct(dim_dir) < pt1.DotProduct(dim_dir):
    left_pt, right_pt = pt0, pt1
else:
    left_pt, right_pt = pt1, pt0
dim.TextPosition = left_pt.Add(dim_dir.Multiply(-overhang))   # Left
dim.TextPosition = right_pt.Add(dim_dir.Multiply(+overhang))  # Right
```

See `docs/QuickDimsSpacing_design.md` for full derivation and limitations.

## Open Questions / Backlog
- Phase 2: Key Plan Tools (`Types` button)
- Phase 3: Project Setup Automation (bulk parameter mapping, audit report)
- Decide whether CI should auto-run `pytest tests/` on push
