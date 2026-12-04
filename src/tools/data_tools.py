"""Pure-logic helpers for the CSV/Excel viewer."""
from io import BytesIO

import pandas as pd


class DataToolError(ValueError):
    pass


_DELIMITERS = (",", ";", "\t", "|")


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1250", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DataToolError("Could not decode the file.")


def _parse_rows(text: str, delimiter: str) -> list[list[str]]:
    import csv
    try:
        return [r for r in csv.reader(text.splitlines(), delimiter=delimiter) if any(c.strip() for c in r)]
    except csv.Error:
        return []


def _table_width(rows: list[list[str]]):
    """Widest width (>= 2 fields) that occurs in a run of at least two consecutive rows (header + data).
    A single wide stray line is therefore ignored, and metadata lines before the table never win."""
    widths = sorted({len(r) for r in rows if len(r) >= 2}, reverse=True)
    for w in widths:
        for i in range(len(rows) - 1):
            if len(rows[i]) == w and len(rows[i + 1]) == w:
                return w
    return None


def _best_layout(text: str):
    """Pick the delimiter and table width that explain the most rows. Real-world exports (bank statements,
    reports) often start with a few metadata lines that have fewer fields than the table itself."""
    best = None
    for delim in _DELIMITERS:
        rows = _parse_rows(text, delim)
        width = _table_width(rows)
        if width is None:
            continue
        score = sum(1 for r in rows if len(r) == width)
        if best is None or (score, width) > (best[0], best[1]):
            best = (score, width, delim, rows)
    if best is None:
        raise DataToolError("Could not detect columns - is this a delimited text file?")
    return best[2], best[1], best[3]


def _read_csv(data: bytes) -> pd.DataFrame:
    text = _decode(data)
    delim, width, rows = _best_layout(text)
    start = next(i for i in range(len(rows) - 1) if len(rows[i]) == width and len(rows[i + 1]) == width)
    header, body = rows[start], rows[start + 1:]
    good = [r for r in body if len(r) == width]
    skipped_top, skipped_rows = start, len(body) - len(good)
    names, seen = [], {}
    for i, h in enumerate(header):
        h = h.strip() or f"column_{i + 1}"
        seen[h] = seen.get(h, 0) + 1
        names.append(h if seen[h] == 1 else f"{h}_{seen[h]}")
    df = pd.DataFrame(good, columns=names)
    for col in df.columns:  # numbers stay numbers (also "1 234,50"), everything else stays text
        s = df[col].astype(str).str.strip()
        cand = s.str.replace("\u00a0", "", regex=False).str.replace(" ", "", regex=False)
        for variant in (cand, cand.str.replace(",", ".", regex=False)):
            conv = pd.to_numeric(variant.where(variant != "", None), errors="coerce")
            if conv.notna().sum() and conv.notna().sum() == (variant != "").sum():
                df[col] = conv
                break
    notes = []
    if skipped_top:
        notes.append(f"Skipped {skipped_top} line(s) before the table header.")
    if skipped_rows:
        notes.append(f"Ignored {skipped_rows} row(s) whose number of fields did not match the header.")
    df.attrs["notes"] = notes
    return df


def load_table(data: bytes, filename: str, sheet=0) -> pd.DataFrame:
    name = filename.lower()
    try:
        if name.endswith((".xlsx", ".xlsm")):
            df = pd.read_excel(BytesIO(data), sheet_name=sheet)
        elif name.endswith((".csv", ".txt")):
            df = _read_csv(data)
        else:
            raise DataToolError("Unsupported file type (use .csv or .xlsx).")
    except DataToolError:
        raise
    except Exception as exc:
        raise DataToolError(f"Could not read '{filename}': {exc}")
    if df.empty and len(df.columns) == 0:
        raise DataToolError(f"'{filename}' contains no data.")
    return df


def sheet_names(data: bytes) -> list[str]:
    try:
        return list(pd.ExcelFile(BytesIO(data)).sheet_names)
    except Exception as exc:
        raise DataToolError(f"Could not read Excel file: {exc}")


def text_filter(df: pd.DataFrame, query: str, column: str | None = None) -> pd.DataFrame:
    """Case-insensitive substring filter on one column or across all columns."""
    query = (query or "").strip()
    if not query:
        return df
    if column and column not in df.columns:
        raise DataToolError(f"Unknown column: {column}")
    sub = df[[column]] if column else df
    mask = sub.astype(str).apply(
        lambda s: s.str.contains(query, case=False, regex=False, na=False)
    ).any(axis=1)
    return df[mask]


def numeric_columns(df: pd.DataFrame) -> list[str]:
    return [str(c) for c in df.select_dtypes("number").columns]


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")


def to_xlsx_bytes(df: pd.DataFrame) -> bytes:
    buf = BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()
