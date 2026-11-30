"""Dark SaaS visual design system and reusable HTML/SVG UI components."""

from __future__ import annotations

import html
from typing import Iterable

from src.models import InstantATSSummary, OptimizedResumeContent
from src.utils.text_utils import is_bullet_line, strip_bullet_prefix

DARK_SAAS_CSS = """
<style>
    /* Global Dark Navy-Black SaaS Canvas */
    .stApp {
        background:
            radial-gradient(circle at 12% 8%, rgba(124, 58, 237, 0.16) 0%, transparent 38%),
            radial-gradient(circle at 88% 12%, rgba(59, 130, 246, 0.14) 0%, transparent 36%),
            linear-gradient(180deg, #070913 0%, #090D1A 100%) !important;
        color: #F8FAFC !important;
    }

    [data-testid="stHeader"] {
        background: transparent !important;
    }

    [data-testid="stAppViewContainer"] .main .block-container,
    .main .block-container,
    .block-container {
        padding-top: 3.5rem !important;
        padding-bottom: 2.5rem;
        max-width: 1280px;
    }

    /* Sidebar Styling */
    section[data-testid="stSidebar"] {
        background-color: #0B0F1E !important;
        border-right: 1px solid rgba(139, 92, 246, 0.18) !important;
    }
    section[data-testid="stSidebar"] * {
        color: #E2E8F0;
    }

    /* Sidebar Navigation Radio -> Sleek SaaS Nav Pills */
    section[data-testid="stSidebar"] div[role="radiogroup"] {
        gap: 0.3rem;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] label {
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 10px;
        padding: 0.45rem 0.7rem;
        transition: all 0.18s ease;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
        background-color: rgba(124, 58, 237, 0.14);
        border-color: rgba(139, 92, 246, 0.25);
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
        background: linear-gradient(90deg, rgba(124, 58, 237, 0.28) 0%, rgba(59, 130, 246, 0.18) 100%);
        border: 1px solid rgba(139, 92, 246, 0.55);
        color: #FFFFFF !important;
        font-weight: 600;
    }

    /* Brand Header in Sidebar */
    .rf-brand {
        display: flex;
        align-items: center;
        gap: 0.7rem;
        padding: 0.4rem 0.2rem 0.9rem 0.2rem;
        border-bottom: 1px solid rgba(148, 163, 184, 0.14);
        margin-bottom: 0.85rem;
    }
    .rf-brand-icon {
        width: 36px;
        height: 36px;
        border-radius: 10px;
        background: linear-gradient(135deg, #7C3AED 0%, #3B82F6 100%);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.1rem;
        font-weight: 800;
        color: #FFFFFF;
        box-shadow: 0 4px 14px rgba(124, 58, 237, 0.45);
    }
    .rf-brand-title {
        font-size: 1.05rem;
        font-weight: 700;
        color: #F8FAFC;
        line-height: 1.15;
    }
    .rf-brand-sub {
        font-size: 0.75rem;
        color: #94A3B8;
    }

    /* Dark Cards & Panels */
    .rf-card {
        background: linear-gradient(180deg, #111629 0%, #0D1222 100%);
        border: 1px solid rgba(124, 58, 237, 0.22);
        border-radius: 14px;
        padding: 1.15rem 1.25rem;
        margin-bottom: 0.9rem;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }
    .rf-card-title {
        font-size: 0.95rem;
        font-weight: 600;
        color: #F8FAFC;
        margin-bottom: 0.2rem;
    }
    .rf-card-sub {
        font-size: 0.82rem;
        color: #94A3B8;
        margin-bottom: 0.75rem;
    }

    /* Top Greeting Banner */
    .rf-hero {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 1rem;
        background: linear-gradient(135deg, rgba(17, 22, 41, 0.95) 0%, rgba(24, 28, 58, 0.95) 60%, rgba(30, 41, 82, 0.9) 100%);
        border: 1px solid rgba(139, 92, 246, 0.32);
        border-radius: 16px;
        padding: 1.3rem 1.5rem;
        margin-top: 0;
        margin-bottom: 1.15rem;
        box-shadow: 0 12px 32px rgba(7, 9, 19, 0.55);
    }
    .rf-hero h1 {
        margin: 0;
        font-size: 1.65rem;
        font-weight: 700;
        color: #FFFFFF;
        letter-spacing: -0.02em;
    }
    .rf-hero p {
        margin: 0.35rem 0 0 0;
        font-size: 0.93rem;
        color: #94A3B8;
    }
    .rf-gradient-text {
        background: linear-gradient(90deg, #A78BFA 0%, #60A5FA 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
    }

    /* KPI Stat Cards */
    .rf-kpi {
        background: linear-gradient(180deg, #12172B 0%, #0E1324 100%);
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 14px;
        padding: 1.05rem 1.15rem;
        height: 100%;
    }
    .rf-kpi-val {
        font-size: 1.65rem;
        font-weight: 700;
        color: #FFFFFF;
        line-height: 1.15;
    }
    .rf-kpi-label {
        font-size: 0.82rem;
        color: #94A3B8;
        margin-top: 0.35rem;
    }
    .rf-kpi-sub {
        font-size: 0.76rem;
        color: #A78BFA;
        margin-top: 0.25rem;
    }

    /* Primary Gradient Buttons */
    .stButton > button[kind="primary"],
    .stDownloadButton > button[kind="primary"] {
        background: linear-gradient(135deg, #7C3AED 0%, #4F46E5 55%, #3B82F6 100%) !important;
        color: #FFFFFF !important;
        border: none !important;
        border-radius: 10px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(124, 58, 237, 0.35) !important;
        transition: transform 0.15s ease, box-shadow 0.15s ease !important;
    }
    .stButton > button[kind="primary"]:hover,
    .stDownloadButton > button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 8px 24px rgba(124, 58, 237, 0.5) !important;
    }

    /* Secondary Dark Buttons */
    .stButton > button[kind="secondary"],
    .stDownloadButton > button[kind="secondary"] {
        background-color: #141A2E !important;
        color: #E2E8F0 !important;
        border: 1px solid rgba(139, 92, 246, 0.3) !important;
        border-radius: 10px !important;
        font-weight: 500 !important;
    }
    .stButton > button[kind="secondary"]:hover,
    .stDownloadButton > button[kind="secondary"]:hover {
        border-color: #8B5CF6 !important;
        background-color: #1A223C !important;
    }

    /* Inputs, TextAreas, Selectboxes, File Uploader & Containers */
    .stTextInput input,
    .stTextArea textarea,
    div[data-baseweb="select"] > div {
        background-color: #0D1222 !important;
        color: #F8FAFC !important;
        border: 1px solid rgba(148, 163, 184, 0.24) !important;
        border-radius: 10px !important;
    }
    .stTextInput input:focus,
    .stTextArea textarea:focus {
        border-color: #7C3AED !important;
        box-shadow: 0 0 0 1px #7C3AED !important;
    }
    div[data-testid="stFileUploaderDropzone"] {
        background-color: #0E1325 !important;
        border: 1px dashed rgba(139, 92, 246, 0.45) !important;
        border-radius: 14px !important;
    }
    div[data-testid="stMetric"] {
        background: linear-gradient(180deg, #111629 0%, #0D1222 100%) !important;
        border: 1px solid rgba(124, 58, 237, 0.22) !important;
        padding: 0.85rem 1rem !important;
        border-radius: 12px !important;
    }
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #0E1324;
        border-color: rgba(139, 92, 246, 0.22) !important;
        border-radius: 12px !important;
    }

    /* Tabs */
    button[data-baseweb="tab"] {
        color: #94A3B8 !important;
        font-weight: 500 !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        color: #FFFFFF !important;
        border-bottom-color: #7C3AED !important;
    }

    /* Pill Tags */
    .pill-tag {
        display: inline-block;
        padding: 0.24rem 0.68rem;
        margin: 0.18rem 0.28rem 0.18rem 0;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 500;
        background-color: rgba(124, 58, 237, 0.18);
        border: 1px solid rgba(139, 92, 246, 0.35);
        color: #DDD6FE;
    }
    .pill-match {
        background-color: rgba(34, 197, 94, 0.16);
        border-color: rgba(34, 197, 94, 0.4);
        color: #86EFAC;
    }
    .pill-missing {
        background-color: rgba(239, 68, 68, 0.16);
        border-color: rgba(239, 68, 68, 0.4);
        color: #FCA5A5;
    }
    .pill-partial {
        background-color: rgba(245, 158, 11, 0.16);
        border-color: rgba(245, 158, 11, 0.4);
        color: #FCD34D;
    }

    /* Horizontal Progress Bar Component */
    .rf-bar-row {
        margin-bottom: 0.65rem;
    }
    .rf-bar-header {
        display: flex;
        justify-content: space-between;
        font-size: 0.82rem;
        color: #CBD5E1;
        margin-bottom: 0.22rem;
    }
    .rf-bar-track {
        width: 100%;
        height: 7px;
        background-color: #1E293B;
        border-radius: 999px;
        overflow: hidden;
    }
    .rf-bar-fill {
        height: 100%;
        border-radius: 999px;
    }

    /* Onboarding Stepper (1 - 2 - 3) */
    .rf-stepper {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.6rem;
        margin-top: 0.4rem;
    }
    .rf-step {
        flex: 1;
        text-align: center;
    }
    .rf-step-circle {
        width: 34px;
        height: 34px;
        border-radius: 999px;
        margin: 0 auto 0.4rem auto;
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: 700;
        font-size: 0.85rem;
    }
    .rf-step-active {
        background: linear-gradient(135deg, #7C3AED 0%, #3B82F6 100%);
        color: #FFFFFF;
        box-shadow: 0 0 14px rgba(124, 58, 237, 0.55);
    }
    .rf-step-done {
        background-color: rgba(34, 197, 94, 0.2);
        border: 1px solid #22C55E;
        color: #86EFAC;
    }
    .rf-step-idle {
        background-color: #161D33;
        border: 1px solid #2B365A;
        color: #94A3B8;
    }
    .rf-step-label {
        font-size: 0.78rem;
        font-weight: 600;
        color: #E2E8F0;
    }
    .rf-step-desc {
        font-size: 0.71rem;
        color: #94A3B8;
    }

    /* Live Crisp White Resume Paper Preview (Reference Right Panel) */
    .rf-paper-frame {
        background-color: #0B0F1E;
        border: 1px solid rgba(139, 92, 246, 0.28);
        border-radius: 14px;
        padding: 1rem;
    }
    .rf-paper {
        background-color: #FFFFFF;
        color: #111827;
        border-radius: 8px;
        padding: 1.55rem 1.65rem;
        box-shadow: 0 14px 36px rgba(0, 0, 0, 0.45);
        font-family: "Calibri", "Segoe UI", Arial, sans-serif;
        font-size: 0.85rem;
        line-height: 1.42;
    }
    .rf-paper h1 {
        margin: 0 0 0.15rem 0;
        font-size: 1.35rem;
        font-weight: 700;
        color: #0F172A;
        letter-spacing: 0.02em;
        text-transform: uppercase;
    }
    .rf-paper-contact {
        font-size: 0.76rem;
        color: #475569;
        margin-bottom: 0.75rem;
    }
    .rf-paper h2 {
        margin: 0.75rem 0 0.3rem 0;
        font-size: 0.82rem;
        font-weight: 700;
        color: #1F3A5F;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        border-bottom: 1.5px solid #1F3A5F;
        padding-bottom: 0.14rem;
    }
    .rf-paper p {
        margin: 0.18rem 0;
        color: #1F2937;
    }
    .rf-paper ul {
        margin: 0.15rem 0 0.35rem 1.1rem;
        padding: 0;
    }
    .rf-paper li {
        margin-bottom: 0.18rem;
        color: #1F2937;
    }

    /* Instant ATS Score Card (Step 3) */
    .rf-instant-card {
        background: linear-gradient(135deg, rgba(17, 22, 41, 0.98) 0%, rgba(13, 18, 34, 0.98) 100%);
        border: 1px solid rgba(139, 92, 246, 0.36);
        border-radius: 16px;
        padding: 1.25rem 1.35rem;
        margin: 0.75rem 0 0.9rem 0;
        box-shadow: 0 14px 34px rgba(0, 0, 0, 0.42);
    }
    .rf-instant-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 0.65rem;
        margin-bottom: 1rem;
        padding-bottom: 0.75rem;
        border-bottom: 1px solid rgba(148, 163, 184, 0.14);
    }
    .rf-status-badge {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        padding: 0.3rem 0.8rem;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 700;
        letter-spacing: 0.01em;
    }
    .rf-instant-grid {
        display: flex;
        flex-wrap: wrap;
        gap: 1.35rem;
        align-items: center;
    }
    .rf-instant-gauge {
        flex: 0 0 auto;
        text-align: center;
        margin: 0 auto;
    }
    .rf-instant-bars {
        flex: 1 1 260px;
        min-width: 220px;
    }
    .rf-fixes-box {
        margin-top: 1rem;
        padding-top: 0.85rem;
        border-top: 1px solid rgba(148, 163, 184, 0.14);
    }
    .rf-fix-item {
        display: flex;
        align-items: flex-start;
        gap: 0.55rem;
        padding: 0.45rem 0.65rem;
        margin-bottom: 0.4rem;
        background: rgba(15, 23, 42, 0.65);
        border: 1px solid rgba(148, 163, 184, 0.14);
        border-radius: 10px;
        font-size: 0.84rem;
        color: #E2E8F0;
        line-height: 1.4;
    }
    .rf-fix-num {
        flex: 0 0 auto;
        width: 20px;
        height: 20px;
        border-radius: 999px;
        background: rgba(124, 58, 237, 0.28);
        border: 1px solid rgba(139, 92, 246, 0.5);
        color: #DDD6FE;
        font-size: 0.72rem;
        font-weight: 700;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        margin-top: 0.08rem;
    }
</style>
"""


def score_color(score: float) -> str:
    """Return emerald, amber, or coral accent color for a 0-100 score."""
    if score >= 75:
        return "#22C55E"
    if score >= 50:
        return "#F59E0B"
    return "#EF4444"


def score_status_label(score: float) -> str:
    """Return short human label displayed inside/below circular gauges."""
    if score >= 85:
        return "Excellent"
    if score >= 70:
        return "Strong"
    if score >= 50:
        return "Fair"
    return "Needs Work"


def render_circular_gauge_html(
    score: float,
    title: str,
    subtitle: str = "",
    size: int = 128,
) -> str:
    """Render an SVG circular progress gauge matching the dark SaaS reference."""
    clamped = max(0.0, min(100.0, float(score)))
    radius = 46
    circumference = 2 * 3.14159265 * radius
    offset = circumference * (1.0 - clamped / 100.0)
    color = score_color(clamped)
    status = score_status_label(clamped)
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle or status)

    return f"""
    <div class="rf-card" style="text-align:center; padding: 1rem;">
        <div class="rf-card-title">{safe_title}</div>
        <div style="margin: 0.45rem auto 0.25rem auto; width:{size}px; height:{size}px; position:relative;">
            <svg viewBox="0 0 110 110" width="{size}" height="{size}">
                <circle cx="55" cy="55" r="{radius}" fill="none" stroke="#1E293B" stroke-width="9" />
                <circle cx="55" cy="55" r="{radius}" fill="none" stroke="{color}" stroke-width="9"
                        stroke-linecap="round"
                        stroke-dasharray="{circumference:.2f}"
                        stroke-dashoffset="{offset:.2f}"
                        transform="rotate(-90 55 55)" />
                <text x="55" y="54" text-anchor="middle" fill="#FFFFFF" font-size="24" font-weight="700"
                      font-family="sans-serif">{clamped:.0f}</text>
                <text x="55" y="71" text-anchor="middle" fill="{color}" font-size="10.5" font-weight="600"
                      font-family="sans-serif">{html.escape(status)}</text>
            </svg>
        </div>
        <div class="rf-card-sub" style="margin-bottom:0;">{safe_sub}</div>
    </div>
    """


def render_progress_bars_html(items: Iterable[tuple[str, float, float]]) -> str:
    """Render horizontal progress bars: (label, score, max_score)."""
    rows: list[str] = []
    for label, score, max_score in items:
        pct = max(0.0, min(100.0, (score / max_score * 100.0) if max_score else 0.0))
        color = score_color(pct)
        rows.append(
            f"""
            <div class="rf-bar-row">
                <div class="rf-bar-header">
                    <span>{html.escape(label)}</span>
                    <span style="color:{color}; font-weight:600;">{pct:.0f}%</span>
                </div>
                <div class="rf-bar-track">
                    <div class="rf-bar-fill" style="width:{pct:.1f}%; background: linear-gradient(90deg, {color}, #60A5FA);"></div>
                </div>
            </div>
            """
        )
    return "".join(rows)


def render_kpi_card_html(value: str, label: str, sublabel: str = "") -> str:
    """Render a dark SaaS KPI card matching the reference top row."""
    return f"""
    <div class="rf-kpi">
        <div class="rf-kpi-val">{html.escape(value)}</div>
        <div class="rf-kpi-label">{html.escape(label)}</div>
        <div class="rf-kpi-sub">{html.escape(sublabel)}</div>
    </div>
    """


def render_stepper_html(step1_done: bool, step2_done: bool, step3_done: bool) -> str:
    """Render the 1 -> 2 -> 3 onboarding progress stepper from the reference bottom row."""
    steps = [
        ("1", "Role & Upload", "Target role + PDF/DOCX", step1_done, not step1_done),
        ("2", "ATS & JD Audit", "Score + missing keywords", step2_done, step1_done and not step2_done),
        ("3", "Optimize & Export", "Rewrite + DOCX / PDF", step3_done, step2_done and not step3_done),
    ]
    blocks: list[str] = []
    for num, title, desc, done, active in steps:
        cls = "rf-step-done" if done else ("rf-step-active" if active else "rf-step-idle")
        badge = "✓" if done else num
        blocks.append(
            f"""
            <div class="rf-step">
                <div class="rf-step-circle {cls}">{badge}</div>
                <div class="rf-step-label">{html.escape(title)}</div>
                <div class="rf-step-desc">{html.escape(desc)}</div>
            </div>
            """
        )
    return f'<div class="rf-card"><div class="rf-card-title">Quick Onboarding Path</div><div class="rf-stepper">{"".join(blocks)}</div></div>'


def _preview_section_html(title: str, lines: list[str]) -> str:
    if not lines:
        return ""
    parts = [f"<h2>{html.escape(title)}</h2>"]
    in_list = False
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if is_bullet_line(text):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{html.escape(strip_bullet_prefix(text))}</li>")
        elif text.lower().startswith("tools used:"):
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(
                f'<p style="font-style:italic; color:#334155; font-size:0.8rem; margin-top:0.12rem;">'
                f"{html.escape(text)}</p>"
            )
        else:
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<p><strong>{html.escape(text)}</strong></p>")
    if in_list:
        parts.append("</ul>")
    return "".join(parts)


def render_resume_paper_preview_html(content: OptimizedResumeContent) -> str:
    """Render a crisp white live resume preview inside a dark frame (reference top-right panel)."""
    parts: list[str] = [
        f"<h1>{html.escape(content.header_name)}</h1>",
    ]
    if content.contact_line:
        parts.append(f'<div class="rf-paper-contact">{html.escape(content.contact_line)}</div>')
    if content.summary:
        parts.append(f"<h2>Professional Summary</h2><p>{html.escape(content.summary)}</p>")
    if getattr(content, "categorized_skills", None):
        sk_html = []
        for row in content.categorized_skills:
            if ":" in row:
                cat, rest = row.split(":", 1)
                sk_html.append(f"<p><strong>{html.escape(cat.strip())}:</strong> {html.escape(rest.strip())}</p>")
            else:
                sk_html.append(f"<p>{html.escape(row)}</p>")
        parts.append(f"<h2>Skills</h2>{''.join(sk_html)}")
    elif content.skills:
        parts.append(f"<h2>Skills</h2><p>{html.escape(', '.join(content.skills))}</p>")

    parts.append(_preview_section_html("Experience", content.experience_bullets))
    parts.append(_preview_section_html("Internships", content.internship_bullets))
    parts.append(_preview_section_html("Projects", content.project_bullets))
    parts.append(_preview_section_html("Education", content.education_lines))
    parts.append(_preview_section_html("Certifications", content.certifications_lines))
    for sec_title, sec_lines in content.additional_sections.items():
        parts.append(_preview_section_html(sec_title, sec_lines))

    return f"""
    <div class="rf-paper-frame">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.65rem;">
            <span style="font-size:0.85rem; font-weight:600; color:#E2E8F0;">Live 1-Page ATS Resume Preview</span>
            <span class="pill-tag pill-match" style="margin:0;">1-Page ATS Safe</span>
        </div>
        <div class="rf-paper">
            {"".join(parts)}
        </div>
    </div>
    """


def render_instant_ats_card_html(
    summary: InstantATSSummary,
    target_role: str = "",
) -> str:
    """Render the Instant ATS Score Summary Card shown immediately after resume upload."""
    clamped = max(0.0, min(100.0, float(summary.overall_score)))
    radius = 46
    circumference = 2 * 3.14159265 * radius
    offset = circumference * (1.0 - clamped / 100.0)

    tone_styles = {
        "ready": ("#22C55E", "rgba(34, 197, 94, 0.16)", "rgba(34, 197, 94, 0.45)", "#86EFAC"),
        "good": ("#38BDF8", "rgba(56, 189, 248, 0.16)", "rgba(56, 189, 248, 0.45)", "#7DD3FC"),
        "fair": ("#F59E0B", "rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.45)", "#FCD34D"),
        "needs_work": ("#EF4444", "rgba(239, 68, 68, 0.16)", "rgba(239, 68, 68, 0.45)", "#FCA5A5"),
    }
    stroke_color, badge_bg, badge_border, badge_text = tone_styles.get(
        summary.status_tone,
        tone_styles["fair"],
    )

    mode_text = summary.analysis_mode
    if target_role.strip():
        mode_text = f"{summary.analysis_mode} • Target: {target_role.strip()}"

    bars_html = render_progress_bars_html(summary.breakdown)

    if summary.quick_fixes:
        fixes_items = "".join(
            f'<div class="rf-fix-item"><span class="rf-fix-num">{idx}</span><span>{html.escape(fix)}</span></div>'
            for idx, fix in enumerate(summary.quick_fixes, start=1)
        )
    else:
        fixes_items = (
            '<div class="rf-fix-item" style="border-color:rgba(34,197,94,0.35); color:#86EFAC;">'
            "No critical ATS issues detected — your resume already meets core ATS benchmarks!"
            "</div>"
        )

    return f"""
    <div class="rf-instant-card">
        <div class="rf-instant-header">
            <div>
                <div class="rf-card-title" style="font-size:1.05rem; margin-bottom:0.15rem;">
                    Instant ATS Score Summary
                </div>
                <div class="rf-card-sub" style="margin-bottom:0;">
                    {html.escape(mode_text)}
                </div>
            </div>
            <span class="rf-status-badge"
                  style="background:{badge_bg}; border:1px solid {badge_border}; color:{badge_text};">
                ● {html.escape(summary.status_label)}
            </span>
        </div>
        <div class="rf-instant-grid">
            <div class="rf-instant-gauge">
                <svg viewBox="0 0 110 110" width="128" height="128">
                    <circle cx="55" cy="55" r="{radius}" fill="none" stroke="#1E293B" stroke-width="9" />
                    <circle cx="55" cy="55" r="{radius}" fill="none" stroke="{stroke_color}" stroke-width="9"
                            stroke-linecap="round"
                            stroke-dasharray="{circumference:.2f}"
                            stroke-dashoffset="{offset:.2f}"
                            transform="rotate(-90 55 55)" />
                    <text x="55" y="54" text-anchor="middle" fill="#FFFFFF" font-size="24" font-weight="700"
                          font-family="sans-serif">{clamped:.0f}</text>
                    <text x="55" y="71" text-anchor="middle" fill="#94A3B8" font-size="10" font-weight="600"
                          font-family="sans-serif">/ 100 ATS</text>
                </svg>
            </div>
            <div class="rf-instant-bars">
                <div style="font-size:0.82rem; font-weight:600; color:#CBD5E1; margin-bottom:0.55rem;">
                    Quick Score Breakdown
                </div>
                {bars_html}
            </div>
        </div>
        <div class="rf-fixes-box">
            <div style="font-size:0.84rem; font-weight:600; color:#F8FAFC; margin-bottom:0.5rem;">
                Top 3 Quick Fixes
            </div>
            {fixes_items}
        </div>
    </div>
    """
