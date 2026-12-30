# -*- coding: utf-8 -*-
import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))

from key_plan_utils import (
    DEFAULT_PREFIXES,
    derive_label,
    has_prefix,
    natural_sort_key,
    build_param_entries,
    plan_regions,
    find_name,
    rank_by_frequency,
    project_to_view,
    merge_bounds,
    point_in_rect,
    column_count,
    compute_slots,
)

W = 2.5625 / 12.0
H = 0.25 / 12.0
GAP = 0.125 / 12.0
CLEARANCE = 0.5 / 12.0


def _sorted_labels(labels):
    return sorted(labels, key=natural_sort_key)


class TestDeriveLabel:
    def test_strips_area_with_space(self):
        assert derive_label("AREA A.1") == "A.1"

    def test_strips_sector_with_underscore(self):
        assert derive_label("Sector_3") == "3"

    def test_strips_zone_with_dash(self):
        assert derive_label("ZONE-B") == "B"

    def test_strips_colon_separator(self):
        assert derive_label("AREA: C") == "C"

    def test_strips_multiple_separators(self):
        assert derive_label("AREA _- D") == "D"

    def test_strips_key_plan_two_word_prefix(self):
        assert derive_label("KEY PLAN A") == "A"

    def test_strips_kp_prefix(self):
        assert derive_label("KP_2") == "2"

    def test_case_insensitive(self):
        assert derive_label("area b") == "b"

    def test_prefix_directly_followed_by_digit(self):
        assert derive_label("AREA1") == "1"

    def test_no_prefix_returns_name(self):
        assert derive_label("A") == "A"

    def test_number_only_name(self):
        assert derive_label("1") == "1"

    def test_prefix_inside_longer_word_not_stripped(self):
        assert derive_label("AREAS") == "AREAS"

    def test_kp_inside_word_not_stripped(self):
        assert derive_label("KPA") == "KPA"

    def test_prefix_only_falls_back_to_name(self):
        assert derive_label("AREA") == "AREA"

    def test_prefix_and_separator_only_falls_back(self):
        assert derive_label("AREA ") == "AREA"

    def test_prefix_not_at_start_kept(self):
        assert derive_label("North AREA A") == "North AREA A"

    def test_only_first_prefix_stripped(self):
        assert derive_label("AREA ZONE 1") == "ZONE 1"

    def test_custom_prefixes(self):
        assert derive_label("WING-East", prefixes=("WING",)) == "East"

    def test_custom_prefixes_replace_defaults(self):
        assert derive_label("AREA A", prefixes=("WING",)) == "AREA A"


class TestHasPrefix:
    def test_area_name_is_prefixed(self):
        assert has_prefix("AREA A") is True

    def test_plain_letter_not_prefixed(self):
        assert has_prefix("A") is False

    def test_toggle_param_not_prefixed(self):
        assert has_prefix("Show North Arrow") is False

    def test_bare_prefix_not_counted(self):
        assert has_prefix("AREA") is False

    def test_all_default_prefixes_recognised(self):
        for word in DEFAULT_PREFIXES:
            assert has_prefix(word + " X") is True


class TestNaturalSort:
    def test_single_letters_alphabetical(self):
        assert _sorted_labels(["C", "A", "B"]) == ["A", "B", "C"]

    def test_z_before_aa(self):
        assert _sorted_labels(["AA", "Z", "AB", "B"]) == ["B", "Z", "AA", "AB"]

    def test_numbers_numeric_not_text(self):
        assert _sorted_labels(["10", "2", "1"]) == ["1", "2", "10"]

    def test_dotted_numbers(self):
        assert _sorted_labels(["A.10", "A.2", "A.1"]) == ["A.1", "A.2", "A.10"]

    def test_parent_before_children(self):
        assert _sorted_labels(["A.1", "A", "B"]) == ["A", "A.1", "B"]

    def test_case_insensitive(self):
        assert _sorted_labels(["b", "A"]) == ["A", "b"]

    def test_mixed_digit_and_letter_runs_do_not_crash(self):
        # Python 3 cannot compare int to str; the tuple encoding must prevent it.
        result = _sorted_labels(["1", "A", "1A", "A1"])
        assert sorted(result) == sorted(["1", "A", "1A", "A1"])

    def test_digits_sort_before_letters(self):
        assert _sorted_labels(["A", "1"]) == ["1", "A"]

    def test_deterministic_tiebreak(self):
        assert _sorted_labels(["A1", "A.1"]) == _sorted_labels(["A.1", "A1"])

    def test_fifty_six_area_letters(self):
        letters = [chr(ord("A") + i) for i in range(26)]
        doubles = ["A" + chr(ord("A") + i) for i in range(26)]
        triples = ["BA", "BB", "BC", "BD"]
        expected = letters + doubles + triples
        shuffled = list(reversed(expected))
        assert _sorted_labels(shuffled) == expected


class TestBuildParamEntries:
    def test_rows_sorted_by_label(self):
        rows = build_param_entries(["AREA C", "AREA A", "AREA B"])
        assert [r["name"] for r in rows] == ["AREA A", "AREA B", "AREA C"]

    def test_row_has_label(self):
        rows = build_param_entries(["AREA A.1"])
        assert rows[0]["label"] == "A.1"

    def test_prefixed_rows_checked(self):
        rows = build_param_entries(["AREA A", "Show North Arrow"])
        checked = dict((r["name"], r["checked"]) for r in rows)
        assert checked == {"AREA A": True, "Show North Arrow": False}

    def test_unprefixed_area_name_listed_but_unchecked(self):
        rows = build_param_entries(["A"])
        assert rows[0]["label"] == "A"
        assert rows[0]["checked"] is False

    def test_mixed_naming_schemes_sorted_by_label(self):
        rows = build_param_entries(["SECTOR 2", "AREA 10", "ZONE 1"])
        assert [r["label"] for r in rows] == ["1", "2", "10"]

    def test_empty_input(self):
        assert build_param_entries([]) == []


class TestPlanRegions:
    def test_user_example_six_bound_fifty_new(self):
        names = ["AREA {0}".format(i) for i in range(1, 57)]
        bindings = [("r{0}".format(i), names[i]) for i in range(6)]
        plan = plan_regions(names, bindings)
        assert len(plan.done) == 6
        assert len(plan.to_create) == 50
        assert plan.to_create[0] == "AREA 7"
        assert plan.unbound == []

    def test_unbound_regions_collected(self):
        plan = plan_regions(["AREA A"], [("r1", None), ("r2", None)])
        assert plan.unbound == ["r1", "r2"]
        assert plan.to_create == ["AREA A"]

    def test_region_bound_to_unselected_param_kept(self):
        plan = plan_regions(["AREA A"], [("r1", "Show North Arrow")])
        assert plan.other_bound == ["r1"]
        assert plan.unbound == []
        assert plan.to_create == ["AREA A"]

    def test_duplicates_reported_and_not_recreated(self):
        plan = plan_regions(["AREA A"], [("r1", "AREA A"), ("r2", "AREA A")])
        assert plan.duplicates == {"AREA A": ["r1", "r2"]}
        assert plan.done == ["AREA A"]
        assert plan.to_create == []

    def test_single_binding_not_a_duplicate(self):
        plan = plan_regions(["AREA A"], [("r1", "AREA A")])
        assert plan.duplicates == {}

    def test_to_create_keeps_input_order(self):
        plan = plan_regions(["AREA B", "AREA A", "AREA C"], [("r1", "AREA A")])
        assert plan.to_create == ["AREA B", "AREA C"]

    def test_no_existing_regions(self):
        plan = plan_regions(["AREA A", "AREA B"], [])
        assert plan.to_create == ["AREA A", "AREA B"]
        assert plan.done == []

    def test_rerun_is_idempotent(self):
        names = ["AREA A", "AREA B"]
        first = plan_regions(names, [])
        bindings = [("r{0}".format(i), n) for i, n in enumerate(first.to_create)]
        second = plan_regions(names, bindings)
        assert second.to_create == []

    def test_accepts_generator(self):
        plan = plan_regions((n for n in ["AREA A"]), iter([]))
        assert plan.to_create == ["AREA A"]


class TestFindName:
    TYPES = ["Solid Black", "Keyplan Area", "Diagonal Up"]

    def test_exact_match(self):
        assert find_name(self.TYPES, "Keyplan Area") == 1

    def test_case_insensitive(self):
        assert find_name(self.TYPES, "KEYPLAN AREA") == 1

    def test_trims_spaces(self):
        assert find_name(["  Keyplan Area "], "Keyplan Area") == 0

    def test_no_match_returns_none(self):
        assert find_name(self.TYPES, "Key Plan Area") is None

    def test_empty_list(self):
        assert find_name([], "Keyplan Area") is None

    def test_first_match_wins(self):
        assert find_name(["keyplan area", "Keyplan Area"], "Keyplan Area") == 0


class TestRankByFrequency:
    def test_most_common_first(self):
        assert rank_by_frequency(["b", "a", "b", "c", "b", "a"]) == ["b", "a", "c"]

    def test_tie_keeps_first_seen_order(self):
        assert rank_by_frequency(["x", "y"]) == ["x", "y"]

    def test_single_type(self):
        assert rank_by_frequency(["t", "t", "t"]) == ["t"]

    def test_empty(self):
        assert rank_by_frequency([]) == []


class TestGeometryHelpers:
    def test_project_plan_view(self):
        assert project_to_view((3.0, 4.0, 9.0), (1, 0, 0), (0, 1, 0)) == (3.0, 4.0)

    def test_project_rotated_view(self):
        # Elevation looking north: right = +X, up = +Z
        assert project_to_view((3.0, 4.0, 9.0), (1, 0, 0), (0, 0, 1)) == (3.0, 9.0)

    def test_merge_bounds(self):
        assert merge_bounds([(1, 5), (-2, 3), (4, -1)]) == (-2, -1, 4, 5)

    def test_merge_bounds_empty_is_none(self):
        assert merge_bounds([]) is None

    def test_point_inside_rect(self):
        assert point_in_rect((0.5, 0.5), (0, 0, 1, 1)) is True

    def test_point_on_edge_counts(self):
        assert point_in_rect((1.0, 0.5), (0, 0, 1, 1)) is True

    def test_point_outside_rect(self):
        assert point_in_rect((1.5, 0.5), (0, 0, 1, 1)) is False

    def test_column_count(self):
        assert column_count(56, 14) == 4
        assert column_count(50, 14) == 4
        assert column_count(14, 14) == 1
        assert column_count(15, 14) == 2
        assert column_count(0, 14) == 0


class TestComputeSlots:
    CONTENT = (10.0, 2.0, 15.0, 8.0)   # min_u, min_v, max_u, max_v

    def _slots(self, count, bounds=CONTENT, rows=14):
        return compute_slots(count, bounds, W, H, GAP, CLEARANCE, rows)

    def test_zero_count(self):
        assert self._slots(0) == []

    def test_region_size(self):
        s = self._slots(1)[0]
        assert s["right"] - s["left"] == pytest.approx(W)
        assert s["top"] - s["bottom"] == pytest.approx(H)

    def test_single_column_right_edge_at_clearance(self):
        s = self._slots(1)[0]
        assert s["right"] == pytest.approx(10.0 - CLEARANCE)

    def test_top_aligned_with_content(self):
        assert self._slots(1)[0]["top"] == pytest.approx(8.0)

    def test_center_is_middle_of_rect(self):
        s = self._slots(1)[0]
        assert s["center"][0] == pytest.approx((s["left"] + s["right"]) / 2)
        assert s["center"][1] == pytest.approx((s["top"] + s["bottom"]) / 2)

    def test_rows_stack_downward(self):
        s = self._slots(3)
        assert s[1]["top"] == pytest.approx(s[0]["top"] - (H + GAP))
        assert s[2]["top"] == pytest.approx(s[0]["top"] - 2 * (H + GAP))
        assert s[1]["left"] == pytest.approx(s[0]["left"])

    def test_wraps_to_next_column(self):
        s = self._slots(15)
        assert s[14]["top"] == pytest.approx(s[0]["top"])
        assert s[14]["left"] == pytest.approx(s[0]["left"] + W + GAP)

    def test_whole_block_left_of_content(self):
        slots = self._slots(50)
        assert max(s["right"] for s in slots) == pytest.approx(10.0 - CLEARANCE)
        assert all(s["right"] < 10.0 for s in slots)

    def test_fifty_regions_use_four_columns(self):
        lefts = set(round(s["left"], 9) for s in self._slots(50))
        assert len(lefts) == 4

    def test_no_overlaps(self):
        slots = self._slots(30, rows=7)
        for i, a in enumerate(slots):
            for b in slots[i + 1:]:
                overlap_u = a["left"] < b["right"] - 1e-9 and b["left"] < a["right"] - 1e-9
                overlap_v = a["bottom"] < b["top"] - 1e-9 and b["bottom"] < a["top"] - 1e-9
                assert not (overlap_u and overlap_v)

    def test_empty_view_uses_origin(self):
        s = compute_slots(1, None, W, H, GAP, CLEARANCE, 14)[0]
        assert s["right"] == pytest.approx(-CLEARANCE)
        assert s["top"] == pytest.approx(0.0)

    def test_invalid_rows_per_column(self):
        with pytest.raises(ValueError):
            self._slots(3, rows=0)
