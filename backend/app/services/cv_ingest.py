"""Component A plumbing: accept PDF/DOCX, extract raw text, hand to the LLM
parser, validate. Missing fields go back to the user to fill manually."""
from pathlib import Path


def extract_text(path: str | Path) -> str:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(path)
    if suffix in (".docx", ".doc"):
        if suffix == ".doc":
            raise ValueError("Legacy .doc is not supported — please upload .docx or PDF.")
        return _extract_docx(path)
    raise ValueError(f"Unsupported CV format: {suffix}. Upload a PDF or DOCX.")


def _extract_pdf(path: Path) -> str:
    import fitz  # PyMuPDF

    parts = []
    with fitz.open(path) as doc:
        for page in doc:
            parts.append(page.get_text())
    return "\n".join(parts).strip()


def _extract_docx(path: Path) -> str:
    import docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(p for p in parts if p and p.strip()).strip()
