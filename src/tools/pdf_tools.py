"""Pure-logic PDF helpers (no Streamlit imports)."""
from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError


class PdfToolError(ValueError):
    """User-facing error for bad PDFs or page specs."""


def parse_page_spec(spec: str, total: int) -> list[int]:
    """Parse '1-3, 5, 8-' into 0-based page indexes. Empty spec = all pages."""
    spec = (spec or "").strip()
    if not spec:
        return list(range(total))
    pages: list[int] = []
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = (x.strip() for x in part.split("-", 1))
                start = int(a) if a else 1
                end = int(b) if b else total
            else:
                start = end = int(part)
        except ValueError:
            raise PdfToolError(f"Invalid page range: '{part}'.")
        if start < 1 or end < start or end > total:
            raise PdfToolError(
                f"Page range '{part}' is out of bounds (document has {total} pages)."
            )
        pages.extend(range(start - 1, end))
    if not pages:
        raise PdfToolError("No pages selected.")
    return pages


def read_pdf(data: bytes, name: str = "file", password: str | None = None) -> PdfReader:
    """Open a PDF, raising PdfToolError for corrupt or encrypted files."""
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            if not password or not reader.decrypt(password):
                raise PdfToolError(f"'{name}' is password-protected.")
        len(reader.pages)  # force parsing
        return reader
    except PdfToolError:
        raise
    except (PyPdfError, Exception) as exc:  # corrupt data can raise many types
        raise PdfToolError(f"'{name}' is not a valid PDF ({exc}).")


def page_count(data: bytes, name: str = "file") -> int:
    return len(read_pdf(data, name).pages)


def merge_pdfs(items: list[tuple], names: list[str] | None = None) -> bytes:
    """Merge PDFs. items: list of (bytes, page_spec). Returns merged PDF bytes."""
    if len(items) < 2:
        raise PdfToolError("Select at least two PDF files to merge.")
    writer = PdfWriter()
    for i, (data, spec) in enumerate(items):
        name = names[i] if names and i < len(names) else f"file #{i + 1}"
        reader = read_pdf(data, name)
        try:
            idx = parse_page_spec(spec, len(reader.pages))
        except PdfToolError as exc:
            raise PdfToolError(f"{name}: {exc}")
        for p in idx:
            writer.add_page(reader.pages[p])
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def extract_pages(data: bytes, spec: str, rotation: int = 0,
                  name: str = "file", separate: bool = False):
    """Extract pages (optionally rotated clockwise by 0/90/180/270).

    Returns PDF bytes, or list of (page_number, bytes) when separate=True.
    """
    if rotation not in (0, 90, 180, 270):
        raise PdfToolError("Rotation must be 0, 90, 180 or 270.")
    reader = read_pdf(data, name)
    idx = parse_page_spec(spec, len(reader.pages))

    def build(indexes):
        w = PdfWriter()
        for p in indexes:
            page = reader.pages[p]
            if rotation:
                page.rotate(rotation)
            w.add_page(page)
        buf = BytesIO()
        w.write(buf)
        return buf.getvalue()

    if separate:
        return [(p + 1, build([p])) for p in idx]
    return build(idx)
