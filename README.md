# pyProSet

A pyRevit extension for project setup workflows. Provides a `pyProSet` tab
in the Revit ribbon with tools for managing shared parameters and key plan configuration.

---

## Long-Term Vision

Build a suite of one-click Revit tools that automate repetitive project setup tasks —
shared parameter management, key plan configuration, and family data standardization —
backed by a testable, CI-friendly Python library that runs outside Revit.

---

## Roadmap

### Phase 1 — CSV-Driven Shared Parameter Import *(in progress)*

Import any set of CP shared parameters into an open family from a single shared
parameter file. The parameter list is defined in a user-editable CSV — no Python
changes needed when the list grows or changes.

### Button: `add_stratus_params` (family editor)

> Use this when you have a single `.rfa` open in the family editor and want to
> apply CP parameters to it. For bulk project-wide stamping, see `stamp_view_families`.

**Button: `add_stratus_params`**

1. Prompts the user to select:
   - A Revit shared parameter `.txt` file (all parameters must exist in this file)
   - A CSV file defining which parameters to import (sample: `sample_params/CP_Parameters.csv`)
2. Reads the CSV (`Name`, `DataType`, `Instance`, `Group` columns).
3. Skips any parameter that already exists in the family.
4. Imports missing parameters from the shared parameter file (searching all groups).
5. For each newly added non-Text parameter, searches existing family parameters by
   keyword (derived from the CP_* name) and sets a formula automatically:
   - `CP_Weight` → matches family's weight parameter; divides by 32.174 if source is lbf
   - `CP_Weight_Per_Foot` → matches per-unit weight parameter; direct reference
   - Other numeric types → keyword match on name suffix; direct reference
   - If multiple candidates match, the user picks from a dialog.
   - If no candidate is found, the parameter is noted in the report for manual formula entry.
6. Saves the family and reports: added, skipped, formulas set, and manual-entry-needed.

**CSV format (`sample_params/CP_Parameters.csv`):**

```csv
Name,DataType,Instance,Group,SPFile
CP_Weight,Mass,Yes,Construction,
CP_Weight_Per_Foot,Mass per Unit Length,Yes,Construction,
CP_BOM_Category,Text,Yes,Identity Data,BOM_Parameters.txt
CP_Length,Length,No,Constraints,
...
```

- `Instance`: `Yes` or `No` (case-insensitive)
- `Group`: one of `Constraints`, `Construction`, `Set`, `Data`, `Identity Data`
  (case-insensitive; unknown values fall back to `Construction`)
- `DataType`: used only for formula conversion logic (actual Revit type comes from the `.txt` file)
- `SPFile` *(optional)*: filename or absolute path of the shared parameter `.txt` file
  that contains this parameter. If blank, the file selected at startup is used.
  A bare filename (e.g. `BOM_Parameters.txt`) is resolved relative to the primary
  SP file's directory; if not found there the user is prompted to locate it.

**Group meanings:**

| Group | Used for |
|---|---|
| Constraints | User-editable parameters |
| Construction | Report-only / calculated parameters |
| Set | Backend parameters (not for direct user interaction) |
| Data | Specialty parameters (e.g. GPT/AI parameters) |
| Identity Data | Sheet-related parameters |

**Weight parameter detection (for formula chaining):**

Any parameter typed as Force (lbf), Structural Weight (lbf), or Mass (lbm), or whose
name contains "weight" (case-insensitive), excluding:
- Per-unit variants like `Weight_per_foot` (matched separately by `CP_Weight_Per_Foot`)
- Any parameter already in the CSV (`output_names` exclusion prevents circular references
  — e.g. `CP_BOM_Weight` will not be used as the formula source for `CP_Weight`)

If the source reports in lbf, the formula divides by 32.174.
Both Force and Weight (Structural) require this conversion — they are distinct Revit
API types (`SpecTypeId.Force` vs `SpecTypeId.Weight`) but both report in lbf.

**Transaction pattern:**

Parameters are added in T1, formulas set in T2. If T2 fails (e.g. unit-type mismatch),
T2 rolls back but T1 results are kept. The report lists formulas that need manual entry.

### Button: `stamp_view_families` (project)

> Use this when you have a Revit project (`.rvt`) open and want to stamp CP
> parameters onto every loadable family visible in the active view in one click.

1. Prompts for the shared parameter `.txt` file and the CSV (same files as above).
2. Collects every unique loadable family whose instances appear in the active view.
   Skips in-place families and non-editable (system) families.
3. For each family: opens it with `EditFamily`, adds any missing CP parameters,
   sets keyword-matched formulas, then reloads the family back into the project.
4. Multi-match formula candidates (batch mode): takes the first alphabetically and
   notes ambiguity in the report — no interactive picker to avoid repeated dialogs.
5. Shows a per-family summary: added, already complete, failed, manual-entry needed.

- `lib/shared_param_utils.py`: stub-aware parser for Revit shared param `.txt` files,
  `parse_param_csv()`, `find_definition()`, `make_formula()` — all testable without Revit
- `tests/`: pytest suite (59 tests) covering parser, CSV reader, and formula logic

See [`docs/AddStratusParams_design.md`](docs/AddStratusParams_design.md) and
[`docs/StampViewFamilies_design.md`](docs/StampViewFamilies_design.md) for full
API details, the two-transaction pattern, SP file resolution, and formula logic.

**Definition of done:** Phase 1 is complete when:
- All `tests/` pass in a plain Python environment (`pytest tests/ -v`)
- The `add_stratus_params` button correctly imports and links parameters in an open `.rfa`
- The `stamp_view_families` button correctly stamps all loadable families in the active view
- A push to this repo is reflected in Revit after a pyRevit reload

---

### Phase 2 — Key Plan Tools *(in progress)*

Tools for standardizing key plan families and type naming.

**Goals:**
- `Types` button: interactive type management for key plan families
- Validation: flag families that don't meet naming conventions

### Button: `create_area_regions` (family editor)

> Open the key plan `.rfa`, activate the 2D view to draw in, then click.
> Every Yes/No instance parameter (`AREA A`, `AREA B`, …) gets its own
> 2 9/16" × 1/4" filled region, with its visibility bound to that
> parameter and the area name centered in it.

1. A checklist lists every Yes/No instance parameter as `parameter → label`
   (e.g. `AREA A.1 → A.1`). Names starting with `AREA`, `SECTOR`, `ZONE`, `KP`
   or `KEY PLAN` start checked. Others are listed unchecked so oddly named
   areas aren't missed.
2. Parameters that already have a bound filled region are skipped (1:1 rule),
   so reruns only add regions for new parameters.
3. Unbound filled regions in the view, and labels inside them, are deleted
   after a Yes/No confirmation.
4. New regions are placed in columns to the **left** of the existing view
   content, in natural-sort order (A … Z, AA … and A.1, A.2 … A.10).
5. Regions use the family's **Keyplan Area** filled region type. If it is
   missing, the user picks one of the family's filled region types.
6. Labels use the existing text notes' type (the user picks if there are
   several) and always show (not bound to a parameter).
7. One transaction, so one **Ctrl+Z** undoes everything. A report lists
   created, skipped, deleted and failed items.

See [`docs/KeyPlanAreaRegions_design.md`](docs/KeyPlanAreaRegions_design.md)
for the algorithm, configuration constants, limitations and a manual test checklist.

---

### Phase 3 — Project Setup Automation

Bulk operations that set up a full Revit project from a configuration template.

**Goals:**
- Load a shared parameter file and map parameters to multiple families in one operation
- Apply standard parameter groups and naming conventions across a project
- Export a parameter audit report

---

### Phase 4 — Dimension Tools *(in progress)*

Tools for drafting quality control and annotation efficiency.

### Button: `quick_dims_spacing` (project view)

> Select two or more parallel dimension lines, then click. The button spaces
> them evenly at a constant paper-space gap and optionally shifts dimension
> text left or right.

1. Pre-select two or more `Dimension` elements in the active view.
2. A dialog asks: **Move text? → None / Left / Right.**
3. The button sorts the selected dims by their perpendicular offset from the
   dimension line direction (the "stacking direction").
4. Evenly spaces them using:
   `model_gap = PAPER_SPACING_INCHES (3/8") × view.Scale / 12`
   so the gap is always 3/8" on paper regardless of drawing scale.
5. If a text direction is chosen, places each dim's text **outside** the
   dimension extent: to the left of the left tick mark, or to the right of the
   right tick mark, with a 1/16" paper-space gap (`TEXT_OVERHANG_PAPER_INCHES`).
6. All changes are wrapped in a single named transaction — one **Ctrl+Z** undoes everything.

See [`docs/QuickDimsSpacing_design.md`](docs/QuickDimsSpacing_design.md) for
full API details, the stacking-direction formula, and known limitations.

---

---

## Repository Structure

```
pyProSet/
├── pyProSet.tab/                    pyRevit extension — tabs at repo root for direct clone
│   ├── add_shared_params_test.panel/
│   │   ├── add_stratus_params.pushbutton/
│   │   │   └── script.py            Family-editor: CSV-driven import into a single open .rfa
│   │   └── stamp_view_families.pushbutton/
│   │       └── script.py            Project: bulk-stamp all families visible in the active view
│   ├── dim_tools.panel/
│   │   └── quick_dims_spacing.pushbutton/
│   │       └── script.py            Project: evenly space selected dims; shift text L/R
│   └── key_plan.panel/
│       ├── Types.pushbutton/
│       │   └── script.py
│       └── create_area_regions.pushbutton/
│           └── script.py            Family editor: one bound, labelled filled region per area param
├── lib/
│   ├── shared_param_utils.py        Stub-aware parser + CSV reader + make_formula()
│   └── key_plan_utils.py            Labels, natural sort, region reconciliation, layout math
├── tests/
│   ├── test_shared_param_utils.py   Shared-param tests; runs in CPython without Revit
│   └── test_key_plan_utils.py       Key plan tests; runs in CPython without Revit
├── sample_params/
│   └── CP_Parameters.csv            Starter CSV with 18 CP_* parameters
├── docs/
│   ├── AddStratusParams_design.md   Design doc: CSV workflow, SP file resolution, formulas
│   ├── KeyPlanAreaRegions_design.md Design doc: area regions, binding, placement, labels
│   ├── QuickDimsSpacing_design.md   Design doc: API concepts, spacing math, limitations
│   └── StampViewFamilies_design.md  Design doc: bulk-stamp workflow, batch mode, reload
├── CLAUDE.md                        Rules for Claude Code agents working in this repo
└── README.md
```

---

## Getting Started

### Running Tests

```bash
pip install pytest
pytest tests/ -v
```

No Revit installation required. Tests run on the stub path of `lib/shared_param_utils.py`.

### Installing the pyRevit Extension

In Revit: **pyRevit tab -> Settings -> Extensions -> Add extension from URL**

URL: `https://github.com/kwangban/pyProSet.git`

pyRevit clones the repo into `Extensions/pyProSet.extension/` and loads `pyProSet.tab/`
from the root. A `startup.py` at the repo root runs `git pull --ff-only` automatically
on every pyRevit reload, so pushing to `main` is always picked up on the next reload
without any manual steps.

If a reload doesn't pick up changes (e.g. no network), run `git pull` manually in the
Extensions clone folder and reload again.

### Automated Git Deployment Loop

1. Edit scripts in `pyProSet.tab/` or `lib/` locally
2. Run `pytest tests/ -v` — confirm all tests pass
3. Push to `main`
4. In Revit: pyRevit tab -> Reload (or close/reopen Revit)

The button updates automatically.
