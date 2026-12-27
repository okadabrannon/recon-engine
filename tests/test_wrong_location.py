"""Stock that moved between locations, reconciled by SKU + location."""
import pandas as pd
import pytest

from reconengine import ReconConfig, reconcile, render_excel, render_html

MOVED = "Possible wrong location"


def run(book, count, txns=None, match_on="sku_location", cost=10.0):
    """Reconcile {location: qty} dicts for one SKU. None is a blank quantity."""
    sys_df = pd.DataFrame([["X", loc, cost, q] for loc, q in book.items()],
                          columns=["sku", "location", "unit_cost", "system_qty"])
    cnt_df = pd.DataFrame([["X", loc, q] for loc, q in count.items()], columns=["sku", "location", "counted_qty"])
    txn_df = pd.DataFrame(txns, columns=["sku", "location", "qty"]) if txns else None
    return reconcile(sys_df, cnt_df, txn_df, ReconConfig(match_on=match_on))


def causes(res):
    return dict(zip(res.detail.location, res.detail.root_cause))


def evidence(res):
    return dict(zip(res.detail.location, res.detail.evidence))


def test_moved_stock_is_not_a_duplicate_posting():
    res = run({"Main": 10, "Overflow": 5}, {"Main": 5, "Overflow": 10})
    assert causes(res) == {"MAIN": MOVED, "OVERFLOW": MOVED}
    notes = evidence(res)
    assert "OVERFLOW +5" in notes["MAIN"] and "MAIN" not in notes["MAIN"]
    assert "MAIN -5" in notes["OVERFLOW"] and "OVERFLOW" not in notes["OVERFLOW"]


@pytest.mark.parametrize("book,count", [
    ({"Main": 10}, {"Main": 5}),
    ({"Main": 5}, {"Main": 10}),
    ({"Main": 10, "Overflow": 7}, {"Main": 5, "Overflow": 7}),   # the other location is accurate
    ({"Main": 10, "Overflow": 50}, {"Main": 5, "Overflow": 54}),  # nets to -1, not zero
    ({"Main": 10, "Overflow": 20}, {"Main": 5, "Overflow": 10}),  # both short
])
def test_real_duplicate_posting_keeps_its_label(book, count):
    assert causes(run(book, count))["MAIN"] == "Duplicate posting"


def test_offsets_in_a_different_sku_do_not_count():
    book = pd.DataFrame({"sku": ["X", "Y"], "location": ["A", "B"], "unit_cost": 10.0, "system_qty": [10, 5]})
    count = pd.DataFrame({"sku": ["X", "Y"], "location": ["A", "B"], "counted_qty": [5, 10]})
    res = reconcile(book, count, config=ReconConfig(match_on="sku_location"))
    assert set(res.detail.root_cause) == {"Duplicate posting"}


def test_evidence_names_every_other_location_with_a_variance():
    res = run({"A": 100, "B": 50, "C": 50, "D": 9}, {"A": 40, "B": 90, "C": 70, "D": 9})
    assert causes(res) == {"A": MOVED, "B": MOVED, "C": MOVED, "D": "Within tolerance"}
    notes = evidence(res)
    assert "B +40, C +20" in notes["A"] and "D" not in notes["A"]
    assert "A -60, C +20" in notes["B"]


def test_stock_counted_in_an_unbooked_location():
    res = run({"A": 10}, {"A": 6, "C": 4})
    assert causes(res) == {"A": MOVED, "C": MOVED}
    assert "C +4" in evidence(res)["A"] and "A -4" in evidence(res)["C"]


def test_unbooked_location_without_an_equal_shortage_stays_not_in_system():
    assert causes(run({"A": 10}, {"A": 7, "C": 4}))["C"] == "Not in system"


@pytest.mark.parametrize("book,count", [
    ({"A": 10, "B": 5, "C": 8}, {"A": 5, "B": 10}),              # C never counted
    ({"A": 10, "B": 5, "C": 8}, {"A": 5, "B": 10, "C": None}),   # C count blank
    ({"A": 10, "B": 5}, {"A": 5, "B": 10, "C": None}),           # blank count, unbooked location
    ({"A": 10, "B": 5, "C": None}, {"A": 5, "B": 10, "C": 8}),   # C book blank
])
def test_skus_with_an_unknown_quantity_are_skipped(book, count):
    got = causes(run(book, count))
    assert (got["A"], got["B"]) == ("Duplicate posting", "Duplicate posting")
    assert MOVED not in got.values()


def test_partly_blank_count_is_skipped():
    book = pd.DataFrame({"sku": "X", "location": ["A", "B"], "unit_cost": 10.0, "system_qty": [10, 5]})
    count = pd.DataFrame({"sku": "X", "location": ["A", "B", "B"], "counted_qty": [5, 10, None]})
    res = reconcile(book, count, config=ReconConfig(match_on="sku_location"))
    assert MOVED not in causes(res).values()


def test_empty_location_with_nothing_booked_does_not_block_the_label():
    """Book 0 and no count record is accurate, not uncounted."""
    res = run({"A": 10, "B": 5, "C": 0}, {"A": 5, "B": 10})
    assert causes(res) == {"A": MOVED, "B": MOVED, "C": "Within tolerance"}


def test_timing_is_checked_first():
    res = run({"A": 10, "B": 5}, {"A": 5, "B": 10}, txns=[["X", "A", 5]])
    assert causes(res) == {"A": "Timing / cut-off", "B": MOVED}


def test_timing_is_checked_first_in_an_unbooked_location():
    res = run({"A": 10}, {"A": 6, "C": 4}, txns=[["X", "C", 4]])
    assert causes(res) == {"A": MOVED, "C": "Timing / cut-off"}


def test_floating_point_noise_still_nets_to_zero():
    assert causes(run({"A": 0.3, "B": 0.1}, {"A": 0.1, "B": 0.3}, cost=1000)) == {"A": MOVED, "B": MOVED}


@pytest.mark.parametrize("book,count,expected", [
    ({"Main": 10, "Overflow": 5}, {"Main": 5, "Overflow": 10}, "Within tolerance"),
    ({"Main": 10}, {"Main": 4, "Overflow": 1}, "Duplicate posting"),
])
def test_default_mode_is_unchanged(book, count, expected):
    res = run(book, count, match_on="sku")
    assert list(res.detail.root_cause) == [expected]


def test_reports_show_the_label(tmp_path):
    res = run({"Main": 10, "Overflow": 5}, {"Main": 5, "Overflow": 10})
    assert list(res.by_cause.root_cause) == [MOVED]
    html = render_html(res, tmp_path / "r.html").read_text(encoding="utf-8")
    assert f'"{MOVED}": "#' in html  # has its own chart color
    render_excel(res, tmp_path / "r.xlsx")
