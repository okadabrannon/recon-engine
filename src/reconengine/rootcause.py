"""Audit root-cause rules.

Each variance is tested against the patterns an inventory auditor checks by
hand, in order of how definitive the evidence is. The first rule that fits wins,
and every classification carries a plain-English evidence note.
"""
from __future__ import annotations

import math

from .config import ReconConfig

CAUSES = [
    "Not counted",
    "Not in system",
    "Blank system qty",
    "Timing / cut-off",
    "Possible wrong location",
    "Duplicate posting",
    "Unit-of-measure mismatch",
    "Transposition error",
    "Shrink / loss",
    "Overage / unposted receipt",
    "Unexplained",
]


def _fmt(n: float) -> str:
    return f"{n:,.0f}" if float(n).is_integer() else f"{n:,.2f}"


def _is_transposition(a: float, b: float) -> bool:
    if not (float(a).is_integer() and float(b).is_integer()) or a == b:
        return False
    sa, sb = str(int(abs(a))), str(int(abs(b)))
    return len(sa) == len(sb) and len(sa) > 1 and sorted(sa) == sorted(sb) and (a - b) % 9 == 0


def classify(r, cfg: ReconConfig) -> tuple[str, str]:
    sys_q, cnt_q, var = float(r.system_qty), float(r.count_qty), float(r.variance_qty)
    value = float(r.variance_value)
    pct = abs(var / sys_q) if sys_q else (0.0 if var == 0 else 1.0)

    # Without a complete count and book quantity there is no variance to test,
    # so these are settled before the tolerance check and the arithmetic rules.
    if not r.in_count:
        if r.blank_system_lines:
            book = "The book quantity is blank too"
        else:
            book = f"Book shows {_fmt(sys_q)}"
        if r.blank_count_lines:
            return "Not counted", f"The count quantity is blank. {book}. Count it, or enter 0 if there is none."
        if r.blank_system_lines:
            return "Not counted", f"No count record. {book}."
        if sys_q:
            return "Not counted", f"{book} but no count record. Check for a missed location or tag."
        return "Within tolerance", "Nothing on the book and nothing counted"
    if r.blank_system_lines:
        known = "" if math.isnan(sys_q) else f" The other lines total {_fmt(sys_q)}."
        return ("Blank system qty", f"{int(r.blank_system_lines)} system line(s) have a blank quantity, so the "
                                    f"variance is unknown.{known} Counted {_fmt(cnt_q)}.")

    if pct <= cfg.qty_tolerance_pct and abs(value) <= cfg.value_tolerance:
        return "Within tolerance", "Variance inside count tolerance"

    if r.blank_count_lines and var < 0:
        return ("Not counted", f"{int(r.blank_count_lines)} count line(s) are blank. The other lines total "
                               f"{_fmt(cnt_q)} against a book of {_fmt(sys_q)}.")
    # Stock in an unbooked location is only "Not in system" if no other location is short by it.
    if r.in_count and not r.in_system and r.sku_in_system and not r.moved_stock:
        return "Not in system", (f"Counted {_fmt(cnt_q)} here, but the book only has this SKU in other locations. "
                                 "Likely misplaced stock or an unrecorded move.")
    if r.in_count and not r.in_system and not r.moved_stock:
        return "Not in system", f"Counted {_fmt(cnt_q)} with no book record or cost. Likely an unrecorded receipt or SKU setup gap."

    open_q = float(r.open_txn_qty or 0)
    if open_q and abs(abs(var) - abs(open_q)) <= max(1.0, cfg.qty_tolerance_pct * sys_q):
        return "Timing / cut-off", f"{_fmt(abs(open_q))} units in open transactions explain the gap."

    if r.moved_stock:
        return ("Possible wrong location",
                f"{'Short' if var < 0 else 'Over'} {_fmt(abs(var))} here, offset by {r.moved_stock}. This SKU nets to "
                "zero across its locations. Likely an unrecorded move or a count under the wrong location.")

    if sys_q > 0 and cnt_q > 0:
        if cnt_q == 2 * sys_q:
            note = f"Count is exactly double the book ({_fmt(cnt_q)} vs {_fmt(sys_q)})"
            if r.count_lines > 1:
                note += f" across {int(r.count_lines)} count lines"
            return "Duplicate posting", note + ". Likely a double count."
        if sys_q == 2 * cnt_q:
            return "Duplicate posting", f"Book is exactly double the count ({_fmt(sys_q)} vs {_fmt(cnt_q)}). Likely a duplicate receipt."

        hi, lo = max(sys_q, cnt_q), min(sys_q, cnt_q)
        ratio = hi / lo
        if ratio.is_integer() and int(ratio) in cfg.uom_factors:
            a, b = ("Count", "book") if cnt_q > sys_q else ("Book", "count")
            return ("Unit-of-measure mismatch",
                    f"{a} is exactly {int(ratio)}x the {b}. Likely eaches vs. cases of {int(ratio)}.")

        if _is_transposition(sys_q, cnt_q):
            return "Transposition error", f"{_fmt(sys_q)} vs {_fmt(cnt_q)}: same digits, difference divisible by 9."

    if var < 0 and pct <= cfg.shrink_max_pct:
        return "Shrink / loss", f"Short {_fmt(abs(var))} units ({pct:.1%} of book)."
    if var > 0 and pct <= cfg.shrink_max_pct:
        return "Overage / unposted receipt", f"Over {_fmt(var)} units ({pct:.1%} of book). Check unposted receipts or returns."

    return "Unexplained", f"{'Short' if var < 0 else 'Over'} {_fmt(abs(var))} units ({pct:.0%}). Needs investigation."
