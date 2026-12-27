"""Formatted Excel workbook: Summary, Exceptions, Root Causes, Locations, Full Detail."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from .engine import ReconResult

NAVY = "0B1226"
ACCENT = "38BDF8"
WHITE = "FFFFFF"
MUTED = "64748B"
MONEY = '"$"#,##0;[Red]-"$"#,##0'
UNITS = '#,##0;[Red]-#,##0'
PCT = '0.0%'

HEADER_FONT = Font(name="Calibri", bold=True, color=WHITE, size=11)
HEADER_FILL = PatternFill("solid", fgColor=NAVY)
THIN = Side(style="thin", color="E2E8F0")


def _write_table(ws, df: pd.DataFrame, name: str, formats: dict[str, str], start_row: int = 1, widths=None):
    headers = list(df.columns)
    for j, h in enumerate(headers, 1):
        c = ws.cell(row=start_row, column=j, value=h)
        c.font, c.fill = HEADER_FONT, HEADER_FILL
        c.alignment = Alignment(vertical="center")
    for i, row in enumerate(df.itertuples(index=False), start_row + 1):
        for j, v in enumerate(row, 1):
            if isinstance(v, float) and pd.isna(v):
                v = None
            c = ws.cell(row=i, column=j, value=v.item() if hasattr(v, "item") else v)
            fmt = formats.get(headers[j - 1])
            if fmt:
                c.number_format = fmt
    end = start_row + max(len(df), 1)
    ref = f"A{start_row}:{get_column_letter(len(headers))}{end}"
    t = Table(displayName=name, ref=ref)
    t.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(t)
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
    for j, h in enumerate(headers, 1):
        w = (widths or {}).get(h) or min(max(len(str(h)) + 4, 12), 60)
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.sheet_view.showGridLines = False
    return ref


def render_excel(result: ReconResult, path: str | Path) -> Path:
    s, cfg = result.summary, result.config
    unit = cfg.unit_label
    wb = Workbook()

    # ---- Summary
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 42
    ws.column_dimensions["C"].width = 22
    ws["B2"] = cfg.company.upper()
    ws["B2"].font = Font(bold=True, color=ACCENT, size=10)
    ws["B3"] = cfg.title
    ws["B3"].font = Font(bold=True, size=20, color=NAVY)
    ws["B4"] = f"Tolerance: ±{cfg.qty_tolerance_pct:.0%} qty and ${cfg.value_tolerance:,.0f}"
    ws["B4"].font = Font(color=MUTED, italic=True)

    rows = [
        (f"{unit}s reviewed", s["skus_reviewed"], UNITS),
        (f"{unit}s within tolerance", s["skus_accurate"], UNITS),
        (f"{unit} accuracy (includes uncounted)", s["accuracy_pct"], PCT),
        ("Book value", s["book_value"], MONEY),
        ("Net variance ($, counted only)", s["net_variance_value"], MONEY),
        ("Gross variance ($, counted only)", s["gross_variance_value"], MONEY),
        ("Dollar accuracy (counted only)", "n/a" if s["dollar_accuracy_pct"] is None else s["dollar_accuracy_pct"], PCT),
        ("Uncounted book value ($)", s["uncounted_book_value"], MONEY),
        (f"Uncounted {unit}s", s["uncounted_skus"], UNITS),
        (f"{unit}s with a blank system qty", s["blank_system_skus"], UNITS),
        ("Exceptions (includes uncounted)", s["exceptions"], UNITS),
        ("Exception variance $ explained by rules", s["explained_pct"], PCT),
        ("Counted but not in system", s["not_in_system"], UNITS),
    ]
    for i, (label, val, fmt) in enumerate(rows, 6):
        a, b = ws.cell(row=i, column=2, value=label), ws.cell(row=i, column=3, value=val)
        b.number_format = fmt
        b.font = Font(bold=True, size=12, color=NAVY)
        b.alignment = Alignment(horizontal="right")
        for c in (a, b):
            c.border = Border(bottom=THIN)

    if result.warnings:
        top = 6 + len(rows) + 1
        ws.cell(row=top, column=2, value="Warnings").font = Font(bold=True, size=12, color="B45309")
        for i, text in enumerate(result.warnings, top + 1):
            ws.merge_cells(start_row=i, start_column=2, end_row=i, end_column=8)
            ws.cell(row=i, column=2, value=text).alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[i].height = 15 * (len(text) // 90 + 1)

    # ---- Exceptions
    d = result.detail
    exc = d[~d["within_tolerance"]][[
        "sku", "description", "location", "uom", "unit_cost", "system_qty", "count_qty",
        "variance_qty", "variance_pct", "variance_value", "uncounted_value", "root_cause", "evidence",
    ]].rename(columns=lambda c: c.replace("_", " ").title())
    ws = wb.create_sheet("Exceptions")
    fmts = {"Unit Cost": '"$"#,##0.00', "System Qty": UNITS, "Count Qty": UNITS,
            "Variance Qty": UNITS, "Variance Pct": PCT, "Variance Value": MONEY, "Uncounted Value": MONEY}
    _write_table(ws, exc, "Exceptions", fmts,
                 widths={"Description": 30, "Root Cause": 26, "Evidence": 70, "Sku": 14})
    if len(exc):
        col = get_column_letter(list(exc.columns).index("Variance Value") + 1)
        ws.conditional_formatting.add(f"{col}2:{col}{len(exc)+1}",
                                      DataBarRule(start_type="min", end_type="max", color="F87171"))

    # ---- Root causes
    ws = wb.create_sheet("Root Causes")
    rc = result.by_cause.rename(columns={"root_cause": "Root Cause", "skus": f"{unit}s", "net_units": "Net Units",
                                         "net_value": "Net $", "gross_value": "Gross $",
                                         "uncounted_value": "Uncounted $"})
    _write_table(ws, rc, "RootCauses", {"Net Units": UNITS, "Net $": MONEY, "Gross $": MONEY, "Uncounted $": MONEY},
                 widths={"Root Cause": 30})
    if len(rc):
        ws.conditional_formatting.add(f"E2:E{len(rc)+1}",
                                      DataBarRule(start_type="num", start_value=0, end_type="max", color=ACCENT))

    # ---- Locations
    ws = wb.create_sheet("Locations")
    loc = result.by_location.rename(columns={"location": "Location", "skus": f"{unit}s", "accurate_skus": f"Accurate {unit}s",
                                             "net_value": "Net $", "gross_value": "Gross $", "uncounted_value": "Uncounted $", "accuracy": "Accuracy"})
    _write_table(ws, loc, "Locations", {"Net $": MONEY, "Gross $": MONEY, "Uncounted $": MONEY, "Accuracy": PCT})

    # ---- Full detail
    ws = wb.create_sheet("Full Detail")
    full = d.drop(columns=["abs_value"]).rename(columns=lambda c: c.replace("_", " ").title())
    _write_table(ws, full, "FullDetail", {"Unit Cost": '"$"#,##0.00', "Variance Value": MONEY,
                                          "Variance Pct": PCT, "System Qty": UNITS, "Count Qty": UNITS,
                                          "Variance Qty": UNITS, "Uncounted Qty": UNITS, "Uncounted Value": MONEY},
                 widths={"Evidence": 70, "Description": 30})

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
