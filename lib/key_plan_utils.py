# -*- coding: utf-8 -*-
"""Pure-Python helpers for the key plan ``create_area_regions`` button.

Everything here is plain data in / plain data out, so it runs unchanged in
IronPython 2.7 inside Revit and in CPython 3 under pytest.  No imports from
``pyrevit`` or ``Autodesk.Revit.DB``: the pushbutton ``script.py`` converts
Revit objects (names, ElementIds, XYZ points) into the simple values these
functions expect.

Coordinate convention
---------------------
Placement math works in a 2D "view plane" system:

    u = distance along view.RightDirection   (screen right is +u)
    v = distance along view.UpDirection      (screen up is +v)

All lengths are in feet (Revit internal units).
"""

import math
import re


DEFAULT_PREFIXES = ("AREA", "SECTOR", "ZONE", "KP", "KEY PLAN")

# Characters allowed between a prefix word and the area name, e.g.
# "AREA A", "AREA_A", "ZONE-B", "SECTOR: 3", "KP.1"
_SEPARATORS = r"[\s_\-:.]"


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------

def _prefix_regex(prefixes):
    """Compile a regex that matches a leading prefix word.

    A prefix only counts when it is followed by a separator or a digit, so
    "AREA A" and "AREA1" match but "AREAS" and "KPA" do not.  Longer prefixes
    are tried first so "KEY PLAN" wins over a shorter overlapping word.
    """
    words = sorted(prefixes, key=len, reverse=True)
    alternation = "|".join(re.escape(w) for w in words)
    pattern = r"^(?:{0})(?:{1}+|(?=\d))".format(alternation, _SEPARATORS)
    return re.compile(pattern, re.IGNORECASE)


def derive_label(param_name, prefixes=DEFAULT_PREFIXES):
    """Return the text-note label for a parameter name.

    Strips the first matching prefix word plus any separators after it.
    Falls back to the full (trimmed) name when no prefix matches or when
    stripping would leave nothing.

        "AREA A.1" -> "A.1"
        "Sector_3" -> "3"
        "A"        -> "A"
    """
    name = param_name.strip()
    match = _prefix_regex(prefixes).match(name)
    if match is None:
        return name
    label = name[match.end():].strip()
    return label if label else name


def has_prefix(param_name, prefixes=DEFAULT_PREFIXES):
    """True when the name starts with a prefix word followed by an area name.

    Used to decide which checklist rows start out checked.
    """
    name = param_name.strip()
    match = _prefix_regex(prefixes).match(name)
    return match is not None and bool(name[match.end():].strip())


# ---------------------------------------------------------------------------
# Natural sort
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"\d+|[A-Za-z]+")


def natural_sort_key(label):
    """Sort key giving A, B, ... Z, AA, AB, ... and A.1, A.2, ... A.10.

    The label is split into runs of digits and runs of letters (punctuation
    is ignored).  Each run becomes a 3-tuple so the two kinds compare safely:

        digits  -> (0, int_value, "")
        letters -> (1, length, UPPERCASE)

    Comparing letter runs by length first is what puts "Z" before "AA".
    The uppercased label is appended as a final tie-breaker so the order is
    always deterministic (e.g. "A1" vs "A.1").
    """
    tokens = []
    for tok in _TOKEN_RE.findall(label):
        if tok.isdigit():
            tokens.append((0, int(tok), ""))
        else:
            tokens.append((1, len(tok), tok.upper()))
    return (tokens, label.upper())


def build_param_entries(param_names, prefixes=DEFAULT_PREFIXES):
    """Build checklist rows: dicts with name, label and checked.

    Rows are returned in natural-sort order of their labels.
    """
    entries = []
    for name in param_names:
        entries.append({
            "name": name,
            "label": derive_label(name, prefixes),
            "checked": has_prefix(name, prefixes),
        })
    entries.sort(key=lambda e: natural_sort_key(e["label"]))
    return entries


# ---------------------------------------------------------------------------
# Existing-region reconciliation
# ---------------------------------------------------------------------------

class RegionPlan(object):
    """Result of comparing selected parameters against existing regions.

    Attributes
    ----------
    to_create   : list of parameter names that need a new region,
                  in the order they were passed in
    done        : list of selected names that already have a bound region
    duplicates  : dict name -> [region keys] for names bound to 2+ regions
    unbound     : list of region keys bound to no parameter (delete candidates)
    other_bound : list of region keys bound to a parameter that was not
                  selected (kept untouched)
    """

    def __init__(self):
        self.to_create = []
        self.done = []
        self.duplicates = {}
        self.unbound = []
        self.other_bound = []


def plan_regions(selected_names, region_bindings):
    """Decide which parameters need regions and which regions are unbound.

    Parameters
    ----------
    selected_names  : iterable of parameter names chosen by the user
    region_bindings : iterable of (region_key, bound_param_name_or_None)
                      region_key is any hashable (ElementId inside Revit)

    Returns a RegionPlan.
    """
    selected = list(selected_names)
    selected_set = set(selected)
    bound = {}
    plan = RegionPlan()

    for key, bound_name in region_bindings:
        if bound_name is None:
            plan.unbound.append(key)
        elif bound_name in selected_set:
            bound.setdefault(bound_name, []).append(key)
        else:
            plan.other_bound.append(key)

    for name in selected:
        keys = bound.get(name)
        if keys:
            plan.done.append(name)
            if len(keys) > 1:
                plan.duplicates[name] = list(keys)
        else:
            plan.to_create.append(name)

    return plan


# ---------------------------------------------------------------------------
# Element type choice
# ---------------------------------------------------------------------------

def find_name(names, target):
    """Index of the first name matching ``target``, or None.

    Matching ignores case and leading/trailing spaces, so "keyplan area "
    matches "Keyplan Area".  Used to find the default filled region type.
    """
    wanted = target.strip().upper()
    for i, name in enumerate(names):
        if name.strip().upper() == wanted:
            return i
    return None


def rank_by_frequency(items):
    """Return distinct items, most frequent first (ties keep first-seen order).

    Used to pick the text type: one result -> use it; several -> ask the
    user, offering the most common first; none -> use the document default.
    """
    counts = {}
    order = []
    for item in items:
        if item not in counts:
            counts[item] = 0
            order.append(item)
        counts[item] += 1
    return sorted(order, key=lambda it: (-counts[it], order.index(it)))


# ---------------------------------------------------------------------------
# Geometry (2D view-plane coordinates)
# ---------------------------------------------------------------------------

def dot(a, b):
    """Dot product of two 3-tuples."""
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def project_to_view(point, right, up):
    """Project a 3D point (x, y, z) onto the view plane as (u, v)."""
    return (dot(point, right), dot(point, up))


def merge_bounds(points_uv):
    """Bounding rectangle (min_u, min_v, max_u, max_v) of 2D points.

    Returns None when there are no points (empty view).
    """
    pts = list(points_uv)
    if not pts:
        return None
    us = [p[0] for p in pts]
    vs = [p[1] for p in pts]
    return (min(us), min(vs), max(us), max(vs))


def point_in_rect(point_uv, rect, tol=1e-9):
    """True when (u, v) lies inside or on rect (min_u, min_v, max_u, max_v)."""
    u, v = point_uv
    return (rect[0] - tol <= u <= rect[2] + tol and
            rect[1] - tol <= v <= rect[3] + tol)


def column_count(count, rows_per_column):
    """Number of columns needed to stack ``count`` regions."""
    if count <= 0:
        return 0
    return int(math.ceil(float(count) / rows_per_column))


def compute_slots(count, content_bounds, width, height, gap, clearance,
                  rows_per_column):
    """Lay out ``count`` rectangles in a block left of the existing content.

    Parameters
    ----------
    count           : number of regions to place
    content_bounds  : (min_u, min_v, max_u, max_v) of existing content,
                      or None for an empty view (origin is used instead)
    width, height   : region size (feet)
    gap             : space between neighbouring regions (feet)
    clearance       : space between the block and the content (feet)
    rows_per_column : rows before wrapping to the next column

    Slots fill top-to-bottom, then left-to-right; the first column is the
    leftmost one.  The block's right edge sits ``clearance`` left of the
    content and its top is aligned with the content's top.

    Returns a list of dicts, one per slot, with keys
    left, right, top, bottom, center (center is a (u, v) tuple).
    """
    if count <= 0:
        return []
    if rows_per_column < 1:
        raise ValueError("rows_per_column must be at least 1")

    if content_bounds is None:
        content_left, content_top = 0.0, 0.0
    else:
        content_left, content_top = content_bounds[0], content_bounds[3]

    ncols = column_count(count, rows_per_column)
    block_width = ncols * width + (ncols - 1) * gap
    x0 = content_left - clearance - block_width
    y0 = content_top

    slots = []
    for i in range(count):
        col = i // rows_per_column
        row = i % rows_per_column
        left = x0 + col * (width + gap)
        top = y0 - row * (height + gap)
        slots.append({
            "left": left,
            "right": left + width,
            "top": top,
            "bottom": top - height,
            "center": (left + width / 2.0, top - height / 2.0),
        })
    return slots
