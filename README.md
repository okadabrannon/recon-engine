<div align="center">

# ▲ recon-engine

**Fast, explainable inventory reconciliation.**
Book vs. physical count in seconds, with every variance traced to a likely root cause.

![Python](https://img.shields.io/badge/python-3.10%2B-38bdf8?style=flat-square)
![DuckDB](https://img.shields.io/badge/engine-DuckDB-fbbf24?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-34d399?style=flat-square)
[![CI](https://github.com/okadabrannon/recon-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/okadabrannon/recon-engine/actions/workflows/ci.yml)

### [▶ Open the live demo report](https://okadabrannon.github.io/recon-engine/)

<a href="https://okadabrannon.github.io/recon-engine/"><img src="docs/report-preview.svg" alt="recon-engine HTML report" width="960"></a>

</div>

---

## Why this exists

Most reconciliation tools stop at *"SKU 1119 is off by 5,522 units."* An auditor's real job starts there: **why** is it off?

`recon-engine` encodes the checks an experienced inventory auditor runs by hand, and it applies them to every SKU automatically:

| Root cause | What it catches |
|---|---|
| **Unit-of-measure mismatch** | Count is exactly 6×, 12×, 24×… the book (eaches counted vs. cases booked) |
| **Duplicate posting** | Exactly 2× (double count across lines, or a receipt posted twice) |
| **Transposition error** | 154 vs. 145: same digits, difference divisible by 9 |
| **Timing / cut-off** | Variance matches open in-transit or unposted transactions |
| **Possible wrong location** | With `--by-location`: a SKU is short in one location and over in another, and its variances net to exactly zero |
| **Not counted** | On the book, with no count record or a blank count (missed location or tag) |
| **Not in system** | Counted, with no book record (unrecorded receipt or SKU setup gap) |
| **Blank system qty** | Book quantity is empty, so the variance is unknown |
| **Shrink / loss** | Small shortages within a configurable threshold |
| **Overage / unposted receipt** | Small overages within a configurable threshold |
| **Unexplained** | Everything else, flagged for investigation |

Every exception also comes with a plain-English **evidence** note, so a manager can act on the report without reading SQL.

## Outputs

- **Interactive HTML report**: a single self-contained file with KPIs, an accuracy ring, root-cause and zone breakdowns, and a searchable, sortable, filterable exceptions table. Email it, open it offline or print it.
- **Formatted Excel workbook**: Summary, Exceptions, Root Causes, Locations and Full Detail sheets, with tables, number formats and data bars, ready for Power BI.
- **Terminal summary** for quick reads.

## Quick start

```bash
git clone https://github.com/okadabrannon/recon-engine.git
cd recon-engine
pip install -e .

python scripts/generate_sample_data.py   # seeded demo warehouse
recon sample_data/system_onhand.csv sample_data/physical_count.csv \
      --txns sample_data/open_transactions.csv --out reports
```

```
  ▲ recon-engine v0.1.0

  SKUs reviewed               426
  SKU accuracy              86.9%   (includes uncounted SKUs as exceptions)
  Dollar accuracy           92.4%   (counted items only)
  Net variance             96,198  USD   (counted items only)
  Gross variance          190,948  USD   (counted items only)
  Uncounted book value     48,157  USD   (5 SKUs)
  Blank system qty              0  SKUs  (variance unknown)
  Exceptions                   56   (95% of variance $ explained)

  ✓ reports/recon_report.html
  ✓ reports/recon_report.xlsx
```

## Use your own data

You need two CSV or Excel files:

| File | Required columns | Optional columns |
|---|---|---|
| System / book | `sku`, `system_qty` | `unit_cost`, `description`, `location`, `uom` |
| Physical count | `sku`, `counted_qty` | `location` |
| Open transactions *(optional)* | `sku`, `qty` | `location` (used with `--by-location`), anything else |

How values are read:

- **SKUs are text**, so `00123` and `123` stay separate. Excel numbers shown with leading zeros (a `00000` format) keep them too.
- **Quantities** can use thousands separators (`1,200`, quoted in CSV). Anything else that isn't a number stops the run with an error naming the file and row.
- **Blank is not zero.** A blank count is "Not counted" and a blank system quantity is "Blank system qty". Enter `0` when you mean zero. Neither is counted as variance (see [How variance is calculated](#how-variance-is-calculated)).
- **CSV files** can be UTF-8 or Windows-1252 (cp1252).

### Reconcile by location

By default all locations of a SKU are netted together, so 40 short in one bin and 40 over in another looks accurate. The report warns when that happens. To reconcile each SKU in each location instead (both files need `location`):

```bash
recon book.csv count.csv --by-location
```

In Python, use `ReconConfig(match_on="sku_location")`. Location codes must match between the files, ignoring case and surrounding spaces.

When a SKU's variances across its locations net to exactly zero, they are labeled "Possible wrong location", and the evidence note names the other locations. This includes stock counted in a location with no book record. SKUs with an uncounted or blank quantity in any location are skipped, because their total is unknown.

Warnings about offsetting locations, blank quantities and SKUs merged despite different capitalization appear in the terminal, both reports and `res.warnings`.

Different column names? Map them:

```bash
recon book.xlsx count.xlsx --system-qty-col on_hand --count-qty-col qty_counted --qty-tol 0.01 --value-tol 50
```

Or use it from Python, or in a notebook:

```python
from reconengine import reconcile, render_html, render_excel, ReconConfig

cfg = ReconConfig(qty_tolerance_pct=0.01, value_tolerance=50, company="Acme Distribution")
cfg.system_columns["qty"] = "on_hand"

res = reconcile("book.csv", "count.csv", open_txns="in_transit.csv", config=cfg)
print(res.summary)
res.by_cause            # pandas DataFrame
render_html(res, "out/report.html")
render_excel(res, "out/report.xlsx")
```

## How variance is calculated

Variance is `counted qty − system qty`, valued at unit cost, and covers **counted items only**.

| Figure | What it covers |
|---|---|
| **Net / gross variance** | Items with both a count and a complete system quantity |
| **Uncounted book value** | Book value of SKUs marked "Not counted", with the number of SKUs. If a SKU is short and only some of its count lines are blank, this is the part of the book the other lines don't cover |
| **Blank system qty** | Number of items with a blank system quantity on any line. Their variance is unknown, so they are left out |
| **SKU accuracy** | All items. Uncounted SKUs and blank system quantities count as exceptions |
| **Dollar accuracy** | Counted items only: 1 − gross variance ÷ the book value of those same items. Shown as n/a when nothing with book value was counted |

An item with neither a count nor a system quantity appears in both the uncounted and blank system counts.

> **Changed:** uncounted stock used to be included in net and gross variance as if it had been counted as 0, and dollar accuracy was measured against the full book value. In the sample data, net variance moved from $48,041 to $96,198, gross variance from $239,105 to $190,948 and dollar accuracy from 90.6% to 92.4%. The $48,157 difference is now reported as uncounted book value. Don't compare variance or dollar accuracy with reports made before this change.

## How it works

```
book.csv ─┐
          ├─► DuckDB  FULL OUTER JOIN + aggregation ─► variance per SKU ─► root-cause rules ─► HTML / Excel
count.csv ┘        (duplicate count lines summed)         (qty, $, %)       (ordered by evidence)
open_txns ─────────────────────────────────────────────────────┘
```

- **DuckDB** handles millions of rows on a laptop, with no database server to install.
- Rules run in order of how strong the evidence is, and the first match wins.
- A SKU is **accurate** only when it passes both the quantity and the dollar tolerance (defaults: ±2% and $25).

## Project layout

```
src/reconengine/
  loader.py        CSV / Excel reading and number parsing
  engine.py        DuckDB reconciliation + summaries
  rootcause.py     audit root-cause rules
  report_html.py   interactive HTML report
  report_excel.py  formatted Excel workbook
  cli.py           `recon` command
scripts/generate_sample_data.py   seeded demo warehouse with planted variances
tests/                            pytest suite
```

## Roadmap

- [ ] AI-written executive summary of the top variances (optional, via an LLM API key)
- [ ] Power BI template (.pbit) wired to the Excel output
- [ ] Count-to-count trend tracking across cycles
- [ ] ABC-weighted accuracy and recount recommendations
- [ ] Streamlit web app: drag in two files, get the report

## Need this run on your data?

Built by **Brannon Okada** of **Blue Peak Intelligence**, drawing on 8+ years of inventory control and audit work in distribution.

I offer fixed-price reconciliation reviews: send your book and count exports and get this report back, with a short findings memo.
📧 okadabrannon@gmail.com

---

<sub>MIT licensed. Sample data is synthetic.</sub>
