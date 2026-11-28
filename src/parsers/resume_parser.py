"""PDF and DOCX resume parser with validation and ATS layout diagnostics."""

from __future__ import annotations

import io
import os
import re

import docx
import pymupdf

from src.config import MAX_UPLOAD_MB
from src.models import ParsedResume, ResumeLayoutStats
from src.utils.text_utils import (
    clean_text,
    deduplicate_preserve_order,
    detect_section_heading,
    ensure_https_url,
    extract_contact_info,
    extract_lines,
    GITHUB_RE,
    URL_RE,
    is_bullet_line,
    is_github_profile_url,
    is_project_deployment_url,
    is_role_or_project_header,
    strip_bullet_prefix,
)

MAX_FILE_SIZE_BYTES = MAX_UPLOAD_MB * 1024 * 1024
SUPPORTED_EXTENSIONS = {".pdf", ".docx"}


class ResumeParseError(Exception):
    """Raised when an uploaded resume is invalid, corrupted, or unreadable."""


def validate_uploaded_file(filename: str, file_bytes: bytes) -> str:
    """Validate file extension, size, and magic header; return normalized file type."""
    if not filename or not filename.strip():
        raise ResumeParseError("Uploaded file has no filename.")

    ext = os.path.splitext(filename.strip())[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ResumeParseError(
            f"Unsupported file format '{ext or 'unknown'}'. Please upload a PDF or DOCX file."
        )

    if not file_bytes:
        raise ResumeParseError("The uploaded file is empty (0 bytes).")

    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        raise ResumeParseError(
            f"File size ({len(file_bytes) / (1024 * 1024):.1f} MB) exceeds the 10 MB limit."
        )

    if ext == ".pdf":
        if not file_bytes.lstrip()[:5].startswith(b"%PDF"):
            raise ResumeParseError(
                "This file has a .pdf extension, but its contents are not a valid PDF document."
            )
        return "pdf"

    # DOCX is a ZIP-based OpenXML package starting with 'PK'.
    if not file_bytes[:2] == b"PK":
        raise ResumeParseError(
            "This file has a .docx extension, but its contents are not a valid Word (.docx) document."
        )
    return "docx"


def _detect_pdf_multi_column(page: pymupdf.Page) -> bool:
    """Detect side-by-side text blocks on a PDF page indicating multiple columns."""
    page_width = float(page.rect.width or 0)
    if page_width <= 0:
        return False

    left_blocks: list[tuple[float, float]] = []
    right_blocks: list[tuple[float, float]] = []

    for block in page.get_text("blocks"):
        if len(block) < 7 or block[6] != 0:
            continue
        x0, y0, x1, y1, text = block[0], block[1], block[2], block[3], block[4]
        if len((text or "").strip()) < 15:
            continue
        if x1 < page_width * 0.48:
            left_blocks.append((y0, y1))
        elif x0 > page_width * 0.50:
            right_blocks.append((y0, y1))

    # Multi-column is suspected if left and right blocks overlap vertically.
    for ly0, ly1 in left_blocks:
        for ry0, ry1 in right_blocks:
            if min(ly1, ry1) - max(ly0, ry0) > 10:
                return True
    return False


def _extract_pdf(file_bytes: bytes) -> tuple[str, ResumeLayoutStats, list[str], dict[str, str]]:
    """Extract text, ATS layout metadata, and embedded URI links from a PDF byte stream."""
    warnings: list[str] = []
    link_map: dict[str, str] = {}
    try:
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        raise ResumeParseError(f"Could not open PDF file: {exc}") from exc

    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ResumeParseError(
                "This PDF is password-protected. Please upload an unlocked PDF."
            )

        page_count = doc.page_count
        if page_count == 0:
            raise ResumeParseError("This PDF contains zero pages.")

        page_texts: list[str] = []
        image_count = 0
        multi_column_suspected = False
        top_lines: list[str] = []
        bottom_lines: list[str] = []

        for page in doc:
            text = page.get_text("text") or ""
            page_texts.append(text)
            image_count += len(page.get_images(full=True))
            if not multi_column_suspected and _detect_pdf_multi_column(page):
                multi_column_suspected = True

            # Preserve embedded PDF URI link annotations (e.g., "Project Title | Link" -> full https:// URL).
            page_lines_info = page.get_text("dict").get("blocks", [])
            line_rects: list[tuple[pymupdf.Rect, str]] = []
            for blk in page_lines_info:
                if blk.get("type") != 0:
                    continue
                for ln in blk.get("lines", []):
                    ln_text = "".join(sp.get("text", "") for sp in ln.get("spans", [])).strip()
                    if ln_text and ln.get("bbox"):
                        line_rects.append((pymupdf.Rect(ln["bbox"]), ln_text))

            for lnk in page.get_links():
                uri = str(lnk.get("uri") or "").strip()
                if not uri:
                    continue
                norm_uri = ensure_https_url(uri)
                if not norm_uri:
                    continue
                rect = lnk.get("from")
                anchor_text = ""
                if rect:
                    anchor_text = (page.get_textbox(rect) or "").strip()
                if anchor_text:
                    link_map[anchor_text] = norm_uri
                if rect:
                    l_rect = pymupdf.Rect(rect)
                    for r_box, ln_text in line_rects:
                        if r_box.intersects(l_rect) or abs((r_box.y0 + r_box.y1) - (l_rect.y0 + l_rect.y1)) <= 6:
                            link_map.setdefault(ln_text, norm_uri)
                            break

            non_empty = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if non_empty:
                top_lines.append(non_empty[0])
                bottom_lines.append(non_empty[-1])

        has_repeated_edge = page_count > 1 and (
            (len(set(top_lines)) < len(top_lines) and len(top_lines) >= 2)
            or (len(set(bottom_lines)) < len(bottom_lines) and len(bottom_lines) >= 2)
        )

        raw_text = "\n".join(page_texts)
        if image_count > 0:
            warnings.append(
                f"Detected {image_count} embedded image(s) in PDF. ATS systems cannot read text inside images."
            )
        if multi_column_suspected:
            warnings.append(
                "Multi-column layout detected in PDF. Many ATS parsers scramble side-by-side columns."
            )

        stats = ResumeLayoutStats(
            page_count=page_count,
            image_count=image_count,
            has_headers_or_footers=has_repeated_edge,
            multi_column_suspected=multi_column_suspected,
        )
        return raw_text, stats, warnings, link_map
    finally:
        doc.close()


def _is_docx_list_paragraph(paragraph: docx.text.paragraph.Paragraph) -> bool:
    """Return True if a Word paragraph uses List Bullet / list numbering XML formatting."""
    style_name = (paragraph.style.name if paragraph.style and paragraph.style.name else "").lower()
    if "bullet" in style_name or "list" in style_name:
        return True
    pPr = paragraph._p.pPr
    if pPr is not None and pPr.numPr is not None:
        return True
    return False


def _extract_docx(file_bytes: bytes) -> tuple[str, ResumeLayoutStats, list[str], dict[str, str]]:
    """Extract text, ATS layout metadata, and embedded hyperlinks from a Word (.docx) byte stream."""
    warnings: list[str] = []
    link_map: dict[str, str] = {}
    try:
        document = docx.Document(io.BytesIO(file_bytes))
    except Exception as exc:
        raise ResumeParseError(f"Could not open DOCX file: {exc}") from exc

    from docx.oxml.ns import qn

    paragraphs: list[str] = []
    for p in document.paragraphs:
        # Extract full paragraph text including w:hyperlink child runs (python-docx p.text omits w:hyperlink text!)
        full_parts: list[str] = []
        for child in p._p:
            tag = child.tag.split("}")[-1]
            if tag == "r":
                full_parts.append("".join(t.text or "" for t in child.findall(qn("w:t"))))
            elif tag == "hyperlink":
                r_id = child.get(qn("r:id"))
                link_text = "".join(t.text or "" for t in child.iter(qn("w:t"))).strip()
                if link_text:
                    full_parts.append(link_text)
                if r_id and r_id in p.part.rels:
                    target = str(p.part.rels[r_id].target_ref or "").strip()
                    norm_target = ensure_https_url(target)
                    if norm_target:
                        if link_text:
                            link_map[link_text] = norm_target
        text = "".join(full_parts).strip() or (p.text or "").strip()
        if not text:
            continue
        for child in p._p:
            if child.tag.split("}")[-1] == "hyperlink":
                r_id = child.get(qn("r:id"))
                if r_id and r_id in p.part.rels:
                    target = ensure_https_url(str(p.part.rels[r_id].target_ref or ""))
                    if target:
                        link_map.setdefault(text, target)
        # Preserve Word List Bullet XML markers as literal bullets for consistent re-parsing.
        if _is_docx_list_paragraph(p) and not is_bullet_line(text):
            paragraphs.append(f"• {text}")
        else:
            paragraphs.append(text)

    table_count = len(document.tables)
    table_lines: list[str] = []
    for table in document.tables:
        for row in table.rows:
            row_cells = deduplicate_preserve_order(
                cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()
            )
            if row_cells:
                table_lines.append(" | ".join(row_cells))

    has_headers_or_footers = False
    for section in document.sections:
        header_text = " ".join(p.text.strip() for p in section.header.paragraphs if p.text.strip())
        footer_text = " ".join(p.text.strip() for p in section.footer.paragraphs if p.text.strip())
        if header_text or footer_text:
            has_headers_or_footers = True
            break

    image_count = len(document.inline_shapes)
    if table_count > 0:
        warnings.append(
            f"Detected {table_count} table(s) in DOCX. Tables can cause ATS parsing errors."
        )
    if has_headers_or_footers:
        warnings.append(
            "Detected text in Word headers/footers. Keep contact info in the main body so ATS does not miss it."
        )
    if image_count > 0:
        warnings.append(
            f"Detected {image_count} embedded image(s)/shape(s) in DOCX."
        )

    combined_lines = paragraphs + table_lines
    raw_text = "\n".join(combined_lines)
    word_count = len(raw_text.split())
    estimated_pages = max(1, (word_count + 549) // 550)

    stats = ResumeLayoutStats(
        page_count=estimated_pages,
        table_count=table_count,
        image_count=image_count,
        has_headers_or_footers=has_headers_or_footers,
        multi_column_suspected=table_count > 0,
    )
    return raw_text, stats, warnings, link_map


def _split_sections_and_bullets(
    cleaned_text: str,
) -> tuple[dict[str, list[str]], list[str], list[str]]:
    """Group resume lines into canonical sections and extract bullet items."""
    sections: dict[str, list[str]] = {"header": []}
    detected_headings: list[str] = []
    bullets: list[str] = []

    current_section = "header"
    last_was_bullet = False
    pending_bullet_prefix = False
    raw_lines = extract_lines(cleaned_text)
    for line in raw_lines:
        heading = detect_section_heading(line)
        if heading:
            current_section = heading
            last_was_bullet = False
            pending_bullet_prefix = False
            if heading not in detected_headings:
                detected_headings.append(heading)
            sections.setdefault(current_section, [])
            continue

        # Handle standalone bullet symbol extracted on its own line in PDFs (e.g., "•\nCleaned data...").
        if line in {"•", "●", "▪", "▫", "◦", "‣", "⁃", "-", "–", "—", "*", "❖", "➢", "➤", "➔", "►", "▶", "·"}:
            pending_bullet_prefix = True
            continue
        if pending_bullet_prefix:
            line = f"• {line}"
            pending_bullet_prefix = False

        if is_bullet_line(line):
            sections.setdefault(current_section, []).append(line)
            cleaned_bullet = strip_bullet_prefix(line)
            if len(cleaned_bullet.split()) >= 1:
                bullets.append(cleaned_bullet)
                last_was_bullet = True
            else:
                last_was_bullet = False
            continue

        # Merge wrapped PDF continuation lines into the preceding bullet when clearly part of the same sentence.
        is_header_like = (
            current_section in {"experience", "internships", "projects"}
            and is_role_or_project_header(line)
            and bullets
            and bullets[-1].endswith((".", "!", "?"))
        )
        looks_like_continuation = bool(
            line
            and (
                line[0].islower()
                or (bullets and not bullets[-1].endswith((".", "!", "?")))
                or (len(line.split()) <= 4 and line.endswith("."))
            )
        )
        if (
            last_was_bullet
            and bullets
            and sections.get(current_section)
            and not is_header_like
            and "|" not in line
            and not re.match(r"^(?:19|20)\d{2}\b", line)
            and looks_like_continuation
        ):
            bullets[-1] = f"{bullets[-1]} {line}".strip()
            sections[current_section][-1] = f"{sections[current_section][-1]} {line}".strip()
            continue

        # Also merge orphaned wrapped sentence fragments (like "duplicates.") onto non-bullet descriptive lines.
        prev_lines = sections.get(current_section, [])
        if (
            prev_lines
            and current_section in {"experience", "internships", "projects"}
            and not is_role_or_project_header(prev_lines[-1])
            and not is_role_or_project_header(line)
            and (line[0].islower() or (len(line.split()) <= 4 and line.endswith(".")))
        ):
            prev_lines[-1] = f"{prev_lines[-1]} {line}".strip()
            continue

        last_was_bullet = False
        sections.setdefault(current_section, []).append(line)

    bullets = [b for b in bullets if len(b.split()) >= 3]

    # Also capture descriptive action lines inside Experience/Projects/Internships if bullets were omitted.
    if not bullets:
        for sec_name in ("experience", "internships", "projects"):
            for line in sections.get(sec_name, []):
                if len(line.split()) >= 6 and not re.match(r"^(?:19|20)\d{2}", line):
                    bullets.append(line)

    return sections, detected_headings, deduplicate_preserve_order(bullets)


def parse_resume(filename: str, file_bytes: bytes) -> ParsedResume:
    """Validate and parse a PDF or DOCX resume into a structured ParsedResume."""
    file_type = validate_uploaded_file(filename, file_bytes)
    if file_type == "pdf":
        raw_text, layout, warnings, link_map = _extract_pdf(file_bytes)
    else:
        raw_text, layout, warnings, link_map = _extract_docx(file_bytes)

    cleaned = clean_text(raw_text)
    non_empty_chars = len(re.sub(r"\s+", "", cleaned))
    words = cleaned.split()

    if non_empty_chars < 30 or len(words) < 10:
        raise ResumeParseError(
            "Almost no readable text could be extracted from this file. "
            "If it is a scanned image PDF, export a text-based PDF or DOCX instead."
        )

    lines = extract_lines(cleaned)
    sections, detected_headings, bullets = _split_sections_and_bullets(cleaned)
    contact = extract_contact_info(cleaned)

    # Enrich ContactInfo ONLY with personal profile URIs (never project repo or deployment URLs).
    for uri in link_map.values():
        low = uri.lower()
        if low.startswith("mailto:"):
            addr = uri[7:]
            if addr and addr not in contact.emails:
                contact.emails.append(addr)
        elif "linkedin.com" in low and uri not in contact.linkedin_urls:
            contact.linkedin_urls.append(uri)
        elif is_github_profile_url(uri) and uri not in contact.github_urls:
            contact.github_urls.append(uri)
        elif (
            low.startswith(("http://", "https://"))
            and "linkedin.com" not in low
            and "github.com" not in low
            and not is_project_deployment_url(uri)
        ):
            # Only add if this URI came from the header lines (top of resume)
            header_blob = "\n".join(sections.get("header", [])).lower()
            anchor_matches_header = any(
                ensure_https_url(v) == uri and k.lower() in header_blob
                for k, v in link_map.items()
            )
            if anchor_matches_header and uri not in contact.portfolio_urls and len(contact.portfolio_urls) < 3:
                contact.portfolio_urls.append(uri)

    layout.word_count = len(words)
    layout.line_count = len(lines)
    layout.bullet_count = len(bullets)
    layout.non_empty_chars = non_empty_chars

    return ParsedResume(
        filename=filename.strip(),
        file_type=file_type,
        raw_text=raw_text,
        cleaned_text=cleaned,
        lines=lines,
        bullets=bullets,
        sections=sections,
        detected_headings=detected_headings,
        contact=contact,
        layout=layout,
        warnings=warnings,
        link_map=link_map,
    )


def detect_missing_links(
    resume: ParsedResume,
    discovered_projects: list[dict] | None = None,
) -> dict[str, object]:
    """Identify missing LinkedIn profile, GitHub profile, and individual Project links."""
    c = resume.contact
    missing_linkedin = not any("linkedin.com" in u.lower() for u in (c.linkedin_urls or []))
    missing_github_profile = not any(is_github_profile_url(u) for u in (c.github_urls or []))

    discovered_with_urls = [
        str(p.get("title") or "").strip().lower()
        for p in (discovered_projects or [])
        if isinstance(p, dict) and str(p.get("url") or "").strip()
    ]

    def _is_discovered_project(title: str) -> bool:
        low_t = title.strip().lower()
        return any(
            d_t and (d_t in low_t or low_t in d_t)
            for d_t in discovered_with_urls
        )

    projects_lines = resume.sections.get("projects", [])
    link_map = resume.link_map or {}
    has_headers = any(is_role_or_project_header(ln) for ln in projects_lines)

    def _line_has_url_or_mapped_link(txt: str) -> bool:
        if URL_RE.search(txt) or GITHUB_RE.search(txt):
            return True
        low = txt.lower()
        for anchor, target in link_map.items():
            if not target or target.lower().startswith("mailto:") or "linkedin.com" in target.lower():
                continue
            if anchor.lower() == low or (len(anchor) >= 4 and anchor.lower() in low):
                return True
        return False

    projects_missing_links: list[str] = []
    if projects_lines:
        current_title = ""
        current_has_link = False
        current_has_bullets = False

        def _flush_proj() -> None:
            nonlocal current_title, current_has_link, current_has_bullets
            if current_title and not current_has_link:
                clean_title = re.sub(r"\s*\|\s*(?:link|github|repo|demo)\s*$", "", current_title, flags=re.I).strip(" -–—|:")
                if clean_title and not _is_discovered_project(clean_title) and clean_title not in projects_missing_links:
                    projects_missing_links.append(clean_title)
            current_title = ""
            current_has_link = False
            current_has_bullets = False

        for raw_ln in projects_lines:
            ln = raw_ln.strip()
            if not ln:
                continue
            if is_bullet_line(ln):
                current_has_bullets = True
                if _line_has_url_or_mapped_link(ln):
                    current_has_link = True
                if not has_headers and not current_title:
                    snippet = strip_bullet_prefix(ln)
                    short_title = snippet[:60] + ("..." if len(snippet) > 60 else "")
                    if (
                        not _line_has_url_or_mapped_link(ln)
                        and not _is_discovered_project(short_title)
                        and short_title not in projects_missing_links
                    ):
                        projects_missing_links.append(short_title)
                continue

            stripped_urls = URL_RE.sub("", GITHUB_RE.sub("", ln)).strip(" -–—|:")
            stripped_urls = re.sub(r"\b(?:link|github|repo|demo)\b", "", stripped_urls, flags=re.I).strip(" -–—|:")
            if not stripped_urls and _line_has_url_or_mapped_link(ln):
                current_has_link = True
                continue

            if current_title or current_has_bullets:
                _flush_proj()
            current_title = strip_bullet_prefix(ln)
            current_has_link = _line_has_url_or_mapped_link(ln)

        _flush_proj()

    return {
        "missing_linkedin": missing_linkedin,
        "missing_github_profile": missing_github_profile,
        "projects_missing_links": projects_missing_links,
        "has_any_missing": bool(missing_linkedin or missing_github_profile or projects_missing_links),
    }
