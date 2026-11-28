"""Tests for PDF and DOCX resume validation, extraction, and layout diagnostics."""

from __future__ import annotations

import io

import docx
import pymupdf
import pytest

from src.parsers.resume_parser import ResumeParseError, parse_resume


def _make_sample_pdf_bytes(text_lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 50
    for line in text_lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 16
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _make_sample_docx_bytes(with_table_and_header: bool = False) -> bytes:
    doc = docx.Document()
    if with_table_and_header:
        doc.sections[0].header.paragraphs[0].text = "Confidential Resume Header"
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Python"
        table.cell(0, 1).text = "SQL"

    for line in [
        "Rahul Sharma",
        "rahul.sharma@example.com | +91-9876543210 | linkedin.com/in/rahulsharma",
        "Summary",
        "Data Analyst with hands-on Python and SQL experience.",
        "Skills",
        "Python, SQL, Pandas, Git",
        "Experience",
        "• Built automated ETL scripts in Python processing 15,000 records daily.",
        "Education",
        "B.Tech in Computer Science, 2025",
    ]:
        doc.add_paragraph(line)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_parse_valid_pdf_resume() -> None:
    pdf_bytes = _make_sample_pdf_bytes(
        [
            "Anita Verma",
            "anita.verma@example.com | 9876543210",
            "Summary",
            "Junior Python developer focused on backend APIs.",
            "Skills",
            "Python, FastAPI, PostgreSQL, Git",
            "Projects",
            "- Built a REST API with FastAPI serving 500 daily requests.",
            "Education",
            "B.Sc Computer Science, 2025",
        ]
    )
    parsed = parse_resume("anita_resume.pdf", pdf_bytes)
    assert parsed.file_type == "pdf"
    assert "anita.verma@example.com" in parsed.contact.emails
    assert "summary" in parsed.detected_headings
    assert "skills" in parsed.detected_headings
    assert "projects" in parsed.detected_headings
    assert len(parsed.bullets) >= 1


def test_parse_docx_detects_tables_and_headers() -> None:
    docx_bytes = _make_sample_docx_bytes(with_table_and_header=True)
    parsed = parse_resume("rahul_resume.docx", docx_bytes)
    assert parsed.file_type == "docx"
    assert parsed.layout.table_count == 1
    assert parsed.layout.has_headers_or_footers is True
    assert len(parsed.warnings) >= 2


def test_parse_docx_preserves_word_list_bullet_style() -> None:
    doc = docx.Document()
    doc.add_paragraph("Riya Nair")
    doc.add_paragraph("riya@example.com | 9876543210")
    doc.add_paragraph("Experience")
    doc.add_paragraph("Built automated SQL reporting scripts in Python.", style="List Bullet")
    doc.add_paragraph("Analyzed weekly KPI metrics in Power BI.", style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)

    parsed = parse_resume("list_bullets.docx", buf.getvalue())
    assert parsed.layout.bullet_count == 2
    assert "Built automated SQL reporting scripts in Python." in parsed.bullets
    assert "Analyzed weekly KPI metrics in Power BI." in parsed.bullets


def test_parse_pdf_merges_wrapped_bullet_continuation_lines() -> None:
    pdf_bytes = _make_sample_pdf_bytes(
        [
            "Karan Verma",
            "karan@example.com | 9876543210",
            "Projects",
            "- Built an automated ETL pipeline in Python",
            "for cleaning weekly retail datasets.",
            "Education",
            "B.Tech Computer Science, 2025",
        ]
    )
    parsed = parse_resume("wrapped.pdf", pdf_bytes)
    assert any(
        "Built an automated ETL pipeline in Python for cleaning weekly retail datasets." in b
        for b in parsed.bullets
    )


def test_reject_invalid_or_corrupt_files() -> None:
    with pytest.raises(ResumeParseError, match="Unsupported file format"):
        parse_resume("notes.txt", b"hello world")

    with pytest.raises(ResumeParseError, match="empty"):
        parse_resume("empty.pdf", b"")

    with pytest.raises(ResumeParseError, match="not a valid PDF"):
        parse_resume("fake.pdf", b"NOT_A_PDF_CONTENT_AT_ALL")

    # Blank PDF with zero readable text
    doc = pymupdf.open()
    doc.new_page()
    blank_pdf = doc.tobytes()
    doc.close()
    with pytest.raises(ResumeParseError, match="Almost no readable text"):
        parse_resume("scanned.pdf", blank_pdf)
