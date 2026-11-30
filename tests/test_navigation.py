"""Headless Streamlit AppTest suite verifying global navigation across all 10 steps."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from src.ai.ollama_client import OllamaStatus
from src.models import ContactInfo, ParsedResume, ResumeLayoutStats
from ui.state import PAGES


def _make_sample_resume() -> ParsedResume:
    return ParsedResume(
        filename="sample.docx",
        file_type="docx",
        raw_text="Summary\nAspiring Data Analyst.\nSkills\nPython, SQL, Excel\nProjects\n• Worked on building SQL reports.",
        cleaned_text="Summary\nAspiring Data Analyst.\nSkills\nPython, SQL, Excel\nProjects\n• Worked on building SQL reports.",
        lines=[
            "Summary",
            "Aspiring Data Analyst.",
            "Skills",
            "Python, SQL, Excel",
            "Projects",
            "• Worked on building SQL reports.",
        ],
        bullets=["Worked on building SQL reports."],
        sections={
            "summary": ["Aspiring Data Analyst."],
            "skills": ["Python, SQL, Excel"],
            "projects": ["• Worked on building SQL reports."],
        },
        detected_headings=["summary", "skills", "projects"],
        contact=ContactInfo(name="Alex", emails=["alex@example.com"], phones=["9876543210"]),
        layout=ResumeLayoutStats(word_count=65, bullet_count=1),
    )


def _boot_apptest(page: str = "Dashboard") -> AppTest:
    at = AppTest.from_file(r"D:\ai-resume-analyzer\app.py", default_timeout=20)
    at.session_state["ollama_status"] = OllamaStatus(available=False, models=[], error="")
    at.session_state["current_page"] = page
    at.run()
    return at


def test_sidebar_navigation_reaches_all_10_pages() -> None:
    at = _boot_apptest("Dashboard")
    at.session_state["target_job_role"] = "Data Analyst"
    at.session_state["parsed_resume"] = _make_sample_resume()
    at.run()

    for page_name in PAGES:
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception
        assert at.session_state["current_page"] == page_name
        assert at.session_state["sidebar_nav_radio"] == page_name


def test_full_workflow_continue_and_back_buttons() -> None:
    # 1. Dashboard -> 2. Target Job Role
    at = _boot_apptest("Dashboard")
    start_btn = [b for b in at.button if "Select Target Role" in b.label][0]
    start_btn.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Target Job Role"
    assert at.session_state["sidebar_nav_radio"] == "Target Job Role"

    # 2. Target Job Role -> 3. Upload Resume
    da_btn = [b for b in at.button if b.label == "Data Analyst"][0]
    da_btn.click().run()
    assert at.session_state["target_job_role"] == "Data Analyst"
    next_to_upload = [b for b in at.button if "Continue to Upload Resume" in b.label][0]
    next_to_upload.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Upload Resume"

    # Inject parsed resume (Streamlit file_uploader bytes are simulated cleanly via session_state)
    at.session_state["parsed_resume"] = _make_sample_resume()
    at.run()

    # 3. Upload Resume -> 4. Job Description
    next_to_jd = [b for b in at.button if "Continue to 4. Job Description" in b.label][0]
    next_to_jd.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Job Description"

    # 4. Job Description -> 5. ATS Analysis (Default Role Mode)
    skip_jd_btn = [b for b in at.button if "Skip JD & Use Default Role Mode" in b.label][0]
    skip_jd_btn.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "ATS Analysis"
    assert any("5. ATS Analysis" in h.value for h in at.header)

    # 5. ATS Analysis -> 6. Smart Questions
    to_sq_btn = [b for b in at.button if "Continue to 6. Smart Information Collection" in b.label][0]
    to_sq_btn.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Smart Questions"
    assert any("6. Smart Information Collection" in h.value for h in at.header)

    # Enter an optional Smart Question answer while leaving others blank
    contact_inputs = [ti for ti in at.text_input if ti.key == "sq_page_input_sq_contact_links"]
    assert len(contact_inputs) == 1
    contact_inputs[0].input("linkedin.com/in/alex-analyst").run()

    # 6. Smart Questions -> 7. Resume Optimization
    continue_step7 = [b for b in at.button if b.key == "sq_continue_step7_btn"][0]
    continue_step7.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Optimization"
    assert at.session_state["sidebar_nav_radio"] == "Resume Optimization"
    assert any("7. Resume Optimization" in h.value for h in at.header)
    assert (
        at.session_state["confirmations"].smart_question_answers.get("sq_contact_links")
        == "linkedin.com/in/alex-analyst"
    )

    # 7. Resume Optimization -> 8. Before & After Comparison
    to_comp_btn = [b for b in at.button if "Compare Before vs. After" in b.label][0]
    to_comp_btn.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Before & After Comparison"
    assert any("8. Before & After Score Comparison" in h.value for h in at.header)

    # Back button test: 8 -> 7
    back_to_opt = [b for b in at.button if "Back to Edit Optimization" in b.label][0]
    back_to_opt.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Optimization"

    # Forward again 7 -> 8 -> 9. Resume Preview & Editing -> 10. Export Center
    [b for b in at.button if "Compare Before vs. After" in b.label][0].click().run()
    [b for b in at.button if "Continue to 9. Resume Preview & Editing" in b.label][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Preview & Editing"
    assert any("9. Resume Preview & Final Editing" in h.value for h in at.header)

    [b for b in at.button if "Continue to 10. Export Center" in b.label][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Export Center"
    assert any("10. Export Center" in h.value for h in at.header)

    # Back button test: 10 -> 9
    [b for b in at.button if b.key == "export_back_btn"][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Preview & Editing"


def test_project_metrics_flow_and_export_center_pdf_docx() -> None:
    from src.parsers.resume_parser import parse_resume

    at = _boot_apptest("Dashboard")
    at.session_state["target_job_role"] = "Data Analyst"
    at.session_state["parsed_resume"] = _make_sample_resume()
    at.session_state["current_page"] = "Smart Questions"
    at.run()

    # Project metric question should be generated for unquantified project bullet b1.
    metric_inputs = [ti for ti in at.text_input if ti.key == "sq_page_input_sq_metric_b1"]
    assert len(metric_inputs) == 1
    metric_inputs[0].input("45,000 sales rows across 6 KPI dashboards").run()

    [b for b in at.button if b.key == "sq_continue_step7_btn"][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Optimization"

    # Navigate directly to Export Center and unlock downloads via honesty checkbox.
    at.sidebar.radio[0].set_value("Export Center").run()
    assert not at.exception
    assert any("10. Export Center" in h.value for h in at.header)

    ack_cb = [c for c in at.checkbox if c.key == "export_honesty_ack_cb"][0]
    ack_cb.check().run()
    assert not at.exception
    assert at.session_state["confirmations"].confirmed_honesty_declaration is True

    docx_bytes = at.session_state["optimized_docx_bytes"]
    pdf_bytes = at.session_state["optimized_pdf_bytes"]
    assert docx_bytes and docx_bytes[:2] == b"PK"
    assert pdf_bytes and pdf_bytes.lstrip()[:5].startswith(b"%PDF-")

    parsed_docx = parse_resume("exported.docx", docx_bytes)
    parsed_pdf = parse_resume("exported.pdf", pdf_bytes)
    assert "45,000 sales rows across 6 Key Performance Indicator (KPI) dashboards" in parsed_docx.cleaned_text
    assert "45,000 sales rows across 6 Key Performance Indicator (KPI) dashboards" in parsed_pdf.cleaned_text


def test_sidebar_collapsed_and_instant_ats_card_on_upload() -> None:
    import ast
    from pathlib import Path
    from io import BytesIO
    from docx import Document

    app_source = Path(r"D:\ai-resume-analyzer\app.py").read_text(encoding="utf-8")
    tree = ast.parse(app_source)
    page_config_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "set_page_config"
    ]
    assert len(page_config_calls) == 1
    kw_map = {kw.arg: ast.literal_eval(kw.value) for kw in page_config_calls[0].keywords if kw.arg}
    assert kw_map.get("initial_sidebar_state") == "collapsed"

    # Build a real DOCX resume in memory and parse it like Step 3 upload does.
    from src.parsers.resume_parser import parse_resume

    doc = Document()
    doc.add_paragraph("Rahul Sharma")
    doc.add_paragraph("rahul@example.com | +91-9876543210 | linkedin.com/in/rahul")
    doc.add_paragraph("Summary")
    doc.add_paragraph("Aspiring Data Analyst skilled in Python, SQL, and dashboards.")
    doc.add_paragraph("Skills")
    doc.add_paragraph("Python, SQL, Excel, Power BI")
    doc.add_paragraph("Projects")
    doc.add_paragraph("• Built sales KPI dashboard tracking 12 monthly metrics in Power BI.")
    buf = BytesIO()
    doc.save(buf)
    raw_bytes = buf.getvalue()
    parsed = parse_resume("rahul_resume.docx", raw_bytes)

    at = _boot_apptest("Upload Resume")
    at.session_state["target_job_role"] = "Data Analyst"
    at.session_state["parsed_resume"] = parsed
    at.session_state["uploaded_file_sig"] = ("rahul_resume.docx", len(raw_bytes))
    at.run()

    assert not at.exception
    assert at.session_state["ats_audit"] is not None
    assert at.session_state["job_match"] is not None

    rendered_markdown = "\n".join(m.value for m in at.markdown)
    assert "Instant ATS Score Summary" in rendered_markdown
    assert "Quick Score Breakdown" in rendered_markdown
    assert "Formatting &amp; Parsing" in rendered_markdown or "Formatting & Parsing" in rendered_markdown
    assert "Keyword Match" in rendered_markdown
    assert "Quantification &amp; Impact" in rendered_markdown or "Quantification & Impact" in rendered_markdown
    assert "Section Completeness" in rendered_markdown
    assert "Top 3 Quick Fixes" in rendered_markdown

    # Prominent CTA button advances cleanly to the next step (Step 4: Job Description).
    opt_btn = [b for b in at.button if b.key == "upload_continue_optimize_btn"][0]
    assert "Continue to Optimize & Boost Score" in opt_btn.label
    opt_btn.click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Job Description"

    # Step 5: ATS Analysis still works normally for full deep-dive diagnostics.
    at.sidebar.radio[0].set_value("ATS Analysis").run()
    assert not at.exception
    assert any("5. ATS Analysis" in h.value for h in at.header)
