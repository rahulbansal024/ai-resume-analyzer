"""Deterministic ATS compatibility analyzer with transparent 7-criterion scoring."""

from __future__ import annotations

import re

from src.analysis.role_profiles import get_role_profile
from src.github_metrics import (
    discover_github_repos_for_user,
    extract_github_username_from_urls,
    fetch_github_repo_metrics,
    fuzzy_match_project_to_repo,
    parse_github_repo_url,
)
from src.models import (
    ATSAudit,
    ATSCriterionScore,
    InstantATSSummary,
    JobMatchResult,
    MissingMetricEntry,
    ParsedJobDescription,
    ParsedResume,
    UserConfirmations,
)
from src.utils.text_utils import (
    ensure_https_url,
    extract_github_repo_urls,
    has_measurable_metric,
    is_bullet_line,
    is_role_or_project_header,
    skill_in_text,
    starts_with_strong_verb,
    strip_bullet_prefix,
)

STANDARD_ATS_HEADINGS = ("summary", "skills", "experience", "projects", "education")

SPELLING_CHECK_TERMS: tuple[str, ...] = (
    "recieve", "occured", "seperate", "acheivement", "managment", "experiance",
    "responsbility", "responsibilites", "developement", "algoritm", "databse",
    "anaylsis", "programing", "langauge", "sucessful", "enviroment",
    "performace", "optmized", "teh",
)

UNNECESSARY_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "References filler phrase",
        re.compile(r"\breferences\s+(?:are\s+)?available\s+(?:upon|on)\s+request\b", re.I),
        "Remove 'References available upon request'—employers request references separately when needed.",
    ),
    (
        "Generic document label ('Curriculum Vitae' / 'Resume')",
        re.compile(r"^\s*(?:curriculum\s+vitae|resume)\s*$", re.I | re.M),
        "Replace generic 'Resume' or 'CV' title with your full name at the top.",
    ),
    (
        "Personal bio details (DOB / marital status / nationality)",
        re.compile(
            r"\b(?:date\s+of\s+birth|d\.?o\.?b\.?|marital\s+status|father'?s\s+name|nationality|passport\s+no)\b",
            re.I,
        ),
        "Remove personal details such as date of birth, marital status, or nationality for ATS & privacy best practices.",
    ),
]


def _status_label(score: float, max_score: float) -> str:
    ratio = score / max_score if max_score else 0.0
    if ratio >= 0.8:
        return "Pass"
    if ratio >= 0.5:
        return "Warning"
    return "Needs Work"


def _is_entry_header_line(line: str) -> bool:
    """Return True when a non-bullet line in Experience/Projects looks like a role or project title."""
    return is_role_or_project_header(line)


def scan_missing_metrics(resume: ParsedResume) -> list[MissingMetricEntry]:
    """Scan Experience, Internships, and Projects bullets for hard metrics and flag entries lacking numbers."""
    target_sections = (
        ("experience", "Experience"),
        ("internships", "Internships"),
        ("projects", "Projects"),
    )

    # First assign bullet IDs matching _collect_section_bullets (b1, b2, ... up to 12).
    bullet_id_map: dict[tuple[str, str], str] = {}
    seen_bullets: set[str] = set()
    idx = 1
    for sec_key, _ in target_sections:
        for line in resume.sections.get(sec_key, []):
            cleaned = strip_bullet_prefix(line)
            if len(cleaned.split()) < 5:
                continue
            if _is_entry_header_line(line):
                continue
            low = cleaned.lower()
            if low in seen_bullets:
                continue
            seen_bullets.add(low)
            if idx <= 12:
                bullet_id_map[(sec_key, low)] = f"b{idx}"
            idx += 1

    default_github = resume.contact.github_urls[0] if resume.contact.github_urls else ""
    flagged_entries: list[MissingMetricEntry] = []
    entry_counter = 1

    for sec_key, label in target_sections:
        lines = resume.sections.get(sec_key, [])
        if not lines:
            continue

        # Check whether this section has explicit header/title lines separating entries.
        has_headers = any(_is_entry_header_line(ln) for ln in lines)

        groups: list[tuple[str, list[str], str]] = []
        current_title = ""
        current_bullets: list[str] = []
        current_github = ""

        def _flush_group() -> None:
            nonlocal current_title, current_bullets, current_github
            if current_bullets or current_title:
                groups.append((current_title, list(current_bullets), current_github))
            current_title = ""
            current_bullets = []
            current_github = ""

        for raw_line in lines:
            stripped = raw_line.strip()
            if not stripped:
                continue
            repo_urls = extract_github_repo_urls(stripped)
            line_github = repo_urls[0] if repo_urls else ""

            if has_headers and _is_entry_header_line(stripped):
                if current_bullets or current_title:
                    _flush_group()
                current_title = strip_bullet_prefix(stripped)
                current_github = line_github
                continue

            cleaned_bullet = strip_bullet_prefix(stripped)
            if len(cleaned_bullet.split()) < 4:
                continue

            if not has_headers and sec_key == "projects":
                # Without project headers, each bullet typically describes a distinct project.
                groups.append((cleaned_bullet[:80], [cleaned_bullet], line_github))
            else:
                if not current_github and line_github:
                    current_github = line_github
                current_bullets.append(cleaned_bullet)

        if current_bullets or current_title:
            _flush_group()

        for title, entry_bullets, entry_gh in groups:
            if not entry_bullets:
                continue
            unquantified = [b for b in entry_bullets if not has_measurable_metric(b)]
            quantified_count = len(entry_bullets) - len(unquantified)
            # Flag entry if it lacks hard numerical metrics across its bullets.
            if quantified_count == 0:
                b_ids = [
                    bullet_id_map[(sec_key, b.lower())]
                    for b in unquantified
                    if (sec_key, b.lower()) in bullet_id_map
                ]
                resolved_title = title or (
                    unquantified[0][:75] + ("..." if len(unquantified[0]) > 75 else "")
                )
                flagged_entries.append(
                    MissingMetricEntry(
                        entry_id=f"{sec_key}_{entry_counter}",
                        section=label,
                        entry_title=resolved_title,
                        bullets=list(entry_bullets),
                        unquantified_bullets=list(unquantified),
                        bullet_ids=b_ids,
                        github_url=entry_gh or _lookup_link_map_url(resume.link_map, resolved_title) or default_github,
                    )
                )
                entry_counter += 1

    return flagged_entries


_PROBLEM_PURPOSE_RE = re.compile(
    r"\b(?:to\s+(?:identify|uncover|detect|predict|recommend|improve|reduce|track|monitor|automate|streamline|prevent|evaluate|optimize|model|solve|increase|boost|deliver)"
    r"|in\s+order\s+to|for\s+(?:better\s+decision|decision[- ]making|revenue|profit|retention|fraud|churn|forecasting|segmentation|insight|insights)"
    r"|solving|addressed|business\s+problem|profit\s+leak|pain\s+point|bottleneck)\b",
    re.I,
)


def bullet_has_clear_problem(bullets: list[str] | str) -> bool:
    """Return True when resume bullets clearly explain a business or user problem/goal solved."""
    text = " ".join(bullets) if isinstance(bullets, list) else str(bullets or "")
    return bool(_PROBLEM_PURPOSE_RE.search(text))


def _lookup_link_map_url(link_map: dict[str, str], title: str) -> str:
    """Return any embedded PDF/DOCX hyperlink URL matching a project title."""
    if not link_map or not title:
        return ""
    low_t = title.strip().lower()
    for anchor, target in link_map.items():
        norm = ensure_https_url(target)
        if not norm or norm.startswith("mailto:") or "linkedin.com" in norm.lower():
            continue
        if anchor.lower() == low_t or (len(anchor) >= 4 and (anchor.lower() in low_t or low_t in anchor.lower())):
            return norm
    return ""


def auto_discover_and_enrich_projects(
    resume: ParsedResume,
    missing_entries: list[MissingMetricEntry] | None = None,
    confirmations: UserConfirmations | None = None,
    fetch_metrics: bool = True,
    session=None,
) -> list[dict]:
    """Auto-discover GitHub repos from the main profile and extract verified repo_metrics per project."""
    target_sections = (
        ("experience", "Experience"),
        ("internships", "Internships"),
        ("projects", "Projects"),
    )

    bullet_id_map: dict[str, str] = {}
    seen_b: set[str] = set()
    idx = 1
    for sec_key, _ in target_sections:
        for line in resume.sections.get(sec_key, []):
            cleaned = strip_bullet_prefix(line)
            if len(cleaned.split()) < 5 or _is_entry_header_line(line):
                continue
            low = cleaned.lower()
            if low in seen_b:
                continue
            seen_b.add(low)
            if sec_key == "projects" and idx <= 12:
                bullet_id_map[low] = f"b{idx}"
            idx += 1

    projects_lines = resume.sections.get("projects", [])
    has_headers = any(_is_entry_header_line(ln) for ln in projects_lines)
    raw_projects: list[dict] = []
    cur_title = ""
    cur_url = ""
    cur_bullets: list[str] = []

    def _flush_proj() -> None:
        nonlocal cur_title, cur_url, cur_bullets
        if cur_title or cur_bullets:
            clean_t = re.sub(
                r"\s*\|\s*(?:link|github|repo|demo)\s*$",
                "",
                cur_title or (cur_bullets[0][:75] if cur_bullets else ""),
                flags=re.I,
            ).strip(" -–—|:")
            b_ids = [bullet_id_map[b.lower()] for b in cur_bullets if b.lower() in bullet_id_map]
            resolved_url = cur_url or _lookup_link_map_url(resume.link_map, cur_title or clean_t)
            raw_projects.append(
                {
                    "title": clean_t,
                    "url": resolved_url,
                    "bullet_ids": b_ids,
                    "repo_metrics": [],
                    "purpose": "",
                    "readme_purpose": "",
                    "has_problem_in_bullets": bullet_has_clear_problem(cur_bullets),
                    "source": "direct" if resolved_url else "",
                }
            )
        cur_title = ""
        cur_url = ""
        cur_bullets = []

    for raw_ln in projects_lines:
        ln = raw_ln.strip()
        if not ln:
            continue
        repo_urls = extract_github_repo_urls(ln)
        if has_headers and _is_entry_header_line(ln):
            stripped_check = re.sub(
                r"\b(?:link|github|repo|demo)\b",
                "",
                re.sub(r"https?://\S+|github\.com/\S+", "", ln, flags=re.I),
                flags=re.I,
            ).strip(" -–—|:")
            if not stripped_check and repo_urls and (cur_title or cur_bullets):
                if not cur_url:
                    cur_url = repo_urls[0]
                continue
            if cur_title or cur_bullets:
                _flush_proj()
            cur_title = strip_bullet_prefix(ln)
            cur_url = repo_urls[0] if repo_urls else ""
            continue
        cleaned_b = strip_bullet_prefix(ln)
        if len(cleaned_b.split()) < 4:
            continue
        if not has_headers:
            resolved_u = repo_urls[0] if repo_urls else _lookup_link_map_url(resume.link_map, cleaned_b)
            raw_projects.append(
                {
                    "title": cleaned_b[:75],
                    "url": resolved_u,
                    "bullet_ids": [bullet_id_map[cleaned_b.lower()]] if cleaned_b.lower() in bullet_id_map else [],
                    "repo_metrics": [],
                    "purpose": "",
                    "readme_purpose": "",
                    "has_problem_in_bullets": bullet_has_clear_problem(cleaned_b),
                    "source": "direct" if resolved_u else "",
                }
            )
        else:
            if not cur_url and repo_urls:
                cur_url = repo_urls[0]
            cur_bullets.append(cleaned_b)

    if cur_title or cur_bullets:
        _flush_proj()

    user_proj_links = dict(getattr(confirmations, "project_link_inputs", {}) or {}) if confirmations else {}
    for proj in raw_projects:
        for u_title, u_url in user_proj_links.items():
            if u_url and (u_title.lower() in proj["title"].lower() or proj["title"].lower() in u_title.lower()):
                proj["url"] = ensure_https_url(u_url)
                proj["source"] = "user"
                break

    username = extract_github_username_from_urls(
        list(resume.contact.github_urls)
        + ([confirmations.profile_github_url] if confirmations and confirmations.profile_github_url else [])
        + list(resume.link_map.values())
    )
    user_repos: list[dict[str, str]] | None = None

    for proj in raw_projects:
        if not proj["url"] and username:
            if user_repos is None:
                user_repos = discover_github_repos_for_user(username, session=session)
            matched = fuzzy_match_project_to_repo(proj["title"], user_repos)
            if matched:
                proj["url"] = matched["url"]
                proj["source"] = "auto_discovered"

        if fetch_metrics and proj["url"] and parse_github_repo_url(proj["url"]):
            existing_payload = None
            if confirmations and confirmations.github_extracted_facts:
                for p_val in confirmations.github_extracted_facts.values():
                    if isinstance(p_val, dict) and p_val.get("repo_url") == proj["url"] and not p_val.get("error"):
                        existing_payload = p_val
                        break
            if existing_payload is None:
                metrics_obj = fetch_github_repo_metrics(proj["url"], session=session)
                if metrics_obj.error and username:
                    if user_repos is None:
                        user_repos = discover_github_repos_for_user(username, session=session)
                    matched = fuzzy_match_project_to_repo(proj["title"], user_repos)
                    if matched and matched["url"] != proj["url"]:
                        proj["url"] = matched["url"]
                        proj["source"] = "auto_discovered"
                        metrics_obj = fetch_github_repo_metrics(proj["url"], session=session)
                payload = metrics_obj.to_dict()
            else:
                payload = dict(existing_payload)

            proj["repo_metrics"] = list(payload.get("repo_metrics") or payload.get("verified_facts") or [])
            readme_purpose = str(payload.get("purpose") or "").strip()
            if readme_purpose:
                proj["readme_purpose"] = readme_purpose
                if not proj["purpose"]:
                    proj["purpose"] = readme_purpose
            if confirmations is not None and proj["url"]:
                b_ids = list(proj["bullet_ids"])
                key = f"sq_metric_{b_ids[0]}" if b_ids else f"proj_{proj['title'][:30]}"
                if not payload.get("error") and (proj["repo_metrics"] or payload.get("verified_facts") or readme_purpose):
                    payload["bullet_ids"] = b_ids
                    payload["entry_title"] = proj["title"]
                    extracted = dict(confirmations.github_extracted_facts or {})
                    extracted[key] = payload
                    confirmations.github_extracted_facts = extracted
                # Always persist discovered project URL so Project Title | Link renders even when repo has no CSV/SQL metrics
                proj_links_map = dict(confirmations.project_link_inputs or {})
                proj_links_map.setdefault(proj["title"], proj["url"])
                confirmations.project_link_inputs = proj_links_map
                if b_ids:
                    repo_urls_map = dict(confirmations.github_repo_urls or {})
                    repo_urls_map.setdefault(key, proj["url"])
                    confirmations.github_repo_urls = repo_urls_map

    # Merge any user-entered project purposes from Step 6
    user_purposes = dict(getattr(confirmations, "project_purposes", {}) or {}) if confirmations else {}
    for proj in raw_projects:
        for p_title, p_text in user_purposes.items():
            cleaned_p = str(p_text or "").strip()
            if cleaned_p and (p_title.lower() in proj["title"].lower() or proj["title"].lower() in p_title.lower()):
                proj["purpose"] = cleaned_p
                break

    if missing_entries:
        for entry in missing_entries:
            if entry.section != "Projects":
                continue
            low_e = entry.entry_title.lower()
            for proj in raw_projects:
                if proj["url"] and (proj["title"].lower() in low_e or low_e in proj["title"].lower()):
                    entry.github_url = proj["url"]
                    break

    return raw_projects


def evaluate_ats(
    resume: ParsedResume,
    target_role: str = "",
    jd: ParsedJobDescription | None = None,
) -> ATSAudit:
    """Audit a parsed resume across 7 transparent ATS criteria totaling 100 points."""
    criteria: list[ATSCriterionScore] = []
    weaknesses: list[str] = []
    recommendations: list[str] = []
    resume_lower = resume.cleaned_text.lower()

    # 1. Contact & Completeness (10 pts)
    contact = resume.contact
    contact_score = 0.0
    missing_contact: list[str] = []
    if contact.emails:
        contact_score += 3.0
    else:
        missing_contact.append("email address")
    if contact.phones:
        contact_score += 2.5
    else:
        missing_contact.append("phone number")
    if contact.linkedin_urls or contact.github_urls or contact.portfolio_urls:
        contact_score += 2.5
    else:
        missing_contact.append("LinkedIn/GitHub link")
    if contact.name:
        contact_score += 2.0
    else:
        missing_contact.append("clear name header")

    contact_recs: list[str] = []
    if missing_contact:
        contact_recs.append(
            f"Add missing contact field(s) in the main body: {', '.join(missing_contact)}."
        )
        weaknesses.append(f"Incomplete contact section ({', '.join(missing_contact)} missing).")

    criteria.append(
        ATSCriterionScore(
            name="Contact & Completeness",
            score=round(contact_score, 1),
            max_score=10.0,
            status=_status_label(contact_score, 10.0),
            details=(
                f"Detected email={len(contact.emails)}, phone={len(contact.phones)}, "
                f"links={len(contact.linkedin_urls) + len(contact.github_urls) + len(contact.portfolio_urls)}."
            ),
            recommendations=contact_recs,
        )
    )

    # 2. Structure & Standard Headings (15 pts)
    headings_set = set(resume.detected_headings)
    found_headings: list[str] = []
    missing_headings: list[str] = []
    for heading in STANDARD_ATS_HEADINGS:
        if heading in headings_set:
            found_headings.append(heading)
        elif heading == "experience" and "internships" in headings_set:
            found_headings.append("internships (counts toward experience)")
        else:
            missing_headings.append(heading)

    heading_score = round(15.0 * (len(found_headings) / len(STANDARD_ATS_HEADINGS)), 1)
    heading_recs: list[str] = []
    if missing_headings:
        heading_recs.append(
            "Use standard ATS headings for missing section(s): "
            + ", ".join(h.title() for h in missing_headings)
            + "."
        )
        weaknesses.append(
            "Missing standard ATS section heading(s): "
            + ", ".join(h.title() for h in missing_headings)
            + "."
        )

    criteria.append(
        ATSCriterionScore(
            name="Structure & Standard Headings",
            score=heading_score,
            max_score=15.0,
            status=_status_label(heading_score, 15.0),
            details=f"Found {len(found_headings)}/{len(STANDARD_ATS_HEADINGS)} standard ATS sections.",
            recommendations=heading_recs,
        )
    )

    # 3. ATS Parsing & Formatting Safety (20 pts)
    layout = resume.layout
    format_score = 20.0
    formatting_risks: list[str] = []
    format_recs: list[str] = []

    if layout.table_count > 0:
        format_score -= 5.0
        formatting_risks.append(f"Contains {layout.table_count} Word table(s), which many ATS parsers split or skip.")
        format_recs.append("Replace layout tables with simple single-column paragraphs and bullet points.")
    if layout.multi_column_suspected and layout.table_count == 0:
        format_score -= 5.0
        formatting_risks.append("Multi-column layout detected; text reading order may scramble in older ATS.")
        format_recs.append("Use a clean single-column layout from top to bottom.")
    if layout.image_count > 0:
        format_score -= 4.0
        formatting_risks.append(f"Contains {layout.image_count} embedded image(s) or icon(s).")
        format_recs.append("Remove photos, skill bars, icons, and graphics—ATS cannot read text inside images.")
    if layout.has_headers_or_footers:
        format_score -= 3.0
        formatting_risks.append("Text detected in document headers/footers.")
        format_recs.append("Move contact details out of headers/footers into the main body.")
    if layout.page_count > 2:
        format_score -= 3.0
        formatting_risks.append(f"Resume spans {layout.page_count} pages (ideal is 1–2 pages).")
        format_recs.append("Trim older or low-impact details so the resume fits cleanly within 1–2 pages.")
    elif layout.word_count < 140:
        format_score -= 3.0
        formatting_risks.append(f"Very low word count ({layout.word_count} words); resume may look sparse.")
        format_recs.append("Expand project, internship, or experience details with concrete responsibilities and tools.")

    format_score = max(0.0, round(format_score, 1))
    weaknesses.extend(formatting_risks)
    criteria.append(
        ATSCriterionScore(
            name="ATS Parsing & Formatting Safety",
            score=format_score,
            max_score=20.0,
            status=_status_label(format_score, 20.0),
            details=(
                f"Pages={layout.page_count}, Words={layout.word_count}, "
                f"Tables={layout.table_count}, Images={layout.image_count}, "
                f"MultiColumn={layout.multi_column_suspected}."
            ),
            recommendations=format_recs,
        )
    )

    # 4. Bullet Quality & Action Verbs (20 pts)
    bullets = resume.bullets
    bullet_count = len(bullets)
    if bullet_count >= 6:
        count_pts = 6.0
    elif bullet_count >= 3:
        count_pts = 4.0
    elif bullet_count >= 1:
        count_pts = 2.0
    else:
        count_pts = 0.0

    if bullet_count > 0:
        strong_ratio = sum(1 for b in bullets if starts_with_strong_verb(b)) / bullet_count
        concise_ratio = sum(1 for b in bullets if 5 <= len(b.split()) <= 28) / bullet_count
    else:
        strong_ratio = 0.0
        concise_ratio = 0.0

    bullet_score = round(count_pts + (strong_ratio * 9.0) + (concise_ratio * 5.0), 1)
    bullet_recs: list[str] = []
    weak_bullets: list[str] = []
    passive_re = re.compile(
        r"^(?:was\s+)?(?:responsible for|worked on|helped (?:with|in|to)|assisted (?:with|in)|duties included|tasked with)\b",
        re.I,
    )
    for b in bullets:
        reasons: list[str] = []
        if passive_re.match(b):
            reasons.append("passive opener")
        elif not starts_with_strong_verb(b):
            reasons.append("weak/non-action start")
        if not has_measurable_metric(b):
            reasons.append("no measurable metric")
        wc = len(b.split())
        if wc > 28:
            reasons.append("too long (>28 words)")
        elif wc < 5:
            reasons.append("too brief (<5 words)")
        if reasons:
            weak_bullets.append(f"{b} ({', '.join(reasons)})")

    if bullet_count < 5:
        bullet_recs.append("Use concise bullet points (aim for 3–5 bullets per role or project).")
        weaknesses.append("Too few bullet points detected; long paragraphs reduce ATS and recruiter readability.")
    if bullet_count > 0 and strong_ratio < 0.7:
        bullet_recs.append("Start bullet points with strong action verbs (e.g., Built, Automated, Analyzed, Optimized).")
        weaknesses.append(f"Only {int(strong_ratio * 100)}% of bullets start with strong action verbs.")
    if bullet_count > 0 and concise_ratio < 0.7:
        bullet_recs.append("Keep bullets focused (ideally 12–25 words following Action Verb + Task + Tools + Impact).")

    criteria.append(
        ATSCriterionScore(
            name="Bullet Quality & Action Verbs",
            score=bullet_score,
            max_score=20.0,
            status=_status_label(bullet_score, 20.0),
            details=(
                f"{bullet_count} bullets detected; "
                f"{int(strong_ratio * 100)}% start with strong action verbs; "
                f"{int(concise_ratio * 100)}% are concise."
            ),
            recommendations=bullet_recs,
        )
    )

    # 5. Measurable Achievements & Impact (10 pts)
    metric_bullets = sum(1 for b in bullets if has_measurable_metric(b))
    metric_ratio = (metric_bullets / bullet_count) if bullet_count > 0 else 0.0
    if metric_ratio >= 0.40:
        metric_score = 10.0
    elif metric_ratio >= 0.25:
        metric_score = 7.5
    elif metric_ratio >= 0.10:
        metric_score = 5.0
    elif metric_bullets >= 1 or has_measurable_metric(resume.cleaned_text):
        metric_score = 3.0
    else:
        metric_score = 0.0

    metric_recs: list[str] = []
    if metric_score < 7.5:
        metric_recs.append(
            "Where truthful, quantify impact with real numbers (e.g., dataset size, time saved, accuracy, users served)."
        )
        weaknesses.append(f"Limited measurable impact ({metric_bullets}/{bullet_count or 1} bullets contain metrics).")

    criteria.append(
        ATSCriterionScore(
            name="Measurable Achievements & Impact",
            score=metric_score,
            max_score=10.0,
            status=_status_label(metric_score, 10.0),
            details=f"{metric_bullets} of {bullet_count} bullets include measurable numbers or scale.",
            recommendations=metric_recs,
        )
    )

    # 6. Grammar, Spelling & Content Hygiene (10 pts)
    unnecessary_content: list[str] = []
    hygiene_recs: list[str] = []
    hygiene_score = 10.0

    for label, pattern, rec in UNNECESSARY_PATTERNS:
        if pattern.search(resume.cleaned_text):
            unnecessary_content.append(label)
            hygiene_recs.append(rec)
            hygiene_score -= 2.0

    first_person_bullets = sum(1 for b in bullets if re.search(r"\b(?:i|my|me)\b", b, re.I))
    if first_person_bullets > 0:
        unnecessary_content.append(f"First-person pronouns ('I'/'my') in {first_person_bullets} bullet(s)")
        hygiene_recs.append("Remove first-person pronouns ('I', 'my', 'me') from resume bullets.")
        hygiene_score -= 1.5

    spelling_hits = [w for w in SPELLING_CHECK_TERMS if re.search(rf"\b{re.escape(w)}\b", resume_lower)]
    if spelling_hits:
        unnecessary_content.append(f"Spelling issue(s): {', '.join(spelling_hits[:3])}")
        hygiene_recs.append("Fix spelling typos detected in resume text.")
        hygiene_score -= min(3.0, 1.5 * len(spelling_hits))

    repeated_hits = re.findall(r"\b([A-Za-z]+)\s+\1\b", resume.cleaned_text, re.I)
    if repeated_hits:
        unnecessary_content.append(f"Repeated consecutive word(s): {', '.join(set(repeated_hits))}")
        hygiene_recs.append("Remove accidental duplicate words (e.g., 'the the').")
        hygiene_score -= 1.5

    passive_count = sum(1 for b in bullets if passive_re.match(b))
    if passive_count > 0:
        unnecessary_content.append(f"Passive opener phrase in {passive_count} bullet(s)")
        hygiene_recs.append("Replace passive phrases like 'Worked on' / 'Responsible for' with action verbs.")
        hygiene_score -= min(3.0, 1.0 * passive_count)

    hygiene_score = max(0.0, round(hygiene_score, 1))
    weaknesses.extend(unnecessary_content)
    criteria.append(
        ATSCriterionScore(
            name="Grammar, Spelling & Content Hygiene",
            score=hygiene_score,
            max_score=10.0,
            status=_status_label(hygiene_score, 10.0),
            details=(
                "Clean professional language with no spelling or passive-opener issues."
                if not unnecessary_content
                else f"Detected {len(unnecessary_content)} language/hygiene issue(s)."
            ),
            recommendations=hygiene_recs,
        )
    )

    # 7. Role & Keyword Relevance (15 pts)
    role_recs: list[str] = []
    resolved_role = (target_role or (jd.job_title if jd else "")).strip()
    summary_text = " ".join(resume.sections.get("summary", [])).strip()
    has_summary = len(summary_text.split()) >= 10
    summary_pts = 3.0 if has_summary else 0.0
    if not has_summary:
        role_recs.append("Include a concise 2–3 sentence Professional Summary tailored to your target role.")
        weaknesses.append("Missing or overly brief Professional Summary section.")

    if jd is not None and (jd.keywords or jd.required_skills):
        analysis_mode = "Targeted Job Description Mode"
        target_kws = list(dict.fromkeys(jd.required_skills + jd.keywords))
        hits = sum(1 for kw in target_kws if skill_in_text(kw, resume_lower)[0])
        kw_ratio = hits / len(target_kws) if target_kws else 0.0
        kw_pts = round(10.0 * kw_ratio, 1)
        role_title_pts = 2.0 if (resolved_role and resolved_role.lower() in resume_lower) else (
            1.0 if any(tok in resume_lower for tok in resolved_role.lower().split() if len(tok) > 2) else 0.0
        )
        role_score = round(min(15.0, kw_pts + summary_pts + role_title_pts), 1)
        role_details = (
            f"Matched {hits}/{len(target_kws)} target JD skills/keywords; "
            f"summary={'present' if has_summary else 'missing'}."
        )
        if kw_ratio < 0.7:
            role_recs.append(
                "Incorporate verified job-relevant keywords and prioritize matching skills/projects."
            )
    elif resolved_role:
        analysis_mode = "Default Role Mode"
        profile = get_role_profile(resolved_role)
        hits = sum(1 for sk in profile.core_skills if skill_in_text(sk, resume_lower)[0])
        kw_ratio = hits / len(profile.core_skills) if profile.core_skills else 0.0
        kw_pts = round(10.0 * kw_ratio, 1)
        role_title_pts = 2.0 if resolved_role.lower() in resume_lower else 0.0
        role_score = round(min(15.0, kw_pts + summary_pts + role_title_pts), 1)
        role_details = (
            f"Default Role ({profile.role_name}): {hits}/{len(profile.core_skills)} core role skills present; "
            f"summary={'present' if has_summary else 'missing'}."
        )
        if kw_ratio < 0.7:
            role_recs.append(
                f"Highlight verified {profile.role_name} competencies and align your summary to the role."
            )
    else:
        analysis_mode = "Standard ATS Audit"
        has_skills = len(resume.sections.get("skills", [])) > 0
        has_projects_or_exp = bool(
            resume.sections.get("experience")
            or resume.sections.get("internships")
            or resume.sections.get("projects")
        )
        role_score = round(
            summary_pts + (6.0 if has_skills else 0.0) + (6.0 if has_projects_or_exp else 0.0),
            1,
        )
        role_details = "General ATS completeness check (select a Target Job Role for role-specific relevance)."

    criteria.append(
        ATSCriterionScore(
            name="Role & Keyword Relevance",
            score=role_score,
            max_score=15.0,
            status=_status_label(role_score, 15.0),
            details=role_details,
            recommendations=role_recs,
        )
    )

    for criterion in criteria:
        recommendations.extend(criterion.recommendations)

    missing_metric_entries = scan_missing_metrics(resume)
    total_score = round(sum(c.score for c in criteria), 1)
    return ATSAudit(
        total_score=min(100.0, total_score),
        max_score=100.0,
        criteria=criteria,
        standard_headings_found=found_headings,
        missing_standard_headings=missing_headings,
        formatting_risks=formatting_risks,
        unnecessary_content=unnecessary_content,
        weak_bullets=weak_bullets,
        weaknesses=weaknesses,
        recommendations=recommendations,
        missing_metric_entries=missing_metric_entries,
        analysis_mode=analysis_mode,
    )


def _instant_status(score: float) -> tuple[str, str]:
    """Return (status_label, status_tone) for a 0-100 ATS score."""
    if score >= 90.0:
        return "90+ ATS Ready", "ready"
    if score >= 70.0:
        return "Good", "good"
    if score >= 50.0:
        return "Needs Work", "fair"
    return "Needs Work", "needs_work"


def build_instant_ats_summary(
    ats: ATSAudit,
    job_match: JobMatchResult | None = None,
) -> InstantATSSummary:
    """Build a compact instant ATS summary with 4 breakdown bars and top 3 quick fixes."""
    overall = round(max(0.0, min(100.0, float(ats.total_score))), 1)
    status_label, status_tone = _instant_status(overall)

    c_map = {c.name: c for c in ats.criteria}
    format_c = c_map.get("ATS Parsing & Formatting Safety")
    rel_c = c_map.get("Role & Keyword Relevance")
    metric_c = c_map.get("Measurable Achievements & Impact")
    contact_c = c_map.get("Contact & Completeness")
    struct_c = c_map.get("Structure & Standard Headings")

    if job_match is not None and job_match.keyword_max > 0:
        kw_score, kw_max = job_match.keyword_score, job_match.keyword_max
    else:
        kw_score = rel_c.score if rel_c else 0.0
        kw_max = rel_c.max_score if rel_c else 15.0

    sec_score = round((contact_c.score if contact_c else 0.0) + (struct_c.score if struct_c else 0.0), 1)
    sec_max = round((contact_c.max_score if contact_c else 10.0) + (struct_c.max_score if struct_c else 15.0), 1)

    breakdown = [
        ("Formatting & Parsing", format_c.score if format_c else 0.0, format_c.max_score if format_c else 20.0),
        ("Keyword Match", kw_score, kw_max),
        ("Quantification & Impact", metric_c.score if metric_c else 0.0, metric_c.max_score if metric_c else 10.0),
        ("Section Completeness", sec_score, sec_max),
    ]

    # Prioritize fixes from criteria with the largest point deficit.
    quick_fixes: list[str] = []
    seen_fixes: set[str] = set()
    ordered_criteria = sorted(
        ats.criteria,
        key=lambda c: max(0.0, c.max_score - c.score),
        reverse=True,
    )
    for criterion in ordered_criteria:
        if criterion.max_score - criterion.score <= 0:
            continue
        for rec in criterion.recommendations:
            cleaned = rec.strip()
            if cleaned and cleaned.lower() not in seen_fixes:
                seen_fixes.add(cleaned.lower())
                quick_fixes.append(cleaned)
                if len(quick_fixes) == 3:
                    break
        if len(quick_fixes) == 3:
            break

    if len(quick_fixes) < 3:
        for fallback in list(ats.recommendations) + list(ats.weaknesses):
            cleaned = fallback.strip()
            if cleaned and cleaned.lower() not in seen_fixes:
                seen_fixes.add(cleaned.lower())
                quick_fixes.append(cleaned)
                if len(quick_fixes) == 3:
                    break

    if len(quick_fixes) < 3 and job_match is not None and job_match.missing_skills:
        top_missing = ", ".join(item.skill for item in job_match.missing_skills[:3])
        skill_fix = (
            f"Highlight genuine experience with missing role skill(s): {top_missing} (only if possessed)."
        )
        if skill_fix.lower() not in seen_fixes:
            quick_fixes.append(skill_fix)

    return InstantATSSummary(
        overall_score=overall,
        status_label=status_label,
        status_tone=status_tone,
        analysis_mode=ats.analysis_mode,
        breakdown=breakdown,
        quick_fixes=quick_fixes[:3],
    )
