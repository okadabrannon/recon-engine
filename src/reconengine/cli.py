"""Command line: `recon system.csv count.csv [--txns open.csv] [--out reports/]`."""
from __future__ import annotations

import argparse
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
    p.add_argument("--version", action="version", version=f"recon-engine {__version__}")
    a = p.parse_args(argv)

    cfg = ReconConfig(qty_tolerance_pct=a.qty_tol, value_tolerance=a.value_tol, company=a.company)
    cfg.system_columns["qty"] = a.system_qty_col
    cfg.count_columns["qty"] = a.count_qty_col

    res = reconcile(a.system, a.count, a.txns, cfg)
    out = Path(a.out)
    sources = {"Book": Path(a.system).name, "Count": Path(a.count).name}
    if a.txns:
        sources["Open txns"] = Path(a.txns).name
    html = render_html(res, out / "recon_report.html", sources)
    xlsx = render_excel(res, out / "recon_report.xlsx")

    s = res.summary
    acc_c = C["green"] if s["accuracy_pct"] >= 0.95 else C["yellow"] if s["accuracy_pct"] >= 0.9 else C["red"]
    net_c = C["red"] if s["net_variance_value"] < 0 else C["green"]
    print(f"\n  {C['cyan']}{C['bold']}▲ recon-engine{C['end']} {C['dim']}v{__version__}{C['end']}\n")
    print(f"  SKUs reviewed      {s['skus_reviewed']:>12,}")
    print(f"  SKU accuracy       {acc_c}{s['accuracy_pct']:>12.1%}{C['end']}")
    print(f"  Dollar accuracy    {s['dollar_accuracy_pct']:>12.1%}")
    print(f"  Net variance       {net_c}{s['net_variance_value']:>12,.0f}{C['end']}  USD")
    print(f"  Gross variance     {s['gross_variance_value']:>12,.0f}  USD")
    print(f"  Exceptions         {s['exceptions']:>12,}   {C['dim']}({s['explained_pct']:.0%} of $ explained){C['end']}\n")
    for r in res.by_cause.itertuples():
        print(f"  {C['dim']}•{C['end']} {r.root_cause:<28}{r.skus:>4} SKUs  {r.gross_value:>11,.0f} USD")
    print(f"\n  {C['green']}✓{C['end']} {html}\n  {C['green']}✓{C['end']} {xlsx}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
