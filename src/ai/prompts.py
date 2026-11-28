"""Fact-protected prompts for structured local Ollama inference."""

from __future__ import annotations

import json

HONESTY_SYSTEM_RULES = (
    "You are an expert career coach, ATS specialist, and technical editor. "
    "STRICT HONESTY RULES:\n"
    "1. NEVER invent companies, job titles, dates, projects, degrees, certifications, skills, or numbers.\n"
    "2. Only rephrase or organize facts explicitly present in the user's input.\n"
    "3. If a resume bullet lacks a measurable metric, do NOT fabricate percentages, dollar amounts, or user counts.\n"
    "4. NEVER guess or recall dataset sizes, row counts, or column counts from general memory "
    "(e.g., do NOT guess '51,290 records' for Global Superstore unless explicitly supplied in verified_metric or original).\n"
    "5. Return ONLY valid JSON matching the exact schema requested."
)


def build_jd_extraction_prompt(jd_text: str) -> tuple[str, str]:
    """Build prompts to extract structured fields from a job description."""
    system_prompt = (
        "You extract structured hiring requirements from job descriptions accurately. "
        "Do not invent skills not mentioned in the job description. Return ONLY valid JSON."
    )
    user_prompt = f"""Extract the following fields from the job description below as a JSON object:
{{
  "job_title": "string (empty if unclear)",
  "required_skills": ["list of required technical/domain skills"],
  "preferred_skills": ["list of nice-to-have or preferred skills"],
  "responsibilities": ["short bullet summaries of key job duties"],
  "qualifications": ["degree, years of experience, or certification requirements"],
  "keywords": ["important tools, methodologies, and domain keywords"]
}}

Job Description:
\"\"\"
{jd_text[:6000]}
\"\"\"
"""
    return system_prompt, user_prompt


def build_grammar_check_prompt(resume_text: str) -> tuple[str, str]:
    """Build prompts to detect real grammar, spelling, or clarity issues in resume text."""
    system_prompt = (
        HONESTY_SYSTEM_RULES
        + "\nFocus only on genuine spelling, grammar, tense consistency, or awkward phrasing."
    )
    user_prompt = f"""Review the resume text below for grammar, spelling, punctuation, or clarity issues.
Return ONLY valid JSON using this schema:
{{
  "issues": [
    {{
      "original_text": "exact short snippet from the resume",
      "issue_type": "Grammar | Spelling | Clarity | Tense",
      "explanation": "brief plain-English explanation",
      "suggested_fix": "corrected phrasing preserving the exact original facts"
    }}
  ]
}}
Return at most 10 high-value issues. If no issues are found, return {{"issues": []}}.

Resume Text:
\"\"\"
{resume_text[:5000]}
\"\"\"
"""
    return system_prompt, user_prompt


def build_bullet_rewrite_prompt(
    bullets: list[dict[str, str]],
    job_title: str,
    target_keywords: list[str],
    verified_metrics_by_id: dict[str, str] | None = None,
    project_context_by_id: dict[str, dict] | None = None,
) -> tuple[str, str]:
    """Build prompts to improve bullet clarity without inventing skills or metrics."""
    system_prompt = (
        HONESTY_SYSTEM_RULES
        + "\nWhen improving a bullet for the target role:\n"
        "- Follow the ATS Project/Experience formula: Action Verb + Technical Stack/Method + Business Problem Solved + Verified Repo Metric.\n"
        "- Example formula output: 'Built an automated Power BI and MySQL sales dashboard to uncover regional profit leaks across 1,173 records and 9 columns.'\n"
        "- Write in clean, recruiter-ready English modeled on top Data Analyst resumes.\n"
        "- Use strong action verbs such as Developed, Analyzed, Automated, Implemented, Optimized, "
        "Designed, Built, Improved, Created, Delivered, Streamlined, Evaluated, Visualized, Transformed, Managed, Executed.\n"
        "- Strict Length Limit: keep EVERY rewritten bullet strictly 18–25 words (1.5–2 lines, single crisp sentence).\n"
        "- Remove filler phrases like 'worked on', 'responsible for', 'helped with', 'in order to', or 'various'.\n"
        "- NEVER include raw filenames (.csv, .sql, .py, .ipynb) or nested parentheses in any bullet.\n"
        "- Expand key acronyms on first mention when present: 'Exploratory Data Analysis (EDA)', 'Key Performance Indicators (KPIs)', 'Common Table Expressions (CTEs)'.\n"
        "- If project_purpose is provided for a bullet, weave the real-world problem/purpose naturally alongside the technical stack.\n"
        "- Strict One-Metric-Per-Bullet rule: use the single verified_metric provided for that bullet ID only once; NEVER repeat the same metric across two bullets or twice inside the same sentence.\n"
        "- Always write metrics using exact digits from verified_metric / repo_metrics (e.g., '11 analytical SQL queries', NEVER 'eleven') and NEVER guess dataset sizes from memory.\n"
        "- If verified_metric contains dataset row/column counts (e.g., '1,173 records across 9 columns') or SQL counts, weave EVERY provided verified number naturally into the rewritten bullet(s) without changing the numbers.\n"
        "- If verified_metric is empty and the original bullet lacks numbers, improve it using truthful descriptive impact instead of inventing numbers, "
        "and set needs_metric_confirmation=true with a short metric_prompt.\n"
        "- NEVER insert a keyword from target_keywords unless the original bullet already describes that work."
    )
    enriched_bullets = []
    metrics_map = verified_metrics_by_id or {}
    context_map = project_context_by_id or {}
    for b in bullets[:12]:
        item = dict(b)
        if metrics_map.get(b["id"]):
            item["verified_metric"] = metrics_map[b["id"]]
        ctx = context_map.get(b["id"]) or {}
        if ctx.get("purpose"):
            item["project_purpose"] = ctx["purpose"]
        if ctx.get("repo_metrics"):
            item["repo_metrics"] = ctx["repo_metrics"]
        enriched_bullets.append(item)
    payload_json = json.dumps(enriched_bullets, indent=2)
    keywords_str = ", ".join(target_keywords[:15]) if target_keywords else "None specified"
    user_prompt = f"""Target Role: {job_title or 'Not specified'}
Context Keywords (use ONLY if truthfully supported by the original bullet): {keywords_str}

Improve each resume bullet below. Return ONLY valid JSON with this schema:
{{
  "rewrites": [
    {{
      "id": "same id as input",
      "improved": "rewritten bullet without leading bullet symbol",
      "rationale": "short explanation of what improved",
      "needs_metric_confirmation": true or false,
      "metric_prompt": "question asking user for a real metric if missing, else empty string"
    }}
  ]
}}

Input Bullets:
{payload_json}
"""
    return system_prompt, user_prompt


def build_tailored_summary_prompt(
    current_summary: str,
    verified_skills: list[str],
    experience_lines: list[str],
    job_title: str,
    required_skills: list[str],
) -> tuple[str, str]:
    """Build prompts for a concise, honest, third-person 2-3 sentence professional summary."""
    role_target = (job_title or "Target Role").strip()
    system_prompt = (
        HONESTY_SYSTEM_RULES
        + "\nWrite a concise 2-3 sentence ATS-friendly professional summary using ONLY the verified skills and experience provided.\n"
        + f"- EXACT ROLE MIRRORING: Include the exact Target Job Role '{role_target}' naturally inside the VERY FIRST sentence.\n"
        + "- STRICT THIRD-PERSON STYLE: NEVER use first-person pronouns ('I', 'my', 'me', 'mine', 'we', 'our', 'where I').\n"
        + "- Open directly with core role/degree identity + concrete technical execution + business value "
        + "(e.g., 'MCA (AI & Data Science) Data Analyst candidate with hands-on experience building interactive Power BI dashboards, automating SQL/Python data pipelines...').\n"
        + "- Expand acronyms on first mention: Exploratory Data Analysis (EDA), Key Performance Indicators (KPIs), Common Table Expressions (CTEs).\n"
        + "- NEVER wrap numbers, GPAs, or percentages in LaTeX '$' symbols (write '8.20/10', NEVER '$8.20/10$')."
    )
    user_prompt = f"""Target Job Title: {job_title or 'Target Role'}
Verified Skills (ONLY mention skills from this list or the experience lines): {", ".join(verified_skills[:20])}
Target Job Required Skills (for emphasis ONLY where verified): {", ".join(required_skills[:12])}
Current Summary: {current_summary or 'None provided'}
Verified Experience & Project Snippets:
{chr(10).join('- ' + line for line in experience_lines[:10])}

Return ONLY valid JSON:
{{
  "summary": "2-3 sentence factual professional summary",
  "notes": ["brief note on how it was tailored"]
}}
"""
    return system_prompt, user_prompt
