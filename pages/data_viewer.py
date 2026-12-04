import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import require_login  # noqa: E402

require_login()

from src.tools import data_tools as dt  # noqa: E402

st.title("📊 CSV / Excel Viewer")
st.write("Open a CSV or Excel file, filter rows, chart numeric columns and download the result.")

f = st.file_uploader("Upload a file", type=["csv", "xlsx", "xlsm"])
if f is None:
    st.info("Upload a CSV or Excel file to begin.")
    st.stop()

data = f.getvalue()
try:
    sheet = 0
    if f.name.lower().endswith((".xlsx", ".xlsm")):
        sheets = dt.sheet_names(data)
        if len(sheets) > 1:
            sheet = st.selectbox("Sheet", sheets)
    df = dt.load_table(data, f.name, sheet)
except dt.DataToolError as exc:
    st.error(str(exc))
    st.stop()

for note in df.attrs.get("notes", []):
    st.info(note)

c1, c2 = st.columns([3, 2])
query = c1.text_input("Search text")
column = c2.selectbox("In column", ["(all columns)"] + [str(c) for c in df.columns])
try:
    view = dt.text_filter(df, query, None if column == "(all columns)" else column)
except dt.DataToolError as exc:
    st.error(str(exc))
    st.stop()

st.caption(f"{len(view)} of {len(df)} rows, {len(df.columns)} columns")
if view.empty:
    st.warning("No rows match the filter.")
else:
    st.dataframe(view, use_container_width=True)
    nums = dt.numeric_columns(view)
    if nums:
        with st.expander("Chart", expanded=False):
            cols = st.multiselect("Numeric columns", nums, default=nums[:1])
            kind = st.radio("Type", ["Line", "Bar"], horizontal=True)
            if cols:
                (st.line_chart if kind == "Line" else st.bar_chart)(view[cols])
    d1, d2 = st.columns(2)
    base = f.name.rsplit(".", 1)[0]
    d1.download_button("Download CSV", dt.to_csv_bytes(view), f"{base}_filtered.csv", "text/csv")
    d2.download_button("Download Excel", dt.to_xlsx_bytes(view), f"{base}_filtered.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
