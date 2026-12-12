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
from .rootcause import classify


@dataclass
class ReconResult:
    detail: pd.DataFrame
    summary: dict
    by_cause: pd.DataFrame
    by_location: pd.DataFrame
    config: ReconConfig = field(default_factory=ReconConfig)


def _load(path: str | Path | pd.DataFrame) -> pd.DataFrame:
    if isinstance(path, pd.DataFrame):
        return path.copy()
    p = Path(path)
    if p.suffix.lower() in {".xlsx", ".xls"}:
        df = pd.read_excel(p)
    else:
        df = pd.read_csv(p)
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    return df


def _normalize(df: pd.DataFrame, mapping: dict[str, str], qty_name: str) -> pd.DataFrame:
    df = df.rename(columns={v: k for k, v in mapping.items() if v in df.columns})
    required = {"sku", "qty"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"{qty_name} file is missing required columns: {sorted(missing)}")
    df["sku"] = df["sku"].astype(str).str.strip().str.upper()
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce").fillna(0)
    return df


def reconcile(
    system: str | Path | pd.DataFrame,
    count: str | Path | pd.DataFrame,
    open_txns: str | Path | pd.DataFrame | None = None,
    config: ReconConfig | None = None,
) -> ReconResult:
    cfg = config or ReconConfig()

    sys_df = _normalize(_load(system), cfg.system_columns, "System")
    cnt_df = _normalize(_load(count), cfg.count_columns, "Count")
    for col in ("description", "location", "unit_cost", "uom"):
        if col not in sys_df.columns:
            sys_df[col] = None
    if "location" not in cnt_df.columns:
        cnt_df["location"] = None

    if open_txns is not None:
        txn_df = _normalize(_load(open_txns), cfg.txn_columns, "Open transactions")
    else:
        txn_df = pd.DataFrame({"sku": pd.Series(dtype=str), "qty": pd.Series(dtype=float)})

    con = duckdb.connect()
    con.register("sys_raw", sys_df)
    con.register("cnt_raw", cnt_df)
    con.register("txn_raw", txn_df)

    detail = con.execute(
        """
        WITH sys AS (
            SELECT sku,
                   any_value(description)          AS description,
                   any_value(location)             AS location,
                   any_value(uom)                  AS uom,
                   max(CAST(unit_cost AS DOUBLE))  AS unit_cost,
                   sum(qty)                        AS system_qty
            FROM sys_raw GROUP BY sku
        ),
        cnt AS (
            SELECT sku, any_value(location) AS count_location,
                   sum(qty) AS count_qty, count(*) AS count_lines
            FROM cnt_raw GROUP BY sku
        ),
        txn AS (SELECT sku, sum(qty) AS open_txn_qty FROM txn_raw GROUP BY sku)
        SELECT
            coalesce(s.sku, c.sku)                         AS sku,
            s.description,
            coalesce(s.location, c.count_location)         AS location,
            s.uom,
            coalesce(s.unit_cost, 0)                       AS unit_cost,
            coalesce(s.system_qty, 0)                      AS system_qty,
            coalesce(c.count_qty, 0)                       AS count_qty,
            coalesce(c.count_lines, 0)                     AS count_lines,
            coalesce(t.open_txn_qty, 0)                    AS open_txn_qty,
            s.sku IS NOT NULL                              AS in_system,
            c.sku IS NOT NULL                              AS in_count,
            coalesce(c.count_qty, 0) - coalesce(s.system_qty, 0)             AS variance_qty,
            (coalesce(c.count_qty, 0) - coalesce(s.system_qty, 0))
                * coalesce(s.unit_cost, 0)                                   AS variance_value
        FROM sys s
        FULL OUTER JOIN cnt c USING (sku)
        LEFT JOIN txn t ON t.sku = coalesce(s.sku, c.sku)
        ORDER BY abs(variance_value) DESC, abs(variance_qty) DESC
        """
    ).df()

    detail["variance_pct"] = detail.apply(
        lambda r: (r.variance_qty / r.system_qty) if r.system_qty else (1.0 if r.variance_qty else 0.0),
        axis=1,
    )
    causes = detail.apply(lambda r: classify(r, cfg), axis=1, result_type="expand")
    detail["root_cause"] = causes[0]
    detail["evidence"] = causes[1]
    detail["within_tolerance"] = detail["root_cause"].eq("Within tolerance")
    detail["abs_value"] = detail["variance_value"].abs()

    con.register("detail", detail)
    by_cause = con.execute(
        """
        SELECT root_cause, count(*) AS skus,
               sum(variance_qty) AS net_units,
               sum(variance_value) AS net_value,
               sum(abs_value) AS gross_value
        FROM detail WHERE root_cause <> 'Within tolerance'
        GROUP BY root_cause ORDER BY gross_value DESC
        """
    ).df()
    by_location = con.execute(
        """
        SELECT coalesce(nullif(split_part(location, '-', 1), ''), '(none)') AS location, count(*) AS skus,
               sum(CASE WHEN within_tolerance THEN 1 ELSE 0 END) AS accurate_skus,
               sum(variance_value) AS net_value, sum(abs_value) AS gross_value
        FROM detail GROUP BY 1 ORDER BY gross_value DESC
        """
    ).df()
    by_location["accuracy"] = by_location["accurate_skus"] / by_location["skus"]

    book_value = float((detail["system_qty"] * detail["unit_cost"]).sum())
    total = len(detail)
    exceptions = int((~detail["within_tolerance"]).sum())
    summary = {
        "skus_reviewed": total,
        "skus_accurate": total - exceptions,
        "exceptions": exceptions,
        "accuracy_pct": (total - exceptions) / total if total else 1.0,
        "book_value": book_value,
        "net_variance_value": float(detail["variance_value"].sum()),
        "gross_variance_value": float(detail["abs_value"].sum()),
        "net_variance_units": float(detail["variance_qty"].sum()),
        "dollar_accuracy_pct": 1 - float(detail["abs_value"].sum()) / book_value if book_value else 1.0,
        "explained_value": float(
            detail.loc[~detail["root_cause"].isin(["Within tolerance", "Unexplained"]), "abs_value"].sum()
        ),
        "missing_from_count": int((detail["in_system"] & ~detail["in_count"]).sum()),
        "not_in_system": int((~detail["in_system"] & detail["in_count"]).sum()),
    }
    gross = summary["gross_variance_value"] - float(detail.loc[detail["within_tolerance"], "abs_value"].sum())
    summary["explained_pct"] = summary["explained_value"] / gross if gross else 1.0

    con.close()
    return ReconResult(detail=detail, summary=summary, by_cause=by_cause, by_location=by_location, config=cfg)
