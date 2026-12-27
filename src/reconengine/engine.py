"""Core reconciliation engine.

Joins a system (book) inventory export against a physical count with DuckDB,
computes unit and dollar variances, and classifies each variance into an
audit root-cause bucket.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from .config import ReconConfig
from .loader import examples, load, null_text, parse_numbers
from .rootcause import classify


@dataclass
class ReconResult:
    detail: pd.DataFrame
    summary: dict
    by_cause: pd.DataFrame
    by_location: pd.DataFrame
    config: ReconConfig = field(default_factory=ReconConfig)
    warnings: list[str] = field(default_factory=list)


def _normalize(df: pd.DataFrame, mapping: dict[str, str], file: str) -> pd.DataFrame:
    df = df.rename(columns={v: k for k, v in mapping.items() if v in df.columns})
    missing = {"sku", "qty"} - set(df.columns)
    if missing:
        raise ValueError(f"{file} file is missing required columns: {sorted(missing)}")
    df["sku_raw"] = df["sku"].astype(str).str.strip()
    df["sku"] = df["sku_raw"].str.upper()
    df["qty"] = parse_numbers(df, "qty", file, "quantity")
    for col in ("description", "location", "uom"):
        df[col] = null_text(df[col]) if col in df.columns else None
    if "unit_cost" in df.columns:
        df["unit_cost"] = null_text(df["unit_cost"])
        df["unit_cost"] = parse_numbers(df, "unit_cost", file, "unit cost")
    else:
        df["unit_cost"] = float("nan")
    # Location as a matching key: same clean-up as SKUs, '' when blank.
    df["loc_key"] = df["location"].astype(object).where(df["location"].notna(), "").astype(str).str.strip().str.upper()
    return df


def _input_warnings(files: dict[str, pd.DataFrame]) -> list[str]:
    """Problems in the source rows that the totals alone would hide."""
    out = []
    effects = {
        "System": 'Their book quantity is unknown, so they are flagged and left out of the variance.',
        "Count": 'They are treated as "Not counted", not as 0. '
                 "Their stock is reported as uncounted book value, not as variance.",
        "Open transactions": "These rows are ignored.",
    }
    for file, df in files.items():
        blank = df[df["qty"].isna()]
        if len(blank):
            rows = [f"{sku} (row {i})" for i, sku in zip(blank.index, blank["sku"])]
            out.append(f"{file} file: {len(blank):,} row(s) with a blank quantity: {examples(rows)}. {effects[file]}")

    spellings = pd.concat([df[["sku", "sku_raw"]] for df in files.values()]).drop_duplicates()
    spellings = spellings[spellings.duplicated("sku", keep=False)]
    if len(spellings):
        groups = [" / ".join(sorted(g)) for _, g in spellings.groupby("sku")["sku_raw"]]
        out.append(f"{len(groups):,} SKU(s) had spellings that differ only by capitalization and were merged: {examples(groups)}.")
    return out


def _offset_warning(con: duckdb.DuckDBPyConnection) -> str | None:
    """SKUs whose location variances cancel out in the SKU total.

    Only SKUs with a location on every row qualify, and locations with a blank
    quantity are left out because their variance is unknown.
    """
    rows = con.execute(
        """
        WITH lines AS (
            SELECT sku, loc_key, -qty AS qty, qty IS NULL AS is_blank FROM sys_raw
            UNION ALL
            SELECT sku, loc_key, qty, qty IS NULL FROM cnt_raw
        ),
        by_loc AS (
            SELECT sku, loc_key, round(sum(qty), 6) AS var FROM lines
            WHERE sku IN (SELECT sku FROM sys_raw) AND sku IN (SELECT sku FROM cnt_raw)
              AND sku NOT IN (SELECT sku FROM lines WHERE loc_key = '')
            GROUP BY sku, loc_key HAVING NOT bool_or(is_blank)
        )
        SELECT sku, list(loc_key ORDER BY abs(var) DESC, loc_key) FILTER (var <> 0) AS locs,
               list(var ORDER BY abs(var) DESC, loc_key) FILTER (var <> 0) AS vars
        FROM by_loc GROUP BY sku HAVING min(var) < 0 AND max(var) > 0
        ORDER BY sum(abs(var)) - abs(sum(var)) DESC, sku
        """
    ).fetchall()
    if not rows:
        return None
    found = []
    for sku, locs, variances in rows:
        parts = [f"{loc} {v:+,.10g}" for loc, v in zip(locs, variances)]
        found.append(f"{sku} ({', '.join(parts[:4])}{', ...' if len(parts) > 4 else ''})")
    return (f"{len(rows):,} SKU(s) have location variances that offset each other, so the SKU totals understate them: "
            f"{examples(found)}. Reconcile by SKU + location (--by-location) to see each one.")


def _moved_stock(detail: pd.DataFrame) -> pd.Series:
    """For SKU + location rows, the other locations that cancel out this one's variance.

    Text like "OVERFLOW +5" when the SKU's variances net to exactly zero with at least one
    short and one over, otherwise ''. A SKU with any unknown quantity is left out.
    """
    var = detail["variance_qty"].where(detail["blank_count_lines"].eq(0))
    # Nothing booked and no count record is an empty location, not an uncounted one.
    empty = (~detail["in_count"] & detail["system_qty"].eq(0)
             & detail["blank_count_lines"].eq(0) & detail["blank_system_lines"].eq(0))
    var = var.mask(empty, 0.0)
    skus = var.groupby(detail["sku"])
    # Rounding only removes floating-point noise, as in _offset_warning.
    moved = (skus.transform("count").eq(skus.transform("size")) & skus.transform("sum").round(6).eq(0)
             & skus.transform("min").round(6).lt(0) & skus.transform("max").round(6).gt(0)
             & var.round(6).ne(0))

    out = pd.Series("", index=detail.index, dtype=object)
    rows = detail[moved]
    for _, group in rows.groupby("sku"):
        parts = {i: f"{loc if isinstance(loc, str) and loc else '(no location)'} {v:+,.10g}"
                 for i, loc, v in zip(group.index, group["location"], group["variance_qty"].round(6))}
        for i in parts:
            out[i] = ", ".join(text for j, text in parts.items() if j != i)
    return out


def reconcile(
    system: str | Path | pd.DataFrame,
    count: str | Path | pd.DataFrame,
    open_txns: str | Path | pd.DataFrame | None = None,
    config: ReconConfig | None = None,
) -> ReconResult:
    cfg = config or ReconConfig()

    if cfg.match_on not in ("sku", "sku_location"):
        raise ValueError(f"match_on must be 'sku' or 'sku_location', not {cfg.match_on!r}")
    by_loc = cfg.match_on == "sku_location"

    files = {"System": _normalize(load(system), cfg.system_columns, "System"),
             "Count": _normalize(load(count), cfg.count_columns, "Count")}
    if by_loc:
        for file, df in files.items():
            if not df["loc_key"].ne("").any():
                raise ValueError(f"{file} file has no location column (or it is empty). "
                                 "Reconciling by SKU + location needs one in both files.")
    if open_txns is not None:
        files["Open transactions"] = _normalize(load(open_txns), cfg.txn_columns, "Open transactions")
    warnings = _input_warnings(files)

    sys_df, cnt_df = files["System"], files["Count"]
    txn_df = files.get("Open transactions", sys_df.iloc[:0])
    # Without a location on every open transaction, they can only be matched by SKU.
    txn_by_loc = by_loc and len(txn_df) > 0 and bool(txn_df["loc_key"].ne("").all())

    con = duckdb.connect()
    con.register("sys_raw", sys_df)
    con.register("cnt_raw", cnt_df)
    con.register("txn_raw", txn_df)

    if not by_loc:
        offset = _offset_warning(con)
        if offset:
            warnings.append(offset)

    # `loc` is the location key when matching by SKU + location, otherwise always ''.
    # A quantity is NULL when it is unknown: never counted, or blank in the system file.
    loc, txn_loc = ("loc_key" if on else "''" for on in (by_loc, txn_by_loc))
    detail = con.execute(
        f"""
        WITH sys AS (
            SELECT sku, {loc}                      AS loc,
                   any_value(description)          AS description,
                   any_value(location)             AS location,
                   any_value(uom)                  AS uom,
                   max(unit_cost)                  AS unit_cost,
                   sum(qty)                        AS system_qty,
                   count(*) - count(qty)           AS blank_system_lines
            FROM sys_raw GROUP BY ALL
        ),
        item AS (
            SELECT sku, any_value(description) AS description, any_value(uom) AS uom, max(unit_cost) AS unit_cost
            FROM sys_raw GROUP BY sku
        ),
        cnt AS (
            SELECT sku, {loc} AS loc, any_value(location) AS count_location,
                   sum(qty) AS count_qty, count(qty) AS count_lines,
                   count(*) - count(qty) AS blank_count_lines
            FROM cnt_raw GROUP BY ALL
        ),
        txn AS (SELECT sku, {txn_loc} AS loc, sum(qty) AS open_txn_qty FROM txn_raw GROUP BY ALL),
        joined AS (
            SELECT
                coalesce(s.sku, c.sku)                         AS sku,
                coalesce(s.loc, c.loc)                         AS loc,
                coalesce(s.description, i.description)         AS description,
                coalesce(s.location, c.count_location)         AS location,
                coalesce(s.uom, i.uom)                         AS uom,
                coalesce(s.unit_cost, i.unit_cost, 0)          AS unit_cost,
                CASE WHEN s.sku IS NULL THEN 0 ELSE s.system_qty END AS system_qty,
                c.count_qty,
                coalesce(c.count_lines, 0)                     AS count_lines,
                coalesce(c.blank_count_lines, 0)               AS blank_count_lines,
                coalesce(s.blank_system_lines, 0)              AS blank_system_lines,
                s.sku IS NOT NULL                              AS in_system,
                coalesce(c.count_lines, 0) > 0                 AS in_count,
                i.sku IS NOT NULL                              AS sku_in_system
            FROM sys s
            FULL OUTER JOIN cnt c ON s.sku = c.sku AND s.loc = c.loc
            LEFT JOIN item i ON i.sku = coalesce(s.sku, c.sku)
        ),
        varied AS (
            -- NULL when either side is unknown.
            SELECT *, CASE WHEN blank_system_lines = 0 THEN count_qty - system_qty END AS variance_qty,
                   variance_qty * unit_cost AS variance_value
            FROM joined
        ),
        matched AS (
            -- A SKU-level open quantity can explain only one location: the closest match.
            SELECT v.*, t.open_txn_qty AS txn_qty,
                   row_number() OVER (PARTITION BY v.sku, t.loc
                                      ORDER BY abs(abs(v.variance_qty) - abs(t.open_txn_qty)), v.loc) AS txn_rank
            FROM varied v
            LEFT JOIN txn t ON t.sku = v.sku AND t.loc = {"v.loc" if txn_by_loc else "''"}
        )
        SELECT sku, CAST(description AS VARCHAR) AS description, CAST(location AS VARCHAR) AS location, CAST(uom AS VARCHAR) AS uom, unit_cost, system_qty, count_qty, count_lines,
               CASE WHEN txn_rank = 1 THEN coalesce(txn_qty, 0) ELSE 0 END AS open_txn_qty,
               in_system, in_count, variance_qty, variance_value,
               blank_count_lines, blank_system_lines, sku_in_system
        FROM matched
        ORDER BY abs(coalesce(variance_value, system_qty * unit_cost)) DESC NULLS LAST,
                 abs(coalesce(variance_qty, system_qty)) DESC NULLS LAST, sku, loc
        """
    ).df()
    if by_loc:
        detail["location"] = detail["location"].str.strip().str.upper()

    detail["moved_stock"] = _moved_stock(detail) if by_loc else ""
    causes = detail.apply(lambda r: classify(r, cfg), axis=1, result_type="expand")
    detail = detail.drop(columns=["sku_in_system", "moved_stock"])
    detail["root_cause"] = causes[0]
    detail["evidence"] = causes[1]

    # Uncounted stock is reported on its own, never as variance. If only some count lines
    # were blank, the uncounted part is the book quantity that the other lines don't cover.
    uncounted = detail["root_cause"].eq("Not counted")
    detail["uncounted_qty"] = (detail["system_qty"] - detail["count_qty"].fillna(0)).where(uncounted)
    detail["uncounted_value"] = detail["uncounted_qty"] * detail["unit_cost"]
    detail.loc[uncounted, ["variance_qty", "variance_value"]] = float("nan")
    # With nothing on the book, any variance is reported as 100%.
    from_zero = detail["variance_qty"].ne(0).astype(float).where(detail["variance_qty"].notna())
    detail["variance_pct"] = (detail["variance_qty"] / detail["system_qty"]).where(detail["system_qty"].ne(0), from_zero)
    detail["within_tolerance"] = detail["root_cause"].eq("Within tolerance")
    detail["abs_value"] = detail["variance_value"].abs()

    con.register("detail", detail)
    by_cause = con.execute(
        """
        SELECT root_cause, count(*) AS skus,
               coalesce(sum(variance_qty), 0) AS net_units,
               coalesce(sum(variance_value), 0) AS net_value,
               coalesce(sum(abs_value), 0) AS gross_value,
               coalesce(sum(uncounted_value), 0) AS uncounted_value
        FROM detail WHERE root_cause <> 'Within tolerance'
        GROUP BY root_cause ORDER BY gross_value + abs(coalesce(sum(uncounted_value), 0)) DESC, root_cause
        """
    ).df()
    by_location = con.execute(
        """
        SELECT coalesce(nullif(split_part(location, '-', 1), ''), '(none)') AS location, count(*) AS skus,
               sum(CASE WHEN within_tolerance THEN 1 ELSE 0 END) AS accurate_skus,
               coalesce(sum(variance_value), 0) AS net_value,
               coalesce(sum(abs_value), 0) AS gross_value,
               coalesce(sum(uncounted_value), 0) AS uncounted_value
        FROM detail GROUP BY 1 ORDER BY gross_value DESC, abs(coalesce(sum(uncounted_value), 0)) DESC, 1
        """
    ).df()
    by_location["accuracy"] = by_location["accurate_skus"] / by_location["skus"]

    book = detail["system_qty"] * detail["unit_cost"]
    book_value = float(book.sum())
    # Dollar accuracy compares like with like: variance of counted items over their own book value.
    counted_book_value = float(book[detail["variance_qty"].notna()].sum())
    total = len(detail)
    exceptions = int((~detail["within_tolerance"]).sum())
    summary = {
        "skus_reviewed": total,
        "skus_accurate": total - exceptions,
        "exceptions": exceptions,
        "accuracy_pct": (total - exceptions) / total if total else 1.0,
        "book_value": book_value,
        "counted_book_value": counted_book_value,
        "uncounted_skus": int(uncounted.sum()),
        "uncounted_book_value": float(detail["uncounted_value"].sum()),
        "blank_system_skus": int(detail["blank_system_lines"].gt(0).sum()),
        "net_variance_value": float(detail["variance_value"].sum()),
        "gross_variance_value": float(detail["abs_value"].sum()),
        "net_variance_units": float(detail["variance_qty"].sum()),
        "dollar_accuracy_pct": 1 - float(detail["abs_value"].sum()) / counted_book_value if counted_book_value else None,
        "explained_value": float(
            detail.loc[~detail["root_cause"].isin(["Within tolerance", "Unexplained"]), "abs_value"].sum()
        ),
        "missing_from_count": int((detail["in_system"] & ~detail["in_count"]).sum()),
        "not_in_system": int((~detail["in_system"] & detail["in_count"]).sum()),
    }
    gross = summary["gross_variance_value"] - float(detail.loc[detail["within_tolerance"], "abs_value"].sum())
    summary["explained_pct"] = summary["explained_value"] / gross if gross else 1.0

    con.close()
    return ReconResult(detail=detail, summary=summary, by_cause=by_cause, by_location=by_location,
                       config=cfg, warnings=warnings)
