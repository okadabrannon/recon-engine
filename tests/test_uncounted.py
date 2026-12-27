"""Uncounted stock and blank book quantities stay out of the variance."""
import json

import pytest
from openpyxl import load_workbook

from reconengine import ReconConfig, reconcile, render_excel, render_html
from reconengine.cli import main

BOOK = "sku,location,unit_cost,system_qty\n"
COUNT = "sku,location,counted_qty\n"
# C: counted 10 short ($20). M: no count row ($150). B: blank count ($100).
# Q: blank book quantity. Z: nothing booked, nothing counted. OK: exact.
MIX_BOOK = BOOK + "C,A-01,2,100\nM,A-01,3,50\nB,A-01,1,100\nQ,A-01,9,\nZ,A-01,5,0\nOK,A-01,1,300\n"
MIX_COUNT = COUNT + "C,A-01,90\nB,A-01,\nQ,A-01,7\nOK,A-01,300\n"


@pytest.fixture
def paths(tmp_path):
    def write(book, count):
        b, c = tmp_path / "b.csv", tmp_path / "c.csv"
        b.write_text(book), c.write_text(count)
        return b, c
    return write


def test_variance_covers_counted_items_only(paths):
    s = reconcile(*paths(MIX_BOOK, MIX_COUNT)).summary
    assert (s["net_variance_value"], s["gross_variance_value"], s["net_variance_units"]) == (-20, 20, -10)
    assert (s["uncounted_skus"], s["uncounted_book_value"]) == (2, 250)
    assert s["blank_system_skus"] == 1


def test_uncounted_and_blank_book_are_still_exceptions(paths):
    s = reconcile(*paths(MIX_BOOK, MIX_COUNT)).summary
    assert s["exceptions"] == 4  # C, M, B, Q
    assert s["accuracy_pct"] == pytest.approx(2 / 6)


def test_dollar_accuracy_compares_counted_variance_with_counted_book(paths):
    s = reconcile(*paths(MIX_BOOK, MIX_COUNT)).summary
    assert s["book_value"] == 750 and s["counted_book_value"] == 500
    assert s["dollar_accuracy_pct"] == pytest.approx(1 - 20 / 500)


def test_uncounted_rows_have_no_variance(paths):
    d = reconcile(*paths(MIX_BOOK, MIX_COUNT)).detail.set_index("sku")
    cols = ["variance_qty", "variance_value", "variance_pct"]
    assert d.loc[["M", "B", "Q", "Z"], cols].isna().all().all()
    assert d.uncounted_value.dropna().to_dict() == {"M": 150, "B": 100}
    assert d.root_cause["Z"] == "Within tolerance"


def test_partly_counted_sku_reports_only_the_uncounted_remainder(paths):
    res = reconcile(*paths(BOOK + "X,A-01,2,1000\n", COUNT + "X,A-01,900\nX,B-01,\n"))
    assert res.summary["gross_variance_value"] == 0
    assert (res.summary["uncounted_skus"], res.summary["uncounted_book_value"]) == (1, 200)


@pytest.mark.parametrize("counted", [100, 160])
def test_partly_blank_book_is_out_of_the_variance(paths, counted):
    res = reconcile(*paths(BOOK + "X,A-01,1,100\nX,B-01,1,\n", COUNT + f"X,A-01,{counted}\n"))
    s = res.summary
    assert (s["gross_variance_value"], s["blank_system_skus"], s["exceptions"]) == (0, 1, 1)


def test_blank_book_without_a_count_is_in_both_counts(paths):
    s = reconcile(*paths(BOOK + "X,A-01,1,\n", COUNT + "Y,A-01,1\n")).summary
    assert (s["uncounted_skus"], s["uncounted_book_value"], s["blank_system_skus"]) == (1, 0, 1)


def test_dollar_accuracy_is_not_available_when_nothing_was_counted(paths, tmp_path, capsys):
    b, c = paths(BOOK + "X,A-01,1,10\n", COUNT + "X,A-01,\n")
    assert reconcile(b, c).summary["dollar_accuracy_pct"] is None
    assert main([str(b), str(c), "--out", str(tmp_path / "o")]) == 0
    assert "n/a" in capsys.readouterr().out


def test_cause_and_zone_tables_split_uncounted_value(paths):
    res = reconcile(*paths(MIX_BOOK, MIX_COUNT))
    row = res.by_cause.set_index("root_cause").loc["Not counted"]
    assert (row.skus, row.net_value, row.gross_value, row.uncounted_value) == (2, 0, 0, 250)
    zone = res.by_location.iloc[0]
    assert (zone.net_value, zone.uncounted_value) == (-20, 250)


def test_by_location_reports_uncounted_locations(paths):
    res = reconcile(*paths(BOOK + "X,A-01,1,10\nX,B-01,1,20\n", COUNT + "X,A-01,10\n"),
                    config=ReconConfig(match_on="sku_location"))
    assert (res.summary["uncounted_skus"], res.summary["uncounted_book_value"]) == (1, 20)
    assert res.summary["gross_variance_value"] == 0


def test_terminal_shows_uncounted_line_and_accuracy_basis(paths, tmp_path, capsys):
    b, c = paths(MIX_BOOK, MIX_COUNT)
    main([str(b), str(c), "--out", str(tmp_path / "o")])
    lines = capsys.readouterr().out.splitlines()

    def line(label):
        return next(x for x in lines if x.strip().startswith(label))
    assert "250" in line("Uncounted book value") and "2 SKUs" in line("Uncounted book value")
    assert "includes uncounted" in line("SKU accuracy")
    assert "counted items only" in line("Dollar accuracy")
    assert "1" in line("Blank system qty")


def test_excel_shows_uncounted_line_and_accuracy_basis(paths, tmp_path):
    res = reconcile(*paths(MIX_BOOK, MIX_COUNT))
    ws = load_workbook(render_excel(res, tmp_path / "r.xlsx"))["Summary"]
    got = {r[1]: r[2] for r in ws.iter_rows(values_only=True) if r[1]}
    assert got["Uncounted book value ($)"] == 250 and got["Uncounted SKUs"] == 2
    assert got["Net variance ($, counted only)"] == -20
    assert got["SKUs with a blank system qty"] == 1
    assert "SKU accuracy (includes uncounted)" in got and "Dollar accuracy (counted only)" in got


def test_html_carries_uncounted_figures(paths, tmp_path):
    res = reconcile(*paths(MIX_BOOK, MIX_COUNT))
    html = render_html(res, tmp_path / "r.html").read_text(encoding="utf-8")
    data = json.loads(html.split("const D = ")[1].split(";\n")[0])
    assert data["summary"]["uncounted_book_value"] == 250
    assert {r["sku"]: r["uncounted_value"] for r in data["rows"]}["M"] == 150
    for text in ("Uncounted book value", "Blank system qty", "includes uncounted", "counted items only"):
        assert text in html.split("<script>")[1].split("const S")[1]
