import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import require_login  # noqa: E402

require_login()

from src.tools.pdf_tools import PdfToolError, extract_pages, page_count  # noqa: E402

st.title("✂️ PDF Extract & Rotate")
st.write("Extract selected pages from a PDF and optionally rotate them.")

f = st.file_uploader("Upload a PDF file", type="pdf")
if f is None:
    st.info("Upload a PDF to begin.")
else:
    data = f.getvalue()
    try:
        total = page_count(data, f.name)
    except PdfToolError as exc:
        st.error(str(exc))
        st.stop()
    st.write(f"**{f.name}** - {total} page(s)")
    spec = st.text_input("Pages to extract", placeholder="all, or e.g. 1-3, 5, 8-")
    rotation = st.selectbox("Rotate clockwise", [0, 90, 180, 270], format_func=lambda d: f"{d} degrees")
    separate = st.checkbox("One PDF per page", help="Not supported for more than 50 pages.")
    base = f.name.rsplit(".", 1)[0]
    if st.button("Process", type="primary"):
        st.session_state.pop("split_result", None)
        try:
            res = extract_pages(data, spec, rotation, f.name, separate=separate)
            if separate:
                if len(res) > 50:
                    raise PdfToolError("Too many pages for separate files (max 50). Narrow the page range.")
                st.session_state["split_result"] = res
            else:
                st.session_state["split_result"] = [(None, res)]
        except PdfToolError as exc:
            st.error(str(exc))
    for num, pdf in st.session_state.get("split_result", []):
        label = "Download result" if num is None else f"Download page {num}"
        fname = f"{base}_extract.pdf" if num is None else f"{base}_page{num}.pdf"
        st.download_button(label, pdf, file_name=fname, mime="application/pdf", key=f"dl_{fname}")
