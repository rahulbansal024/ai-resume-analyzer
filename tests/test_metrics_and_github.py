"""Tests for Quantified Metrics Detection, GitHub Auto-Extraction, Skills Grouping, and Clean Resume Rendering."""

from __future__ import annotations

import base64
import io
import json

import pymupdf

from src.analysis.ats_analyzer import evaluate_ats, scan_missing_metrics
from src.analysis.job_matcher import analyze_job_match
from src.analysis.resume_improver import (
    apply_verified_metric_to_bullet,
    generate_bullet_rewrites,
    generate_smart_questions,
)
from src.generators.resume_builder import (
    build_optimized_resume_content,
    extract_verified_skills,
    generate_ats_docx,
    generate_ats_pdf,
)
from src.github_metrics import fetch_github_repo_metrics, parse_github_repo_url
from src.models import ContactInfo, ParsedJobDescription, ParsedResume, ResumeLayoutStats, UserConfirmations
from src.parsers.resume_parser import detect_missing_links, parse_resume
from src.utils.text_utils import extract_hard_metrics, has_measurable_metric, split_skills_outside_parens


def test_hard_metric_detection_handles_examples_and_ignores_years() -> None:
    assert has_measurable_metric("Processed 52,097 records from retail transactions.") is True
    assert has_measurable_metric("Served 27K customers across regional outlets.") is True
    assert has_measurable_metric("Supported 989M revenue reporting pipeline.") is True
    assert has_measurable_metric("Improved model with 36% accuracy and 20% reduction in errors.") is True
    assert has_measurable_metric("Resolved 10 ad-hoc requests per sprint.") is True
    assert "36%" in extract_hard_metrics("Achieved 36% accuracy on holdout test set.")

    assert has_measurable_metric("Built sales dashboard in Python 3 during 2024 - 2025.") is False
    assert has_measurable_metric("Deployed web service on AWS EC2 and S3.") is False


def test_step5_flags_entries_lacking_metrics_and_preserves_quantified_ones() -> None:
    resume = ParsedResume(
        filename="analyst.docx",
        file_type="docx",
        raw_text="",
        cleaned_text="",
        sections={
            "experience": [
                "Data Analyst Intern | Acme Corp | Jan 2024 - Jun 2024",
                "• Automated weekly reporting workflows using Python and SQL.",
                "• Built executive dashboards for stakeholders.",
                "Junior Analyst | Beta Inc | Jul 2023 - Dec 2023",
                "• Processed 52,097 records and resolved 10 ad-hoc requests weekly.",
            ],
            "projects": [
                "Sales Insights Dashboard | Power BI | https://github.com/alex/sales-bi",
                "• Built interactive Power BI dashboard for regional sales.",
                "Churn Predictor | Python",
                "• Trained classifier achieving 36% accuracy improvement over baseline.",
            ],
        },
        detected_headings=["experience", "projects"],
        contact=ContactInfo(name="Alex", github_urls=["https://github.com/alex"]),
        layout=ResumeLayoutStats(),
    )

    audit = evaluate_ats(resume, target_role="Data Analyst")
    flagged = audit.missing_metric_entries
    assert len(flagged) == 2

    exp_flag = [e for e in flagged if e.section == "Experience"][0]
    assert "Acme Corp" in exp_flag.entry_title
    assert len(exp_flag.unquantified_bullets) == 2
    assert exp_flag.bullet_ids == ["b1", "b2"]

    proj_flag = [e for e in flagged if e.section == "Projects"][0]
    assert "Sales Insights Dashboard" in proj_flag.entry_title
    assert proj_flag.github_url == "https://github.com/alex/sales-bi"
    assert proj_flag.bullet_ids == ["b4"]


def test_github_prioritizes_largest_csv_and_omits_raw_filenames() -> None:
    assert parse_github_repo_url("https://github.com/octocat/hello-world.git") == ("octocat", "hello-world")
    assert parse_github_repo_url("https://github.com/octocat") is None

    readme_md = (
        "# Retail Sales Analytics\n"
        "Analyzed 27K customers with 12 DAX measures and 6 KPIs in Power BI.\n"
        "Model achieved 89.4% accuracy.\n"
    )
    readme_b64 = base64.b64encode(readme_md.encode("utf-8")).decode("ascii")
    tiny_people_csv = "person_id,name\n" + "\n".join(f"{i},Person{i}" for i in range(1, 14)) + "\n"
    large_orders_csv = "order_id,customer_id,amount,region\n" + "\n".join(
        f"{i},{i % 500},99.5,West" for i in range(1, 1201)
    ) + "\n"
    sql_body = (
        "CREATE TABLE orders (id INT);\n"
        "CREATE TABLE customers (id INT);\n"
        "CREATE TABLE products (id INT);\n"
        + "\n".join(f"SELECT COUNT(*) FROM orders WHERE id > {i};" for i in range(11))
    )
    ipynb_body = json.dumps(
        {
            "cells": [
                {
                    "cell_type": "code",
                    "source": ["print(df.shape)"],
                    "outputs": [{"output_type": "stream", "text": ["Accuracy: 0.92"]}],
                }
            ]
        }
    )

    class _FakeResp:
        def __init__(self, status_code: int, json_data=None, text_data: str = ""):
            self.status_code = status_code
            self._json = json_data
            self.text = text_data

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._json

        def iter_content(self, chunk_size: int = 65536):
            yield self.text.encode("utf-8")

    class _FakeSession:
        def get(self, url: str, headers=None, timeout=10, stream=False):
            if url == "https://api.github.com/repos/alex/sales-bi":
                return _FakeResp(200, {"description": "Sales BI", "language": "Python", "default_branch": "main"})
            if url == "https://api.github.com/repos/alex/sales-bi/readme":
                return _FakeResp(200, {"encoding": "base64", "content": readme_b64})
            if url == "https://api.github.com/repos/alex/sales-bi/git/trees/main?recursive=1":
                return _FakeResp(
                    200,
                    {
                        "tree": [
                            {"type": "blob", "path": "data/people.csv", "size": len(tiny_people_csv)},
                            {"type": "blob", "path": "data/orders.csv", "size": len(large_orders_csv)},
                            {"type": "blob", "path": "sql/sales_analysis.sql", "size": len(sql_body)},
                            {"type": "blob", "path": "notebooks/model.ipynb", "size": len(ipynb_body)},
                        ]
                    },
                )
            if url.endswith("/data/people.csv"):
                return _FakeResp(200, text_data=tiny_people_csv)
            if url.endswith("/data/orders.csv"):
                return _FakeResp(200, text_data=large_orders_csv)
            if url.endswith("/sql/sales_analysis.sql"):
                return _FakeResp(200, text_data=sql_body)
            if url.endswith("/notebooks/model.ipynb"):
                return _FakeResp(200, text_data=ipynb_body)
            return _FakeResp(404)

    metrics = fetch_github_repo_metrics("https://github.com/alex/sales-bi", session=_FakeSession())  # type: ignore[arg-type]
    assert metrics.error == ""
    joined_facts = " | ".join(metrics.verified_facts)
    # Largest table (1,200 rows) selected; tiny 13-row table excluded; zero raw filenames!
    assert "1,200 records across 4 columns" in joined_facts
    assert "13 rows" not in joined_facts
    assert "3 relational SQL tables" in joined_facts
    assert "11 analytical SQL queries" in joined_facts
    for ext in (".csv", ".sql", ".py", ".ipynb"):
        assert ext not in joined_facts.lower()
        assert ext not in metrics.summary_metric.lower()


def test_one_metric_per_bullet_and_natural_synthesis() -> None:
    resume = ParsedResume(
        filename="r.docx",
        file_type="docx",
        raw_text="",
        cleaned_text="",
        sections={
            "projects": [
                "Retail MySQL & Power BI Analytics | https://github.com/alex/retail-bi",
                "• Designed normalized MySQL database schema for retail orders.",
                "• Built interactive Power BI dashboard for regional trends.",
            ]
        },
        detected_headings=["projects"],
        contact=ContactInfo(name="Alex"),
        layout=ResumeLayoutStats(),
    )
    confirmations = UserConfirmations(
        github_extracted_facts={
            "sq_metric_b1": {
                "repo_url": "https://github.com/alex/retail-bi",
                "bullet_ids": ["b1", "b2"],
                "verified_facts": ["3 relational SQL tables", "12 DAX measures"],
                "summary_metric": "3 relational SQL tables, 12 DAX measures",
            }
        }
    )
    rewrites = generate_bullet_rewrites(resume, confirmations=confirmations)
    assert len(rewrites) == 2
    # Each bullet gets strictly ONE distinct metric, naturally phrased without raw parentheses
    assert "3 relational SQL tables" in rewrites[0].improved
    assert "12 DAX measures" not in rewrites[0].improved
    assert "12 DAX measures" in rewrites[1].improved
    assert "3 relational SQL tables" not in rewrites[1].improved
    assert "(3 relational SQL tables)" not in rewrites[0].improved
    assert apply_verified_metric_to_bullet("Cleaned sales data.", "people.csv (13 rows)") == "Cleaned sales data covering 13 rows."


def test_grouped_skills_preserve_parentheses_without_splitting() -> None:
    raw = "Tools: Advanced Excel (Pivot Tables, XLOOKUP), Python (Pandas, NumPy), SQL (MySQL, PostgreSQL)"
    assert split_skills_outside_parens(raw.split(":", 1)[1]) == [
        "Advanced Excel (Pivot Tables, XLOOKUP)",
        "Python (Pandas, NumPy)",
        "SQL (MySQL, PostgreSQL)",
    ]

    resume = ParsedResume(
        filename="skills.docx",
        file_type="docx",
        raw_text=raw,
        cleaned_text=raw,
        sections={"skills": [raw]},
        detected_headings=["skills"],
        contact=ContactInfo(name="Alex"),
        layout=ResumeLayoutStats(),
    )
    jd = ParsedJobDescription(
        raw_text="Required: Python, Pandas, SQL, MySQL",
        required_skills=["Python", "Pandas", "SQL", "MySQL"],
    )
    match = analyze_job_match(resume, jd)
    skills = extract_verified_skills(resume, match, jd, UserConfirmations())
    assert "Advanced Excel (Pivot Tables, XLOOKUP)" in skills
    assert "Python (Pandas, NumPy)" in skills
    assert "SQL (MySQL, PostgreSQL)" in skills
    assert "XLOOKUP)" not in skills
    assert "NumPy)" not in skills
    # Avoids duplicating standalone "Python" or "Pandas" when already in "Python (Pandas, NumPy)"
    assert "Python" not in skills
    assert "Pandas" not in skills


def test_preserves_exact_role_titles_dates_and_merges_wrapped_pdf_bullets() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    lines = [
        "Priya Sharma",
        "priya@example.com | 9876543210",
        "Skills",
        "Tools: Advanced Excel (Pivot Tables, XLOOKUP), Python (Pandas, NumPy)",
        "Experience",
        "Data Analyst Intern | Tech Solutions Pvt. Ltd. | Jan 2024 - Jun 2024",
        "• Cleaned 52,097 retail records in Python and removed null",
        "duplicates.",
        "• Built Power BI dashboards for customer retention and",
        "segment insights.",
        "Education",
        "B.Tech Computer Science, 2024",
    ]
    y = 50
    for ln in lines:
        page.insert_text((50, y), ln, fontsize=11)
        y += 16
    pdf_bytes = doc.tobytes()
    doc.close()

    parsed = parse_resume("priya_resume.pdf", pdf_bytes)
    assert any("duplicates." in b for b in parsed.bullets)
    assert any("segment insights." in b for b in parsed.bullets)

    rewrites = generate_bullet_rewrites(parsed)
    # Role header with >8 words and exact dates must NOT be rewritten into a bullet
    assert all("Tech Solutions Pvt. Ltd." not in rw.original for rw in rewrites)

    confirmations = UserConfirmations(accepted_bullet_ids=[rw.id for rw in rewrites])
    content = build_optimized_resume_content(
        resume=parsed,
        jd=None,
        job_match=None,
        rewrites=rewrites,
        confirmations=confirmations,
    )
    # Exact company, title, and en-dash dates preserved; Tools used line appended cleanly at bottom
    assert content.experience_bullets[0] == "Data Analyst Intern | Tech Solutions Pvt. Ltd. | Jan 2024 – Jun 2024"
    assert all(b.startswith("• ") for b in content.experience_bullets[1:-1])
    assert content.experience_bullets[-1].startswith("Tools used:")
    assert not any(b.strip() in {"duplicates.", "segment insights."} for b in content.experience_bullets)
    assert not any("Performed data analytics" in b for b in content.experience_bullets)

    exported_pdf = generate_ats_pdf(content)
    exported_docx = generate_ats_docx(content)
    assert len(exported_pdf) > 100 and len(exported_docx) > 100
    re_parsed = parse_resume("exported.pdf", exported_pdf)
    assert "Data Analyst Intern | Tech Solutions Pvt. Ltd. | Jan 2024" in re_parsed.cleaned_text
    assert "Advanced Excel (Pivot Tables, XLOOKUP)" in re_parsed.cleaned_text


def test_apptest_steps_5_to_7_missing_metrics_and_github_flow(monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    from src.ai.ollama_client import OllamaStatus
    from src.github_metrics import GitHubRepoMetrics

    def _fake_fetch(url: str, *args, **kwargs) -> GitHubRepoMetrics:
        return GitHubRepoMetrics(
            repo_url="https://github.com/alex/retail-bi",
            owner="alex",
            repo="retail-bi",
            row_counts=["52,097 records across 12 columns"],
            dax_counts=["14 DAX measures"],
            verified_facts=["52,097 records across 12 columns", "14 DAX measures"],
            summary_metric="52,097 records across 12 columns, 14 DAX measures",
        )

    monkeypatch.setattr("ui.pages.smart_questions.fetch_github_repo_metrics", _fake_fetch)

    resume = ParsedResume(
        filename="resume.docx",
        file_type="docx",
        raw_text="Summary\nData Analyst.\nSkills\nPython (Pandas, NumPy), SQL\nProjects\nRetail BI | https://github.com/alex/retail-bi\n• Built sales dashboard in Power BI.",
        cleaned_text="Summary\nData Analyst.\nSkills\nPython (Pandas, NumPy), SQL\nProjects\nRetail BI | https://github.com/alex/retail-bi\n• Built sales dashboard in Power BI.",
        lines=[
            "Summary",
            "Data Analyst.",
            "Skills",
            "Python (Pandas, NumPy), SQL",
            "Projects",
            "Retail BI | https://github.com/alex/retail-bi",
            "• Built sales dashboard in Power BI.",
        ],
        bullets=["Built sales dashboard in Power BI."],
        sections={
            "summary": ["Data Analyst."],
            "skills": ["Python (Pandas, NumPy), SQL"],
            "projects": [
                "Retail BI | https://github.com/alex/retail-bi",
                "• Built sales dashboard in Power BI.",
            ],
        },
        detected_headings=["summary", "skills", "projects"],
        contact=ContactInfo(
            name="Alex",
            emails=["alex@example.com"],
            phones=["9876543210"],
            github_urls=["https://github.com/alex/retail-bi"],
        ),
        layout=ResumeLayoutStats(word_count=55, bullet_count=1),
    )

    at = AppTest.from_file(r"D:\ai-resume-analyzer\app.py", default_timeout=20)
    at.session_state["ollama_status"] = OllamaStatus(available=False, models=[], error="")
    at.session_state["target_job_role"] = "Data Analyst"
    at.session_state["parsed_resume"] = resume
    at.session_state["current_page"] = "ATS Analysis"
    at.run()

    assert not at.exception
    missing_entries = at.session_state["missing_metric_entries"]
    assert len(missing_entries) == 1
    assert missing_entries[0].section == "Projects"

    [b for b in at.button if "Continue to 6." in b.label][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Smart Questions"

    gh_inputs = [ti for ti in at.text_input if ti.key == "sq_github_input_sq_metric_b1"]
    assert len(gh_inputs) == 1
    assert gh_inputs[0].value == "https://github.com/alex/retail-bi"

    [b for b in at.button if b.key == "sq_continue_step7_btn"][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Optimization"

    rewrites = at.session_state["bullet_rewrites"]
    assert len(rewrites) == 1
    assert "52,097 records across 12 columns" in rewrites[0].improved
    assert rewrites[0].github_metric_source == "https://github.com/alex/retail-bi"
    assert ".csv" not in rewrites[0].improved.lower()


def test_missing_links_prompted_in_step6_and_injected_into_step9_and_step10(monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    from src.ai.ollama_client import OllamaStatus
    from src.github_metrics import GitHubRepoMetrics

    def _fake_fetch(url: str, *args, **kwargs) -> GitHubRepoMetrics:
        return GitHubRepoMetrics(
            repo_url="https://github.com/rahulbansal024/sales-bi",
            owner="rahulbansal024",
            repo="sales-bi",
            row_counts=["52,097 records across 12 columns"],
            dax_counts=["14 DAX measures"],
            verified_facts=["52,097 records across 12 columns", "14 DAX measures"],
            summary_metric="52,097 records across 12 columns",
        )

    monkeypatch.setattr("ui.pages.smart_questions.fetch_github_repo_metrics", _fake_fetch)

    resume = ParsedResume(
        filename="no_links.docx",
        file_type="docx",
        raw_text="Summary\nData Analyst.\nSkills\nPython, SQL, Power BI\nProjects\nSales Insights Dashboard\n• Built sales dashboard in Power BI.",
        cleaned_text="Summary\nData Analyst.\nSkills\nPython, SQL, Power BI\nProjects\nSales Insights Dashboard\n• Built sales dashboard in Power BI.",
        sections={
            "summary": ["Data Analyst."],
            "skills": ["Python, SQL, Power BI"],
            "projects": [
                "Sales Insights Dashboard",
                "• Built sales dashboard in Power BI.",
            ],
        },
        detected_headings=["summary", "skills", "projects"],
        contact=ContactInfo(
            name="Rahul Bansal",
            emails=["rahul@example.com"],
            phones=["9876543210"],
        ),
        layout=ResumeLayoutStats(word_count=45, bullet_count=1),
    )

    at = AppTest.from_file(r"D:\ai-resume-analyzer\app.py", default_timeout=20)
    at.session_state["ollama_status"] = OllamaStatus(available=False, models=[], error="")
    at.session_state["target_job_role"] = "Data Analyst"
    at.session_state["parsed_resume"] = resume
    at.session_state["current_page"] = "Upload Resume"
    at.run()
    assert not at.exception
    assert at.session_state["missing_links"]["missing_linkedin"] is True
    assert at.session_state["missing_links"]["missing_github_profile"] is True
    assert "Sales Insights Dashboard" in at.session_state["missing_links"]["projects_missing_links"]

    # Navigate to Step 6 -> Missing Profile & Project Links card should render all 3 fields
    at.sidebar.radio[0].set_value("Smart Questions").run()
    assert not at.exception

    li_in = [ti for ti in at.text_input if ti.key == "sq_missing_linkedin_input"]
    gh_in = [ti for ti in at.text_input if ti.key == "sq_missing_github_profile_input"]
    proj_in = [ti for ti in at.text_input if ti.key == "sq_missing_proj_link_0"]
    assert len(li_in) == 1 and len(gh_in) == 1 and len(proj_in) == 1

    li_in[0].input("linkedin.com/in/rahulbansal").run()
    [ti for ti in at.text_input if ti.key == "sq_missing_github_profile_input"][0].input("github.com/rahulbansal024").run()
    [ti for ti in at.text_input if ti.key == "sq_missing_proj_link_0"][0].input("github.com/rahulbansal024/sales-bi").run()

    [b for b in at.button if b.key == "sq_continue_step7_btn"][0].click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "Resume Optimization"

    # GitHub metric extraction triggered automatically from the entered project link
    rewrites = at.session_state["bullet_rewrites"]
    assert len(rewrites) == 1
    assert "52,097 records across 12 columns" in rewrites[0].improved

    # Step 9 & Step 10 include the injected LinkedIn, GitHub, and Project Link
    at.sidebar.radio[0].set_value("Resume Preview & Editing").run()
    assert not at.exception
    draft = at.session_state["optimized_content"]
    assert draft.contact_line == "rahul@example.com | 9876543210 | LinkedIn | GitHub"
    assert draft.contact_links["LinkedIn"] == "https://linkedin.com/in/rahulbansal"
    assert draft.contact_links["GitHub"] == "https://github.com/rahulbansal024"
    assert "Sales Insights Dashboard - Retail & E-Commerce | Power BI, DAX | Link" in draft.project_bullets
    assert draft.project_links["Sales Insights Dashboard - Retail & E-Commerce | Power BI, DAX | Link"] == "https://github.com/rahulbansal024/sales-bi"

    at.sidebar.radio[0].set_value("Export Center").run()
    assert not at.exception
    pdf_bytes = at.session_state["optimized_pdf_bytes"]
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        uris = {lnk.get("uri") for lnk in doc[0].get_links() if lnk.get("uri")}
    finally:
        doc.close()
    assert "https://linkedin.com/in/rahulbansal" in uris
    assert "https://github.com/rahulbansal024" in uris
    assert "https://github.com/rahulbansal024/sales-bi" in uris


def test_rejoin_wrapped_urls_and_strip_stray_slug() -> None:
    from src.utils.text_utils import clean_text, extract_github_repo_urls

    raw = (
        "Projects\n"
        "Global Sales Performance Dashboard | github.com/rahulbansal024/Global-Sales-Performance-\n"
        "Dashboard\n"
        "• Built interactive Power BI dashboard."
    )
    cleaned = clean_text(raw)
    assert "github.com/rahulbansal024/Global-Sales-Performance-Dashboard" in cleaned
    # Stray continuation line "Dashboard" alone must not remain as a standalone line
    assert "\nDashboard\n" not in cleaned
    assert extract_github_repo_urls(cleaned) == [
        "https://github.com/rahulbansal024/Global-Sales-Performance-Dashboard"
    ]


def test_auto_discovery_rate_limit_fallback_xlsx_and_post_llm_guarantee() -> None:
    import io
    import zipfile

    from src.analysis.ats_analyzer import auto_discover_and_enrich_projects
    from src.github_metrics import discover_github_repos_for_user, fetch_github_repo_metrics, fuzzy_match_project_to_repo

    # Build a minimal valid 1,174-row (1 header + 1,173 data rows) x 9-col XLSX in memory
    rows_xml = ['<row r="1">' + "".join(f'<c r="{chr(65 + c)}1" t="inlineStr"><is><t>Col{c}</t></is></c>' for c in range(9)) + "</row>"]
    for r in range(2, 1175):
        rows_xml.append(f'<row r="{r}"><c r="A{r}"><v>{r}</v></c><c r="I{r}"><v>10</v></c></row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(rows_xml)}</sheetData>'
        '</worksheet>'
    )
    xlsx_buf = io.BytesIO()
    with zipfile.ZipFile(xlsx_buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    xlsx_bytes = xlsx_buf.getvalue()

    class _FakeResp:
        def __init__(self, status_code: int, json_data=None, text_data: str = "", content_bytes: bytes | None = None):
            self.status_code = status_code
            self._json = json_data
            self.text = text_data
            self._bytes = content_bytes if content_bytes is not None else text_data.encode("utf-8")

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._json

        def iter_content(self, chunk_size: int = 65536):
            yield self._bytes

    class _RateLimitedGitHubSession:
        def get(self, url: str, headers=None, params=None, timeout=10, stream=False):
            # Force 403 rate limit on ALL api.github.com calls to test HTML + raw.githubusercontent.com fallback
            if "api.github.com" in url:
                return _FakeResp(403, {"message": "API rate limit exceeded"})
            if url == "https://github.com/rahulbansal024":
                return _FakeResp(
                    200,
                    text_data='<a href="/rahulbansal024/Global-Sales-Performance-Dashboard" itemprop="name codeRepository">Global-Sales-Performance-Dashboard</a>',
                )
            if url == "https://github.com/rahulbansal024/Global-Sales-Performance-Dashboard":
                return _FakeResp(
                    200,
                    text_data='<a href="/rahulbansal024/Global-Sales-Performance-Dashboard/blob/main/data/global_sales.xlsx">xlsx</a>',
                )
            if url.endswith("/main/README.md"):
                return _FakeResp(200, text_data="# Global Sales Performance Dashboard\nPower BI & SQL project.")
            if url.endswith("/main/data/global_sales.xlsx"):
                return _FakeResp(200, content_bytes=xlsx_bytes)
            return _FakeResp(404)

    session = _RateLimitedGitHubSession()
    repos = discover_github_repos_for_user("rahulbansal024", session=session)  # type: ignore[arg-type]
    assert len(repos) == 1
    matched = fuzzy_match_project_to_repo("Global Sales Performance Dashboard (Excel, MySQL, Power BI)", repos)
    assert matched is not None
    assert matched["url"] == "https://github.com/rahulbansal024/Global-Sales-Performance-Dashboard"

    metrics = fetch_github_repo_metrics(matched["url"], session=session)  # type: ignore[arg-type]
    assert metrics.repo_metrics == ["1,173 records", "9 columns"]

    resume = ParsedResume(
        filename="r.docx",
        file_type="docx",
        raw_text="",
        cleaned_text="",
        sections={
            "projects": [
                "Global Sales Performance Dashboard (Excel, MySQL, Power BI)",
                "• Built interactive Power BI dashboard for regional sales performance.",
            ]
        },
        detected_headings=["projects"],
        contact=ContactInfo(
            name="Rahul Bansal",
            emails=["rahul@example.com"],
            github_urls=["https://github.com/rahulbansal024"],
        ),
        layout=ResumeLayoutStats(),
    )
    confirmations = UserConfirmations()
    discovered = auto_discover_and_enrich_projects(resume, confirmations=confirmations, session=session)
    assert len(discovered) == 1
    assert discovered[0]["url"] == "https://github.com/rahulbansal024/Global-Sales-Performance-Dashboard"
    assert discovered[0]["repo_metrics"] == ["1,173 records", "9 columns"]

    # Missing-links check must NOT prompt for the auto-discovered project
    missing = detect_missing_links(resume, discovered_projects=discovered)
    assert missing["projects_missing_links"] == []

    # Post-LLM guarantee ensures BOTH 1,173 records and 9 columns appear in rewritten bullet
    class _WeakLLM:
        def chat_json(self, model, system_prompt, user_prompt, temperature=0.1):
            return {
                "rewrites": [
                    {
                        "id": "b1",
                        "improved": "Developed interactive Power BI dashboard for regional sales insights.",
                        "rationale": "Stronger verb.",
                        "needs_metric_confirmation": False,
                        "metric_prompt": "",
                    }
                ]
            }

    rewrites = generate_bullet_rewrites(
        resume,
        ollama_client=_WeakLLM(),  # type: ignore[arg-type]
        model="openai/gpt-oss-120b",
        confirmations=confirmations,
    )
    assert len(rewrites) == 1
    assert "1,173" in rewrites[0].improved
    assert "9 columns" in rewrites[0].improved


def test_project_header_strips_github_io_and_wrapped_url() -> None:
    from src.generators.resume_builder import _split_project_header_and_url
    from src.utils.text_utils import rejoin_wrapped_urls

    raw_pdf_text = (
        "PROJECTS\n"
        "Global Sales Performance Dashboard (Excel, MySQL, Power BI) — github.com/rahulbansal024/Global-Sales-Performance-\n"
        "Dashboard\n"
        "• Built regional revenue dashboard.\n"
        "Netflix UI Clone — rahulbansal024.github.io/netflix-clone\n"
        "• Implemented responsive streaming UI.\n"
    )
    cleaned = rejoin_wrapped_urls(raw_pdf_text)
    assert "github.com/rahulbansal024/Global-Sales-Performance-Dashboard" in cleaned
    assert "Global-Sales-Performance-\n" not in cleaned
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    assert "Dashboard" not in lines

    title, url = _split_project_header_and_url("Netflix UI Clone — rahulbansal024.github.io/netflix-clone | Link")
    assert title == "Netflix UI Clone"
    assert url == "https://rahulbansal024.github.io/netflix-clone"

    resume = ParsedResume(
        filename="resume.pdf",
        file_type="pdf",
        raw_text=cleaned,
        cleaned_text=cleaned,
        contact=ContactInfo(name="Rahul Bansal"),
        sections={
            "projects": [
                "Netflix UI Clone — rahulbansal024.github.io/netflix-clone | Link",
                "• Implemented responsive streaming UI.",
            ]
        },
        detected_headings=["projects"],
        layout=ResumeLayoutStats(),
    )
    optimized = build_optimized_resume_content(
        resume=resume,
        jd=None,
        job_match=None,
        rewrites=[],
        confirmations=UserConfirmations(),
    )
    proj_lines = optimized.project_bullets
    assert "Netflix UI Clone - Streaming Web UI | Link" in proj_lines
    assert all("rahulbansal024.github.io" not in line for line in proj_lines)
    assert optimized.project_links.get("Netflix UI Clone - Streaming Web UI | Link") == "https://rahulbansal024.github.io/netflix-clone"


def test_step7_deduplicates_repeated_metric_phrases_in_bullet() -> None:
    resume = ParsedResume(
        filename="resume.pdf",
        file_type="pdf",
        raw_text="",
        cleaned_text="",
        contact=ContactInfo(name="Rahul Bansal"),
        sections={
            "projects": [
                "Sales Data Analysis (MySQL) | https://github.com/rahulbansal024/Sales-Data-Analysis-MySQL",
                "• Analyzed sales records and revenue trends using SQL queries.",
            ]
        },
        detected_headings=["projects"],
        layout=ResumeLayoutStats(),
        link_map={
            "Sales Data Analysis (MySQL)": "https://github.com/rahulbansal024/Sales-Data-Analysis-MySQL",
        },
    )
    confirmations = UserConfirmations(
        github_repo_urls={
            "Sales Data Analysis (MySQL)": "https://github.com/rahulbansal024/Sales-Data-Analysis-MySQL",
        },
        github_extracted_facts={
            "Sales Data Analysis (MySQL)": {
                "repo_url": "https://github.com/rahulbansal024/Sales-Data-Analysis-MySQL",
                "bullet_ids": ["b1"],
                "verified_facts": ["11 analytical SQL queries"],
                "repo_metrics": ["11 analytical SQL queries"],
                "summary_metric": "11 analytical SQL queries",
            }
        },
    )

    class _DupMetricLLM:
        def chat_json(self, model, system_prompt, user_prompt, temperature=0.1):
            return {
                "rewrites": [
                    {
                        "id": "b1",
                        "improved": (
                            "Engineered 11 analytical SQL queries to evaluate regional performance "
                            "and discount trends across 11 analytical SQL queries."
                        ),
                        "rationale": "Added SQL metric.",
                        "needs_metric_confirmation": False,
                        "metric_prompt": "",
                    }
                ]
            }

    rewrites = generate_bullet_rewrites(
        resume,
        ollama_client=_DupMetricLLM(),  # type: ignore[arg-type]
        model="openai/gpt-oss-120b",
        confirmations=confirmations,
    )
    assert len(rewrites) == 1
    assert rewrites[0].improved.lower().count("11 analytical sql queries") == 1

    direct = apply_verified_metric_to_bullet(
        "Engineered 11 analytical SQL queries across regional sales segments.",
        "11 analytical SQL queries",
    )
    assert direct.lower().count("11 analytical sql queries") == 1


def test_readme_and_cleaned_csv_priority_over_raw_dumps() -> None:
    readme_md = (
        "# Global Sales Performance Dashboard\n"
        "Analyzed the cleaned dataset containing 1,173 records across 9 columns using MySQL and Power BI.\n"
    )
    readme_b64 = base64.b64encode(readme_md.encode("utf-8")).decode("ascii")
    cleaned_csv = "id,c1,c2,c3,c4,c5,c6,c7,c8\n" + "\n".join(f"{i},a,b,c,d,e,f,g,h" for i in range(1, 1174)) + "\n"
    raw_dump_csv = "id," + ",".join(f"c{i}" for i in range(1, 24)) + "\n" + "\n".join(
        f"{i}," + ",".join("x" for _ in range(23)) for i in range(1, 5001)
    ) + "\n"

    class _FakeResp:
        def __init__(self, status_code: int, json_data=None, text_data: str = ""):
            self.status_code = status_code
            self._json = json_data
            self.text = text_data

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self._json

        def iter_content(self, chunk_size: int = 65536):
            yield self.text.encode("utf-8")

    class _Session:
        def get(self, url: str, headers=None, timeout=10, stream=False):
            if url == "https://api.github.com/repos/alex/sales-dash":
                return _FakeResp(200, {"description": "Sales", "language": "SQL", "default_branch": "main"})
            if url == "https://api.github.com/repos/alex/sales-dash/readme":
                return _FakeResp(200, {"encoding": "base64", "content": readme_b64})
            if url == "https://api.github.com/repos/alex/sales-dash/git/trees/main?recursive=1":
                return _FakeResp(
                    200,
                    {
                        "tree": [
                            {"type": "blob", "path": "Dataset/raw_reference_dump.csv", "size": len(raw_dump_csv)},
                            {"type": "blob", "path": "Dataset/cleaned_sales.csv", "size": len(cleaned_csv)},
                        ]
                    },
                )
            if url.endswith("/Dataset/cleaned_sales.csv"):
                return _FakeResp(200, text_data=cleaned_csv)
            if url.endswith("/Dataset/raw_reference_dump.csv"):
                return _FakeResp(200, text_data=raw_dump_csv)
            return _FakeResp(404)

    metrics = fetch_github_repo_metrics("https://github.com/alex/sales-dash", session=_Session())  # type: ignore[arg-type]
    assert "1,173 records" in metrics.repo_metrics
    assert "9 columns" in metrics.repo_metrics
    assert all("5,000" not in item and "24 columns" not in item for item in metrics.repo_metrics)


def test_word_number_metrics_prevent_duplicate_across_suffix_and_prompt_blocks_memory() -> None:
    from src.ai.prompts import build_bullet_rewrite_prompt

    sys_p, _ = build_bullet_rewrite_prompt(
        bullets=[{"id": "b1", "section": "Projects", "original": "Built BI dashboard."}],
        job_title="Data Analyst",
        target_keywords=["Power BI"],
        verified_metrics_by_id={"b1": "1,173 records across 9 columns"},
    )
    assert "51,290" in sys_p
    assert "general memory" in sys_p.lower()

    resume = ParsedResume(
        filename="resume.pdf",
        file_type="pdf",
        raw_text="",
        cleaned_text="",
        contact=ContactInfo(name="Rahul Bansal"),
        sections={
            "projects": [
                "Sales Data Analysis (MySQL) | https://github.com/rahulbansal024/Sales-Data-Analysis-MySQL",
                "• Designed a normalized relational database schema in SQL for e-commerce transaction data.",
                "• Engineered complex multi-table queries to identify customer segments and revenue trends.",
            ]
        },
        detected_headings=["projects"],
        layout=ResumeLayoutStats(),
    )
    confirmations = UserConfirmations(
        github_extracted_facts={
            "Sales Data Analysis (MySQL)": {
                "repo_url": "https://github.com/rahulbansal024/Sales-Data-Analysis-MySQL",
                "bullet_ids": ["b1", "b2"],
                "verified_facts": ["3 relational SQL tables", "11 analytical SQL queries"],
                "repo_metrics": ["3 relational SQL tables", "11 analytical SQL queries"],
            }
        }
    )

    class _WordNumLLM:
        def chat_json(self, model, system_prompt, user_prompt, temperature=0.1):
            return {
                "rewrites": [
                    {
                        "id": "b1",
                        "improved": "Designed three relational SQL tables to model e-commerce transaction data.",
                        "rationale": "Used SQL table count.",
                        "needs_metric_confirmation": False,
                        "metric_prompt": "",
                    },
                    {
                        "id": "b2",
                        "improved": "Engineered eleven analytical SQL queries to identify high-value customer segments.",
                        "rationale": "Used SQL query count.",
                        "needs_metric_confirmation": False,
                        "metric_prompt": "",
                    },
                ]
            }

    rewrites = generate_bullet_rewrites(
        resume,
        ollama_client=_WordNumLLM(),  # type: ignore[arg-type]
        model="openai/gpt-oss-120b",
        confirmations=confirmations,
    )
    assert len(rewrites) == 2
    assert "across 3 relational SQL tables" not in rewrites[0].improved
    assert "across 11 analytical SQL queries" not in rewrites[1].improved
    assert "three relational SQL tables" in rewrites[0].improved
    assert "eleven analytical SQL queries" in rewrites[1].improved

    assert (
        apply_verified_metric_to_bullet(
            "Engineered eleven analytical SQL queries for customer segmentation.",
            "11 analytical SQL queries",
        )
        == "Engineered eleven analytical SQL queries for customer segmentation."
    )


def test_extract_project_purpose_and_step6_purpose_prompt_and_step7_ats_formula() -> None:
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    from src.github_metrics import _extract_purpose_from_readme

    readme = (
        "# Global Sales Performance Dashboard\n"
        "## Business Problem\n"
        "Businesses need visibility into regional profit leaks across product categories.\n"
        "## Tools Used\n"
        "- Excel\n- MySQL\n- Power BI\n"
    )
    extracted_purpose = _extract_purpose_from_readme(readme)
    assert "regional profit leaks" in extracted_purpose.lower()

    # Step 6 prompts ONLY for the project lacking clear purpose in bullets & README
    app_path = str(Path(__file__).resolve().parents[1] / "app.py")
    at = AppTest.from_file(app_path, default_timeout=20)
    at.run()
    at.session_state.target_job_role = "Data Analyst"
    at.session_state.parsed_resume = ParsedResume(
        filename="candidate.docx",
        file_type="docx",
        raw_text="",
        cleaned_text="",
        sections={
            "summary": ["Data Analyst skilled in SQL, Excel, and Power BI."],
            "skills": ["SQL, Excel, Power BI, Python"],
            "projects": [
                "Global Sales Dashboard | https://github.com/alex/sales-dash",
                "• Built an interactive dashboard in MySQL and Power BI.",
                "Churn Modeling System",
                "• Built a Python pipeline to predict customer churn across subscription tiers.",
            ],
            "education": ["B.Tech Computer Science, 2025"],
        },
        detected_headings=["summary", "skills", "projects", "education"],
        contact=ContactInfo(
            name="Alex",
            emails=["alex@example.com"],
            phones=["9876543210"],
            linkedin_urls=["https://linkedin.com/in/alex"],
            github_urls=["https://github.com/alex"],
        ),
        layout=ResumeLayoutStats(),
    )
    at.session_state.discovered_projects = [
        {
            "title": "Global Sales Dashboard",
            "url": "https://github.com/alex/sales-dash",
            "bullet_ids": ["b1"],
            "repo_metrics": ["1,173 records", "9 columns"],
            "purpose": "",
            "readme_purpose": "",
            "has_problem_in_bullets": False,
        },
        {
            "title": "Churn Modeling System",
            "url": "",
            "bullet_ids": ["b2"],
            "repo_metrics": [],
            "purpose": "",
            "readme_purpose": "",
            "has_problem_in_bullets": True,
        },
    ]
    at.session_state.current_page = "Smart Questions"
    at.run()

    purpose_inputs = [ti for ti in at.text_input if "problem or goal" in (ti.label or "").lower()]
    assert len(purpose_inputs) == 1
    assert "Global Sales Dashboard" in purpose_inputs[0].label
    purpose_inputs[0].set_value("Uncovered regional profit leaks across retail categories")
    at.run()

    confirmations_state = at.session_state.confirmations
    assert confirmations_state.project_purposes.get("Global Sales Dashboard") == (
        "Uncovered regional profit leaks across retail categories"
    )
    assert at.session_state.discovered_projects[0]["purpose"] == (
        "Uncovered regional profit leaks across retail categories"
    )

    # Step 7 passes project_purpose + repo_metrics to LLM prompt and allows all repo_metrics numbers
    captured_user_prompts: list[str] = []

    class _FormulaLLM:
        def chat_json(self, model, system_prompt, user_prompt, temperature=0.1):
            captured_user_prompts.append(user_prompt)
            assert "18–25 words" in system_prompt or "18-25 words" in system_prompt
            return {
                "rewrites": [
                    {
                        "id": "b1",
                        "improved": (
                            "Built an automated Power BI and MySQL sales dashboard to uncover "
                            "regional profit leaks across 1,173 records and 9 columns."
                        ),
                        "rationale": "Applied ATS action + stack + purpose + metric formula.",
                        "needs_metric_confirmation": False,
                        "metric_prompt": "",
                    },
                    {
                        "id": "b2",
                        "improved": "Engineered a Python pipeline to predict customer churn across subscription tiers.",
                        "rationale": "Preserved purpose.",
                        "needs_metric_confirmation": True,
                        "metric_prompt": "",
                    },
                ]
            }

    confirmations_state.github_extracted_facts = {
        "sq_metric_b1": {
            "repo_url": "https://github.com/alex/sales-dash",
            "bullet_ids": ["b1"],
            "verified_facts": ["1,173 records", "9 columns"],
            "repo_metrics": ["1,173 records", "9 columns"],
            "purpose": "Uncovered regional profit leaks across retail categories",
        }
    }
    rewrites = generate_bullet_rewrites(
        at.session_state.parsed_resume,
        ollama_client=_FormulaLLM(),  # type: ignore[arg-type]
        model="openai/gpt-oss-120b",
        confirmations=confirmations_state,
    )
    assert captured_user_prompts
    assert "Uncovered regional profit leaks" in captured_user_prompts[0]
    assert "1,173 records" in captured_user_prompts[0]
    assert "1,173 records" in rewrites[0].improved
    assert "9 columns" in rewrites[0].improved
    assert 15 <= len(rewrites[0].improved.split()) <= 25


def test_ats_structure_third_person_summary_categorized_skills_project_headers_and_tools_used() -> None:
    import docx

    from src.analysis.resume_improver import clean_summary_text, generate_tailored_summary

    raw_sum = "I am an MCA (Al & Data Science) student with $8.20/10$ CGPA, where I built Power BI dashboards and automated SQL pipelines."
    cleaned_sum = clean_summary_text(raw_sum)
    assert "$" not in cleaned_sum
    assert "8.20/10" in cleaned_sum
    assert "where I" not in cleaned_sum.lower()
    assert not any(tok in cleaned_sum.lower().split() for tok in ("i", "my", "me"))

    resume = ParsedResume(
        filename="candidate.docx",
        file_type="docx",
        raw_text="",
        cleaned_text=raw_sum,
        sections={
            "summary": [raw_sum],
            "skills": [
                "Power BI (DAX, Power Query), MySQL (Joins, CTES, Schema Design), Python (Pandas, NumPy), "
                "Statistical, Al, Git, GitHub, Logical Reasoning, Communication"
            ],
            "experience": [
                "Data Analyst Intern | Acme Analytics | Jan 2025 - Jun 2025",
                "• Cleaned retail datasets and built weekly executive KPI reporting dashboards using Power BI and SQL.",
            ],
            "projects": [
                "Global Sales Performance Dashboard (Excel, MySQL, Power BI) | https://github.com/rahulbansal024/Global-Sales-Performance-Dashboard",
                "• Integrated Excel, Power Query, MySQL, and Power BI to track regional profit leaks.",
            ],
            "education": ["MCA (AI & Data Science), 8.20/10 CGPA"],
        },
        detected_headings=["summary", "skills", "experience", "projects", "education"],
        contact=ContactInfo(
            name="Rahul Bansal",
            emails=["rahul@example.com"],
            phones=["9876543210"],
            linkedin_urls=["https://linkedin.com/in/rahulbansal"],
            github_urls=["https://github.com/rahulbansal024"],
        ),
        layout=ResumeLayoutStats(),
    )

    sq = generate_smart_questions(resume=resume, jd=None, ats_audit=None, job_match=None)
    exp_questions = [q for q in sq if q.section == "Experience"]
    assert len(exp_questions) >= 1
    assert "datasets cleaned" in exp_questions[0].question.lower() or "kpis automated" in exp_questions[0].question.lower()

    opt = build_optimized_resume_content(
        resume=resume,
        jd=None,
        job_match=None,
        rewrites=[],
        confirmations=UserConfirmations(),
        summary_text=generate_tailored_summary(resume, None, ["Power BI", "MySQL", "Python"]),
    )

    # (a) Third-person summary without '$'
    assert "$" not in opt.summary
    assert "8.20/10" in opt.summary
    assert "where i" not in opt.summary.lower()

    # (b) Categorized skills + cleaned typos + no unrequested filler soft skills
    skills_joined = "\n".join(opt.categorized_skills)
    assert "BI & Visualization:" in skills_joined
    assert "Databases & SQL:" in skills_joined
    assert "Programming & Data Analysis:" in skills_joined
    assert "Tools & Collaboration:" in skills_joined
    assert "CTEs" in skills_joined
    assert "CTES" not in skills_joined
    assert "Statistical Analysis" in skills_joined
    assert "AI" in skills_joined
    assert "Logical Reasoning" not in opt.skills
    assert "Communication" not in opt.skills

    # (c) Keyword-rich project headers: Title - Domain | Tools | Link
    assert any(
        line.startswith("Global Sales Performance Dashboard - Retail & E-Commerce | ")
        and line.endswith("| Link")
        and "Power BI" in line
        and "MySQL" in line
        for line in opt.project_bullets
    )

    # (d) Experience 'Tools used:' booster italicized in DOCX
    assert any(line.startswith("Tools used:") and "Power BI" in line for line in opt.experience_bullets)
    docx_bytes = generate_ats_docx(opt)
    doc = docx.Document(io.BytesIO(docx_bytes))
    tools_paras = [p for p in doc.paragraphs if p.text.startswith("Tools used:")]
    assert len(tools_paras) == 1
    assert all(r.italic for r in tools_paras[0].runs)

    # 1-page ATS PDF export still fits on 1 page
    pdf_bytes = generate_ats_pdf(opt)
    pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        assert pdf_doc.page_count == 1
    finally:
        pdf_doc.close()


def test_role_mirroring_acronym_expansion_en_dash_and_skill_crosscheck() -> None:
    import docx

    from src.analysis.resume_improver import generate_tailored_summary
    from src.analysis.role_profiles import build_default_role_jd

    jd = build_default_role_jd("Data Analyst")
    resume = ParsedResume(
        filename="candidate.docx",
        file_type="docx",
        raw_text="",
        cleaned_text="MCA student with $8.20/10$ CGPA, skilled in EDA, SQL, KPIs, and Python.",
        sections={
            "summary": ["Analytical MCA student skilled in EDA and SQL dashboards with $8.20/10$ CGPA."],
            "skills": ["Power BI, MySQL (Joins, CTES), Python (Pandas), Statistical, Docker"],
            "experience": [
                "Analytics Intern | FinCorp Pvt. Ltd. | Jun 2026 - Sep 2026",
                "• Automated weekly KPIs tracking dashboards in Power BI and ran EDA in Python.",
                "• Built revenue queries using CTEs and Joins in MySQL; second KPI report reduced manual work by 20%.",
            ],
            "projects": [
                "Global Sales Performance Dashboard | https://github.com/rahulbansal024/Global-Sales-Performance-Dashboard",
                "• Integrated MySQL, Excel, and Power BI to track regional sales and revenue KPIs.",
            ],
            "education": ["MCA (AI & Data Science), 2024 - 2026"],
        },
        detected_headings=["summary", "skills", "experience", "projects", "education"],
        contact=ContactInfo(
            name="Rahul Bansal",
            emails=["rahul@example.com"],
            phones=["9876543210"],
            linkedin_urls=["https://linkedin.com/in/rahulbansal"],
            github_urls=["https://github.com/rahulbansal024"],
        ),
        layout=ResumeLayoutStats(),
    )

    summary_text = generate_tailored_summary(resume, jd, ["Power BI", "MySQL", "Python"])
    opt = build_optimized_resume_content(
        resume=resume,
        jd=jd,
        job_match=None,
        rewrites=[],
        confirmations=UserConfirmations(),
        summary_text=summary_text,
    )

    first_sentence = opt.summary.split(".", 1)[0]
    assert "data analyst" in first_sentence.lower()
    assert "$" not in opt.summary
    assert "8.20/10" in opt.summary
    assert "mCA" not in opt.summary

    full_resume_text = "\n".join(
        [opt.summary, *opt.experience_bullets, *opt.internship_bullets, *opt.project_bullets]
    )
    assert "Exploratory Data Analysis (EDA)" in full_resume_text
    assert "Key Performance Indicators (KPIs)" in full_resume_text
    assert "Common Table Expressions (CTEs)" in full_resume_text
    # Ensure acronyms only expanded on first mention, not every occurrence
    assert full_resume_text.count("Key Performance Indicators (KPIs)") == 1

    assert "Data Analyst" in first_sentence
    assert "Analytics Intern | FinCorp Pvt. Ltd. | Jun 2026 – Sep 2026" in opt.experience_bullets
    assert "MCA (AI & Data Science), 2024 – 2026" in opt.education_lines
    assert any(ln.startswith("Tools used:") for ln in opt.experience_bullets)
    assert any("Programming & Data Analysis:" in c for c in opt.categorized_skills)
    assert "Docker" in opt.unshown_skills
    assert "Power BI" not in opt.unshown_skills

    docx_bytes = generate_ats_docx(opt)
    doc = docx.Document(io.BytesIO(docx_bytes))
    for sec in doc.sections:
        assert not any(p.text.strip() for p in sec.header.paragraphs)
        assert not any(p.text.strip() for p in sec.footer.paragraphs)
    assert doc.paragraphs[1].text.startswith("rahul@example.com | 9876543210")
