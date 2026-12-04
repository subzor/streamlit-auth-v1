import os
import sys
from io import BytesIO

import pytest
from pypdf import PdfReader, PdfWriter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.tools import data_tools as dt
from src.tools import pdf_tools as pt


def make_pdf(pages: int, encrypt: str | None = None) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=100)
    if encrypt:
        w.encrypt(encrypt)
    b = BytesIO()
    w.write(b)
    return b.getvalue()


def test_parse_spec():
    assert pt.parse_page_spec("", 3) == [0, 1, 2]
    assert pt.parse_page_spec("1-2, 4", 5) == [0, 1, 3]
    assert pt.parse_page_spec("3-", 5) == [2, 3, 4]
    for bad in ("0", "6", "a", "3-2"):
        with pytest.raises(pt.PdfToolError):
            pt.parse_page_spec(bad, 5)


def test_merge():
    out = pt.merge_pdfs([(make_pdf(2), ""), (make_pdf(3), "1-2")])
    assert len(PdfReader(BytesIO(out)).pages) == 4


def test_merge_errors():
    with pytest.raises(pt.PdfToolError):
        pt.merge_pdfs([(make_pdf(1), "")])
    with pytest.raises(pt.PdfToolError, match="bad.pdf"):
        pt.merge_pdfs([(make_pdf(1), ""), (b"garbage", "")], ["a.pdf", "bad.pdf"])
    with pytest.raises(pt.PdfToolError, match="password"):
        pt.merge_pdfs([(make_pdf(1), ""), (make_pdf(1, "x"), "")], ["a", "enc.pdf"])
    with pytest.raises(pt.PdfToolError, match="a.pdf"):
        pt.merge_pdfs([(make_pdf(1), "5"), (make_pdf(1), "")], ["a.pdf", "b.pdf"])


def test_extract_rotate():
    out = pt.extract_pages(make_pdf(4), "2-3", rotation=90)
    r = PdfReader(BytesIO(out))
    assert len(r.pages) == 2 and r.pages[0].rotation == 90
    parts = pt.extract_pages(make_pdf(4), "1,4", separate=True)
    assert [n for n, _ in parts] == [1, 4]
    with pytest.raises(pt.PdfToolError):
        pt.extract_pages(make_pdf(1), "", rotation=45)


CSV = "name;age\nAnna;30\nJan;25\n".encode()


def test_data():
    df = dt.load_table(CSV, "x.csv")
    assert list(df.columns) == ["name", "age"] and len(df) == 2
    assert len(dt.text_filter(df, "ann")) == 1
    assert len(dt.text_filter(df, "30", "age")) == 1
    assert dt.numeric_columns(df) == ["age"]
    assert len(dt.load_table(dt.to_xlsx_bytes(df), "x.xlsx")) == 2
    assert dt.to_csv_bytes(df).startswith(b"\xef\xbb\xbf")
    with pytest.raises(dt.DataToolError):
        dt.load_table(b"x", "x.exe")
    with pytest.raises(dt.DataToolError):
        dt.load_table(b"not excel", "x.xlsx")


def test_csv_with_metadata_preamble_and_decimal_comma():
    from src.tools import data_tools as dt
    lines = ["Account;PL123", "Period;2021-01-01 - 2026-12-02"] + ["Owner;Jan Kowalski"] * 17
    lines += ["Date;Description;Amount;Balance", "2021-01-02;Coffee;-12,50;1 000,00", "2021-01-03;Salary;5000,00;6 000,00"]
    df = dt.load_table("\n".join(lines).encode("cp1250"), "statement.csv")
    assert list(df.columns) == ["Date", "Description", "Amount", "Balance"]
    assert len(df) == 2 and df["Amount"].tolist() == [-12.5, 5000.0]
    assert df.attrs["notes"] and "Skipped 19" in df.attrs["notes"][0]


def test_plain_csv_still_works():
    from src.tools import data_tools as dt
    df = dt.load_table(b"city,sales\nWarsaw,10\nKrakow,20\n", "x.csv")
    assert list(df.columns) == ["city", "sales"] and df["sales"].tolist() == [10, 20]
