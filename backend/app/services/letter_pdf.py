"""Renders the user-approved cover letter text to a simple PDF so the apply
co-pilot can attach it to "upload cover letter" fields."""
from pathlib import Path

from ..config import settings


def letter_to_pdf(text: str, application_id: int) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    out = settings.generated_dir / f"cover_letter_app_{application_id}.pdf"
    doc = SimpleDocTemplate(
        str(out),
        pagesize=A4,
        leftMargin=2.5 * cm,
        rightMargin=2.5 * cm,
        topMargin=2.5 * cm,
        bottomMargin=2.5 * cm,
    )
    style = ParagraphStyle(
        "Body", fontName="Helvetica", fontSize=11, leading=15.5
    )
    story = []
    for para in (text or "").split("\n\n"):
        clean = para.strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if clean:
            story.append(Paragraph(clean.replace("\n", "<br/>"), style))
            story.append(Spacer(1, 10))
    doc.build(story)
    return out
