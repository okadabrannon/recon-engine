import pandas as pd
import pytest

from reconengine import ReconConfig, reconcile


def run(sys_rows, cnt_rows, txn_rows=None):
    sys_df = pd.DataFrame(sys_rows, columns=["sku", "description", "location", "uom", "unit_cost", "system_qty"])
    cnt_df = pd.DataFrame(cnt_rows, columns=["sku", "location", "counted_qty"])
    txn_df = pd.DataFrame(txn_rows, columns=["sku", "qty"]) if txn_rows else None
    res = reconcile(sys_df, cnt_df, txn_df, ReconConfig())
    return res, dict(zip(res.detail.sku, res.detail.root_cause))


def s(sku, qty, cost=10.0):
    return [sku, "item", "A-01", "EA", cost, qty]


def c(sku, qty):
    return [sku, "A-01", qty]


@pytest.mark.parametrize("book,counted,expected", [
    (100, 100, "Within tolerance"),
    (100, 99, "Within tolerance"),
    (100, 92, "Shrink / loss"),
    (100, 106, "Overage / unposted receipt"),
    (10, 120, "Unit-of-measure mismatch"),
    (154, 145, "Transposition error"),
    (50, 100, "Duplicate posting"),
    (100, 30, "Unexplained"),
])
def test_rules(book, counted, expected):
    _, causes = run([s("X", book)], [c("X", counted)])
    assert causes["X"] == expected


def test_not_counted_and_not_in_system():
    _, causes = run([s("A", 10)], [c("B", 5)])
    assert causes["A"] == "Not counted"
    assert causes["B"] == "Not in system"


def test_timing_matches_open_txn():
    _, causes = run([s("T", 100)], [c("T", 70)], [["T", 30]])
    assert causes["T"] == "Timing / cut-off"


def test_duplicate_count_lines_are_summed():
    res, causes = run([s("D", 40)], [c("D", 40), c("D", 40)])
    row = res.detail.set_index("sku").loc["D"]
    assert row.count_qty == 80 and row.count_lines == 2
    assert causes["D"] == "Duplicate posting"


def test_summary_values():
    res, _ = run([s("A", 100, 2.0), s("B", 50, 4.0)], [c("A", 90), c("B", 50)])
    sm = res.summary
    assert sm["skus_reviewed"] == 2
    assert sm["net_variance_value"] == pytest.approx(-20.0)
    assert sm["book_value"] == pytest.approx(400.0)
    assert sm["accuracy_pct"] == pytest.approx(0.5)


def test_sku_normalization():
    _, causes = run([s(" abc-1 ", 10)], [c("ABC-1", 10)])
    assert causes == {"ABC-1": "Within tolerance"}
