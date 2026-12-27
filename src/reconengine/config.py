"""Run settings: tolerances, unit-of-measure factors and column mappings."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ReconConfig:
    # A SKU is "accurate" when BOTH thresholds hold (classic cycle-count tolerance).
    qty_tolerance_pct: float = 0.02
    value_tolerance: float = 25.00
    # "sku" nets all locations together; "sku_location" reconciles each SKU in each location.
    match_on: str = "sku"
    # Pack sizes checked for unit-of-measure mix-ups (e.g. counted cases, booked eaches).
    # (Exactly 2x is reported as a duplicate posting.)
    uom_factors: tuple[int, ...] = (3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 36, 48, 50, 100, 144)
    # Small losses at or under this % of book qty are treated as shrink.
    shrink_max_pct: float = 0.15
    company: str = "Blue Peak Intelligence"
    title: str = "Inventory Reconciliation Report"

    # Canonical name -> column name in your file. Override for your exports.
    system_columns: dict[str, str] = field(
        default_factory=lambda: {"sku": "sku", "qty": "system_qty", "unit_cost": "unit_cost",
                                 "description": "description", "location": "location", "uom": "uom"}
    )
    count_columns: dict[str, str] = field(
        default_factory=lambda: {"sku": "sku", "qty": "counted_qty", "location": "location"}
    )
    txn_columns: dict[str, str] = field(
        default_factory=lambda: {"sku": "sku", "qty": "qty", "location": "location"}
    )

    @property
    def unit_label(self) -> str:
        """What one row of the reconciliation is."""
        return "SKU-location" if self.match_on == "sku_location" else "SKU"
