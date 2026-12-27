"""Read CSV / Excel exports without losing information.

Everything is read as text so SKUs keep their leading zeros, then quantities and
costs are parsed strictly. Each frame is indexed by its row number in the source
file, so messages can point at the row to fix.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

# Plain numbers, optionally with well-placed thousands separators or an exponent.
_NUMBER = r"[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
# Text that means "empty" in descriptive columns. Never applied to SKUs or quantities.
_NULL_TEXT = {"", "#N/A", "N/A", "NA", "NULL", "null", "NaN", "nan", "None", "n/a", "<NA>"}
_MAX_EXAMPLES = 5


def examples(items) -> str:
    """'a, b, c and 4 more'"""
    items = [str(i) for i in items]
    more = len(items) - _MAX_EXAMPLES
    return ", ".join(items[:_MAX_EXAMPLES]) + (f" and {more:,} more" if more > 0 else "")


def _read_csv(path: Path) -> pd.DataFrame:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1252")
        except UnicodeDecodeError as e:
            raise ValueError(f"{path.name} is neither UTF-8 nor Windows-1252 (cp1252) text. "
                             "Re-save it as CSV UTF-8.") from e
    # Keep blank lines while reading so row numbers match the file; they are dropped in load().
    lead = re.match(r"(?:[ \t]*\r?\n)*", text)
    df = pd.read_csv(io.StringIO(text[lead.end():]), dtype=str, keep_default_na=False, skip_blank_lines=False)
    if not isinstance(df.index, pd.RangeIndex):
        # pandas would silently shift every value one column to the left.
        raise ValueError(f"{path.name} has rows with more columns than the header. "
                         'Check for unquoted commas, such as 1,200 instead of "1,200".')
    df.index = df.index + 2 + lead.group().count("\n")
    return df


def _read_excel(path: Path) -> pd.DataFrame:
    with pd.ExcelFile(path) as xl:
        df = pd.read_excel(xl, dtype=str, keep_default_na=False)
        df.index = df.index + 2
        if xl.engine == "openpyxl":
            # 00123 is often stored as the number 123 with a "00000" format. Keep what the user sees.
            for row in xl.book.worksheets[0].iter_rows(min_row=2):
                for cell in row:
                    if not isinstance(cell.value, (int, float)) or not float(cell.value).is_integer():
                        continue
                    fmt = (cell.number_format or "").split(";")[0]
                    if re.fullmatch("0{2,}", fmt) and cell.row in df.index:
                        df.iat[cell.row - 2, cell.column - 1] = f"{int(cell.value):0{len(fmt)}d}"
    return df


def load(source: str | Path | pd.DataFrame) -> pd.DataFrame:
    if isinstance(source, pd.DataFrame):
        df = source.copy()
        df.index = range(1, len(df) + 1)
    else:
        p = Path(source)
        df = _read_excel(p) if p.suffix.lower() in {".xlsx", ".xls"} else _read_csv(p)
        df = df.fillna("")  # short rows
        empty = pd.Series(True, index=df.index)
        for i in range(df.shape[1]):
            empty &= df.iloc[:, i].str.strip().eq("")
        df = df[~empty]
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    return df


def null_text(col: pd.Series) -> pd.Series:
    """Blank and N/A-style text becomes None."""
    col = col.astype(object)
    return col.where(~(col.isna() | col.astype(str).str.strip().isin(_NULL_TEXT)), None)


def parse_numbers(df: pd.DataFrame, col: str, file: str, what: str) -> pd.Series:
    """Floats, with NaN for blanks. Anything else that isn't a number is an error naming the row."""
    values = df[col]
    text = values.astype(str).str.strip()
    blank = values.isna() | text.eq("")
    bad = ~blank & ~text.str.fullmatch(_NUMBER)
    if bad.any():
        found = [f"row {i} (SKU {sku}): {v!r}" for i, sku, v in
                 zip(df.index[bad], df.loc[bad, "sku"], text[bad])]
        raise ValueError(f"{file} file, {examples(found)}. Not a number in the {what} column.")
    return pd.to_numeric(text.mask(blank).str.replace(",", "", regex=False)).astype(float)
