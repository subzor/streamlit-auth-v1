import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import require_login  # noqa: E402

require_login()

from src.tools.pdf_tools import PdfToolError, merge_pdfs, page_count  # noqa: E402

st.title("📎 PDF Merge")
st.write("Combine several PDF files into one. Reorder files and optionally pick page ranges.")

files = st.file_uploader("Upload PDF files", type="pdf", accept_multiple_files=True)

if not files:
    st.info("Upload at least two PDF files.")
elif len(files) < 2:
    st.error("Please upload at least two PDF files to merge.")
else:
    entries = []
    bad = False
    for f in files:
        data = f.getvalue()
        try:
            entries.append({"name": f.name, "data": data, "pages": page_count(data, f.name)})
        except PdfToolError as exc:
            st.error(str(exc))
            bad = True
    if not bad:
        st.subheader("Order and page ranges")
        st.caption("Set the position of each file (1 = first). Leave the page range empty for all pages, e.g. `1-3, 5`.")
        rows = []
        n = len(entries)
        for i, e in enumerate(entries):
            c1, c2, c3 = st.columns([1, 4, 3])
            pos = c1.number_input("Position", 1, n, i + 1, key=f"pos_{i}_{e['name']}")
            c2.write(f"**{e['name']}** - {e['pages']} page(s)")
            spec = c3.text_input("Pages", key=f"spec_{i}_{e['name']}", placeholder="all")
            rows.append((pos, i, e, spec))
        rows.sort(key=lambda r: (r[0], r[1]))
        out_name = st.text_input("Output file name", "merged.pdf")
        if not out_name.lower().endswith(".pdf"):
            out_name = (out_name.strip() or "merged") + ".pdf"
        if st.button("Merge", type="primary"):
            try:
                st.session_state["merged_pdf"] = merge_pdfs(
                    [(r[2]["data"], r[3]) for r in rows], [r[2]["name"] for r in rows]
                )
            except PdfToolError as exc:
                st.session_state.pop("merged_pdf", None)
                st.error(str(exc))
        if "merged_pdf" in st.session_state:
            st.success("PDF merged successfully.")
            st.download_button("Download merged PDF", st.session_state["merged_pdf"],
                               file_name=out_name, mime="application/pdf")
