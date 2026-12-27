"""Input handling and SKU + location matching, exercised through real files."""
import math

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

from reconengine import ReconConfig, reconcile, render_excel, render_html
from reconengine.cli import main

BOOK = "sku,location,unit_cost,system_qty\n"
COUNT = "sku,location,counted_qty\n"


@pytest.fixture
def files(tmp_path):
    """Write book/count/txn text to CSV files and return their paths."""
    def write(book, count, txns=None, encoding="utf-8"):
        paths = []
        for name, text in (("book", book), ("count", count), ("txns", txns)):
            if text is not None:
                p = tmp_path / f"{name}.csv"
                p.write_bytes(text.encode(encoding))
                paths.append(p)
        return paths
    return write


def xlsx(path, rows, formats=None):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    for cell, fmt in (formats or {}).items():
        wb.active[cell].number_format = fmt
    wb.save(path)
    return path


def by_sku(res):
    return res.detail.set_index("sku")


def warned(res, *parts):
    return any(all(p in w for p in parts) for w in res.warnings)


# ---- 1. SKUs are text

def test_csv_skus_keep_leading_zeros(files):
    res = reconcile(*files(BOOK + "00123,A-01,1,10\n123,A-01,1,20\n", COUNT + "00123,A-01,10\n123,A-01,20\n"))
    assert by_sku(res).system_qty.to_dict() == {"00123": 10, "123": 20}


def test_csv_skus_that_look_like_nulls_or_numbers_are_kept(files):
    res = reconcile(*files(BOOK + "NA,A-01,1,10\n1E5,A-01,1,20\n", COUNT + "NA,A-01,10\n1E5,A-01,20\n"))
    assert set(res.detail.sku) == {"NA", "1E5"}


def test_excel_skus_keep_leading_zeros(tmp_path):
    book = xlsx(tmp_path / "b.xlsx", [["sku", "system_qty"], ["00123", 10], ["NA", 5]])
    count = xlsx(tmp_path / "c.xlsx", [["sku", "counted_qty"], ["00123", 10], ["NA", 5]])
    assert set(reconcile(book, count).detail.sku) == {"00123", "NA"}


def test_excel_zero_padded_number_format_matches_text_sku(tmp_path):
    """Excel often stores 00123 as the number 123 with a 00000 format."""
    book = xlsx(tmp_path / "b.xlsx", [["sku", "system_qty"], [123, 10], [456, 5]], {"A2": "00000"})
    count = xlsx(tmp_path / "c.xlsx", [["sku", "counted_qty"], ["00123", 10], ["456", 5]])
    res = reconcile(book, count)
    assert set(res.detail.sku) == {"00123", "456"}
    assert res.summary["exceptions"] == 0


# ---- 2. Quantities

def test_thousands_separators_are_accepted(files):
    book, count, txns = files(BOOK + 'X,A-01,"1,000.50","1,200"\n', COUNT + 'X,A-01," 1,100 "\n', 'sku,qty\nX,"1,000"\n')
    row = by_sku(reconcile(book, count, txns)).loc["X"]
    assert (row.system_qty, row.count_qty, row.open_txn_qty, row.unit_cost) == (1200, 1100, 1000, 1000.5)


@pytest.mark.parametrize("bad", ["abc", "12 ea", "1,20", "N/A", "inf", "(5)"])
def test_non_numeric_quantity_names_file_row_and_value(files, bad):
    # The blank line means the bad value sits on row 4 of the file.
    paths = files(BOOK + "X,A-01,1,10\n", COUNT + f'X,A-01,10\n\nY,A-01,"{bad}"\n')
    with pytest.raises(ValueError) as e:
        reconcile(*paths)
    for part in ("Count file", "row 4", "Y", repr(bad)):
        assert part in str(e.value)


def test_non_numeric_quantity_in_excel_names_row(tmp_path):
    book = xlsx(tmp_path / "b.xlsx", [["sku", "system_qty"], ["X", 10], ["Y", "ten"]])
    count = xlsx(tmp_path / "c.xlsx", [["sku", "counted_qty"], ["X", 10]])
    with pytest.raises(ValueError, match="System file, row 3.*'ten'"):
        reconcile(book, count)


def test_unquoted_thousands_separator_is_an_error_not_a_shifted_row(files):
    with pytest.raises(ValueError, match="more columns than the header"):
        reconcile(*files(BOOK + "X,A-01,1,1200\n", "sku,counted_qty\nX,1,200\n"))


def test_cli_reports_bad_quantity_without_traceback(files, tmp_path, capsys):
    book, count = files(BOOK + "X,A-01,1,10\n", COUNT + "X,A-01,oops\n")
    assert main([str(book), str(count), "--out", str(tmp_path / "out")]) == 2
    assert "row 2" in capsys.readouterr().err


# ---- 3. Blanks

@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_count_is_not_counted(files, blank):
    res = reconcile(*files(BOOK + "X,A-01,1,10\nY,A-01,1,10\n", COUNT + f"X,A-01,{blank}\nY,A-01,0\n"))
    d = by_sku(res)
    assert d.root_cause["X"] == "Not counted" and math.isnan(d.count_qty["X"])
    assert d.root_cause["Y"] != "Not counted" and d.count_qty["Y"] == 0
    assert res.summary["missing_from_count"] == 1
    assert warned(res, "blank", "X")


def test_blank_count_with_zero_book_is_not_counted(files):
    res = reconcile(*files(BOOK + "X,A-01,1,0\n", COUNT + "X,A-01,\n"))
    assert by_sku(res).root_cause["X"] == "Not counted"


def test_shortage_with_a_blank_count_line_is_not_counted_rather_than_a_loss(files):
    res = reconcile(*files(BOOK + "X,A-01,1,1000\n", COUNT + "X,A-01,900\nX,B-01,\n"))
    row = by_sku(res).loc["X"]
    assert row.root_cause == "Not counted" and row.count_qty == 900 and row.count_lines == 1


def test_blank_system_quantity_is_flagged(files):
    res = reconcile(*files(BOOK + "X,A-01,5,\n", COUNT + "X,A-01,10\n"))
    row = by_sku(res).loc["X"]
    assert row.root_cause == "Blank system qty"
    assert math.isnan(row.system_qty) and math.isnan(row.variance_value)
    assert res.summary["net_variance_value"] == 0
    assert warned(res, "System file", "blank", "X")


def test_partly_blank_system_quantity_is_flagged(files):
    res = reconcile(*files(BOOK + "X,A-01,1,100\nX,B-01,1,\n", COUNT + "X,A-01,100\nX,B-01,60\n"))
    assert by_sku(res).root_cause["X"] == "Blank system qty"


def test_blanks_render_as_blanks(files, tmp_path):
    res = reconcile(*files(BOOK + "X,A-01,5,\nY,A-01,1,10\n", COUNT + "X,A-01,10\nY,A-01,\n"))
    ws = load_workbook(render_excel(res, tmp_path / "r.xlsx"))["Exceptions"]
    rows = [dict(zip([c.value for c in ws[1]], [c.value for c in r])) for r in ws.iter_rows(min_row=2)]
    got = {r["Sku"]: (r["System Qty"], r["Count Qty"]) for r in rows}
    assert got == {"X": (None, 10), "Y": (10, None)}
    assert "NaN" not in render_html(res, tmp_path / "r.html").read_text(encoding="utf-8").split("const D = ")[1].split("\n")[0]


# ---- 4. SKU + location

OFFSET_BOOK = BOOK + "X,A-01,2,100\nX,B-01,2,100\nZ,A-01,1,50\n"
OFFSET_COUNT = COUNT + "X,A-01,60\nX,b-01 ,140\nZ,A-01,50\n"


def test_default_mode_warns_when_locations_offset(files):
    res = reconcile(*files(OFFSET_BOOK, OFFSET_COUNT))
    assert by_sku(res).root_cause["X"] == "Within tolerance"
    assert warned(res, "offset", "X", "A-01 -40", "B-01 +40")
    assert not warned(res, "offset", "Z")


def test_default_mode_warns_when_stock_was_counted_in_another_location(files):
    res = reconcile(*files(BOOK + "X,A-01,1,10\n", COUNT + "X,C-01,10\n"))
    assert warned(res, "offset", "X")


@pytest.mark.parametrize("count", [COUNT + "X,A-01,60\nX,B-01,90\n",      # both short
                                   COUNT + "X,A-01,\nX,B-01,140\n",       # A-01 unknown
                                   "sku,counted_qty\nX,200\n"])           # no locations
def test_no_offset_warning_without_known_opposite_variances(files, count):
    res = reconcile(*files(BOOK + "X,A-01,2,100\nX,B-01,2,100\n", count))
    assert not warned(res, "offset")


def test_reconcile_by_location(files):
    res = reconcile(*files(OFFSET_BOOK, OFFSET_COUNT), config=ReconConfig(match_on="sku_location"))
    var = res.detail.set_index(["sku", "location"]).variance_qty.to_dict()
    assert var == {("X", "A-01"): -40, ("X", "B-01"): 40, ("Z", "A-01"): 0}
    assert res.summary["exceptions"] == 2
    assert not warned(res, "offset")


def test_by_location_values_stock_found_in_an_unbooked_location(files):
    res = reconcile(*files(BOOK + "X,A-01,5,10\n", COUNT + "X,A-01,10\nX,C-01,4\n"),
                    config=ReconConfig(match_on="sku_location"))
    row = res.detail.set_index("location").loc["C-01"]
    assert row.root_cause == "Not in system" and "other location" in row.evidence
    assert row.variance_value == 20


def test_by_location_uses_sku_level_open_txn_only_once(files):
    paths = files(BOOK + "X,A-01,1,100\nX,B-01,1,100\n", COUNT + "X,A-01,70\nX,B-01,70\n", "sku,qty\nX,30\n")
    res = reconcile(*paths, config=ReconConfig(match_on="sku_location"))
    assert (res.detail.root_cause == "Timing / cut-off").sum() == 1


def test_by_location_matches_open_txn_location_when_given(files):
    paths = files(BOOK + "X,A-01,1,100\nX,B-01,1,100\n", COUNT + "X,A-01,70\nX,B-01,70\n",
                  "sku,location,qty\nX,B-01,30\n")
    res = reconcile(*paths, config=ReconConfig(match_on="sku_location"))
    assert res.detail.set_index("location").open_txn_qty.to_dict() == {"A-01": 0, "B-01": 30}


def test_by_location_requires_location_in_both_files(files):
    with pytest.raises(ValueError, match="Count file.*location"):
        reconcile(*files(BOOK + "X,A-01,1,1\n", "sku,counted_qty\nX,1\n"), config=ReconConfig(match_on="sku_location"))


def test_unknown_match_on_is_rejected(files):
    with pytest.raises(ValueError, match="match_on"):
        reconcile(*files(BOOK + "X,A-01,1,1\n", COUNT + "X,A-01,1\n"), config=ReconConfig(match_on="bin"))


def test_cli_by_location_and_warnings(files, tmp_path, capsys):
    args = [str(p) for p in files(OFFSET_BOOK, OFFSET_COUNT)] + ["--out", str(tmp_path / "out")]
    assert main(args) == 0
    assert "offset" in capsys.readouterr().out
    assert "offset" in (tmp_path / "out" / "recon_report.html").read_text(encoding="utf-8")
    ws = load_workbook(tmp_path / "out" / "recon_report.xlsx")["Summary"]
    assert any("offset" in str(c.value) for row in ws for c in row)
    assert main(args + ["--by-location"]) == 0
    assert "SKU-locations reviewed" in capsys.readouterr().out


# ---- 5. Capitalization

def test_warns_when_skus_differing_only_by_case_are_merged(files):
    res = reconcile(*files(BOOK + "abc,A-01,1,10\nABC,A-01,1,5\nOK,A-01,1,1\n", COUNT + "ABC,A-01,15\nOK,A-01,1\n"))
    assert by_sku(res).system_qty["ABC"] == 15
    assert warned(res, "capitalization", "ABC", "abc")
    assert not warned(res, "OK")


def test_warns_when_case_differs_between_files(files):
    assert warned(reconcile(*files(BOOK + "abc,A-01,1,10\n", COUNT + "ABC,A-01,10\n")), "capitalization", "abc")


def test_no_case_warning_for_whitespace_only_differences(files):
    assert reconcile(*files(BOOK + " ABC ,A-01,1,10\n", COUNT + "ABC,A-01,10\n")).warnings == []


# ---- 6. Encodings

def test_cp1252_csv_is_read(files):
    book = "sku,description,location,unit_cost,system_qty\nCAFÉ-1,½” hose – 5€,A-01,1,10\n"
    res = reconcile(*files(book, COUNT + "CAFÉ-1,A-01,10\n", encoding="cp1252"))
    assert by_sku(res).description.to_dict() == {"CAFÉ-1": "½” hose – 5€"}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_utf8_csv_is_still_read_as_utf8(files, encoding):
    res = reconcile(*files(BOOK + "CAFÉ-1,A-01,1,10\n", COUNT + "CAFÉ-1,A-01,10\n", encoding=encoding))
    assert list(res.detail.sku) == ["CAFÉ-1"]


def test_no_offset_warning_from_floating_point_noise(files):
    res = reconcile(*files(BOOK + "X,A-01,1,0.3\nX,B-01,1,5\n", COUNT + "X,A-01,0.1\nX,A-01,0.2\nX,B-01,4\n"))
    assert not warned(res, "offset")
