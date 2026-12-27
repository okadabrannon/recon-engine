"""Command line: `recon system.csv count.csv [--txns open.csv] [--out reports/]`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import ReconConfig
from .engine import reconcile
from .report_excel import render_excel
from .report_html import render_html

C = {"cyan": "\033[96m", "green": "\033[92m", "red": "\033[91m", "yellow": "\033[93m",
     "dim": "\033[2m", "bold": "\033[1m", "end": "\033[0m"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="recon", description="Reconcile a book inventory against a physical count.")
    p.add_argument("system", help="System / book on-hand export (CSV or XLSX)")
    p.add_argument("count", help="Physical / cycle count export (CSV or XLSX)")
    p.add_argument("--txns", help="Optional open transactions (in-transit, unposted) CSV or XLSX")
    p.add_argument("--out", default="reports", help="Output folder (default: reports)")
    p.add_argument("--qty-tol", type=float, default=0.02, help="Qty tolerance as a fraction (default 0.02)")
    p.add_argument("--value-tol", type=float, default=25.0, help="Dollar tolerance per SKU (default 25)")
    p.add_argument("--company", default="Blue Peak Intelligence", help="Name shown on the report")
    p.add_argument("--system-qty-col", default="system_qty", help="Qty column name in the system file")
    p.add_argument("--count-qty-col", default="counted_qty", help="Qty column name in the count file")
    p.add_argument("--by-location", action="store_true",
                   help="Reconcile each SKU in each location instead of netting locations together")
    p.add_argument("--version", action="version", version=f"recon-engine {__version__}")
    a = p.parse_args(argv)

    cfg = ReconConfig(qty_tolerance_pct=a.qty_tol, value_tolerance=a.value_tol, company=a.company,
                      match_on="sku_location" if a.by_location else "sku")
    cfg.system_columns["qty"] = a.system_qty_col
    cfg.count_columns["qty"] = a.count_qty_col

    try:
        res = reconcile(a.system, a.count, a.txns, cfg)
    except ValueError as e:
        print(f"recon: error: {e}", file=sys.stderr)
        return 2
    out = Path(a.out)
    sources = {"Book": Path(a.system).name, "Count": Path(a.count).name}
    if a.txns:
        sources["Open txns"] = Path(a.txns).name
    html = render_html(res, out / "recon_report.html", sources)
    xlsx = render_excel(res, out / "recon_report.xlsx")

    s, unit = res.summary, cfg.unit_label
    acc_c = C["green"] if s["accuracy_pct"] >= 0.95 else C["yellow"] if s["accuracy_pct"] >= 0.9 else C["red"]
    dollar_acc = "n/a" if s["dollar_accuracy_pct"] is None else f"{s['dollar_accuracy_pct']:.1%}"
    unc_c = C["yellow"] if s["uncounted_skus"] else ""
    net_c = C["red"] if s["net_variance_value"] < 0 else C["green"]
    print(f"\n  {C['cyan']}{C['bold']}▲ recon-engine{C['end']} {C['dim']}v{__version__}{C['end']}\n")
    print(f"  {unit + 's reviewed':<23}{s['skus_reviewed']:>8,}")
    print(f"  {unit + ' accuracy':<23}{acc_c}{s['accuracy_pct']:>8.1%}{C['end']}   {C['dim']}(includes uncounted {unit}s as exceptions){C['end']}")
    print(f"  Dollar accuracy    {dollar_acc:>12}   {C['dim']}(counted items only){C['end']}")
    print(f"  Net variance       {net_c}{s['net_variance_value']:>12,.0f}{C['end']}  USD   {C['dim']}(counted items only){C['end']}")
    print(f"  Gross variance     {s['gross_variance_value']:>12,.0f}  USD   {C['dim']}(counted items only){C['end']}")
    print(f"  Uncounted book value {unc_c}{s['uncounted_book_value']:>10,.0f}{C['end']}  USD   ({s['uncounted_skus']:,} {unit}{'' if s['uncounted_skus'] == 1 else 's'})")
    print(f"  Blank system qty   {s['blank_system_skus']:>12,}  {unit}s  {C['dim']}(variance unknown){C['end']}")
    print(f"  Exceptions         {s['exceptions']:>12,}   {C['dim']}({s['explained_pct']:.0%} of variance $ explained){C['end']}\n")
    for r in res.by_cause.itertuples():
        uncounted = r.root_cause == "Not counted"
        value, note = (r.uncounted_value, " uncounted, not in variance") if uncounted else (r.gross_value, "")
        print(f"  {C['dim']}•{C['end']} {r.root_cause:<28}{r.skus:>4} {unit}s  {value:>11,.0f} USD{C['dim']}{note}{C['end']}")
    if res.warnings:
        print(f"\n  {C['yellow']}Warnings{C['end']}")
        for w in res.warnings:
            print(f"  {C['yellow']}!{C['end']} {w}")
    print(f"\n  {C['green']}✓{C['end']} {html}\n  {C['green']}✓{C['end']} {xlsx}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
