"""Deterministic text-cleaning, skill normalization, and fact-guard helpers."""

from __future__ import annotations

import re
from typing import Iterable

from src.models import ContactInfo

BULLET_PREFIX_RE = re.compile(
    r"^\s*(?:(?:[•●▪▫◦‣⁃❖➢➤➔►▶]\s*)|(?:[\-–—*✓✔›»·]\s+)|(?:\d+[.)]\s+))"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}|\d{5}[\s.-]?\d{5})(?!\w)"
)
LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_-]+/?", re.I)
GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?/?", re.I)
GITHUB_REPO_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", re.I)
URL_RE = re.compile(
    r"(?:https?://[^\s<>()]+|www\.[^\s<>()]+|"
    r"[A-Za-z0-9_.-]+\.(?:streamlit\.app|streamlitapp\.com|github\.io|vercel\.app|netlify\.app|onrender\.com|herokuapp\.com|hf\.space)(?:/[^\s<>()]*)?)",
    re.I,
)

# Standard ATS section headings mapped to canonical keys.
SECTION_HEADING_MAP: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary",
        "professional summary",
        "career summary",
        "profile",
        "professional profile",
        "objective",
        "career objective",
        "about me",
    ),
    "skills": (
        "skills",
        "technical skills",
        "core skills",
        "key skills",
        "competencies",
        "core competencies",
        "tools & technologies",
        "technologies",
        "tech stack",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment history",
        "career history",
        "relevant experience",
    ),
    "internships": (
        "internships",
        "internship",
        "internship experience",
        "industrial training",
    ),
    "projects": (
        "projects",
        "personal projects",
        "academic projects",
        "key projects",
        "selected projects",
    ),
    "education": (
        "education",
        "academic background",
        "academic qualifications",
        "qualifications",
    ),
    "certifications": (
        "certifications",
        "certificates",
        "licenses & certifications",
        "courses & certifications",
        "achievements & certifications",
    ),
    "achievements": (
        "achievements",
        "awards",
        "honors & awards",
        "accomplishments",
    ),
}

# Canonical skill mapping for consistent matching across variations.
SKILL_ALIASES: dict[str, set[str]] = {
    "python": {"python", "python3", "python 3", "py"},
    "sql": {"sql", "structured query language", "tsql", "t-sql", "pl/sql"},
    "postgresql": {"postgresql", "postgres", "psql"},
    "mysql": {"mysql"},
    "mongodb": {"mongodb", "mongo"},
    "pandas": {"pandas"},
    "numpy": {"numpy"},
    "scikit-learn": {"scikit-learn", "scikit learn", "sklearn"},
    "tensorflow": {"tensorflow", "tf"},
    "pytorch": {"pytorch", "torch"},
    "machine learning": {"machine learning", "ml"},
    "deep learning": {"deep learning", "dl"},
    "natural language processing": {"natural language processing", "nlp"},
    "large language models": {"large language models", "llm", "llms"},
    "power bi": {"power bi", "powerbi"},
    "tableau": {"tableau"},
    "excel": {"excel", "ms excel", "microsoft excel"},
    "git": {"git"},
    "github": {"github"},
    "docker": {"docker"},
    "kubernetes": {"kubernetes", "k8s"},
    "aws": {"aws", "amazon web services"},
    "azure": {"azure", "microsoft azure"},
    "gcp": {"gcp", "google cloud", "google cloud platform"},
    "javascript": {"javascript", "js", "ecmascript"},
    "typescript": {"typescript", "ts"},
    "react": {"react", "reactjs", "react.js"},
    "node.js": {"node.js", "nodejs", "node"},
    "fastapi": {"fastapi"},
    "flask": {"flask"},
    "django": {"django"},
    "streamlit": {"streamlit"},
    "rest api": {"rest api", "restful api", "rest apis", "restful apis", "rest"},
    "html": {"html", "html5"},
    "css": {"css", "css3"},
    "data visualization": {"data visualization", "data viz", "matplotlib", "seaborn", "plotly"},
    "data cleaning": {"data cleaning", "data wrangling", "data preprocessing", "data cleansing"},
    "data analysis": {"data analysis", "exploratory data analysis", "eda", "data analytics"},
    "dashboard development": {"dashboard development", "dashboards", "dashboarding", "interactive dashboards"},
    "business insights": {"business insights", "actionable insights", "stakeholder insights"},
    "reporting": {"reporting", "automated reporting", "kpi reporting", "weekly reporting"},
    "statistics": {"statistics", "statistical analysis", "probability"},
    "etl": {"etl", "data pipeline", "data pipelines"},
    "spark": {"spark", "apache spark", "pyspark"},
    "c++": {"c++", "cpp"},
    "java": {"java"},
    "spring boot": {"spring boot", "springboot", "spring"},
    "hibernate": {"hibernate", "jpa"},
    "maven": {"maven"},
    "junit": {"junit"},
    "requirements gathering": {"requirements gathering", "requirement gathering", "brd", "frd"},
    "user stories": {"user stories", "user story"},
    "stakeholder management": {"stakeholder management", "stakeholders"},
}

ALIAS_TO_CANONICAL: dict[str, str] = {
    alias: canonical
    for canonical, aliases in SKILL_ALIASES.items()
    for alias in aliases
}

STRONG_ACTION_VERBS: set[str] = {
    "accelerated", "achieved", "analyzed", "architected", "automated", "built",
    "collaborated", "consolidated", "constructed", "coordinated", "created",
    "decreased", "delivered", "deployed", "designed", "developed", "devised",
    "diagnosed", "documented", "drove", "eliminated", "engineered", "enhanced",
    "established", "evaluated", "executed", "expanded", "extracted", "forecasted",
    "formulated", "generated", "identified", "implemented", "improved",
    "increased", "initiated", "integrated", "launched", "led", "managed",
    "migrated", "modeled", "modernized", "monitored", "optimized", "orchestrated",
    "organized", "performed", "pioneered", "planned", "prepared", "presented",
    "processed", "programmed", "published", "reduced", "refactored", "refined",
    "researched", "resolved", "restructured", "revamped", "scaled", "secured",
    "simplified", "solved", "standardized", "streamlined", "structured",
    "supervised", "tested", "trained", "transformed", "troubleshot", "upgraded",
    "validated", "visualized",
}

METRIC_NUMBER_RE = re.compile(
    r"(?<![A-Za-z])(?:\$|€|£|₹)?\d+(?:[.,]\d+)*(?:\s*(?:k|m|b|x|ms|s|sec|mins|hours|hrs|days|weeks|months|years|users|customers|clients|records|rows|files|queries|requests|models|dashboards|reports|pipelines|apis|endpoints|kpis|tables|measures)\b|%|\+)?",
    re.I,
)
YEAR_ONLY_RE = re.compile(r"^(?:19|20)\d{2}$")
NON_METRIC_TECH_RE = re.compile(
    r"\b(?:python|sqlite|http|web|gpt|bert|llama|phase|step|tier|level|version|v)\s*[-]?\s*\d+(?:\.\d+)?\b",
    re.I,
)


_WRAPPED_URL_PREFIX_RE = re.compile(
    r"(?:https?://|www\.|(?:[A-Za-z0-9_.-]+\.)?(?:github\.com|linkedin\.com)/|"
    r"[A-Za-z0-9_.-]+\.(?:streamlit\.app|github\.io|vercel\.app|netlify\.app)/)[^\s]*[-/]$",
    re.I,
)
_URL_CONT_SLUG_RE = re.compile(r"^([A-Za-z0-9._-]+)(.*)$")


def rejoin_wrapped_urls(text: str) -> str:
    """Rejoin URLs broken across PDF line wraps ending in '-' or '/' and strip stray slug lines."""
    if not text:
        return ""
    raw_lines = text.splitlines()
    merged: list[str] = []
    i = 0
    while i < len(raw_lines):
        curr = raw_lines[i]
        while i + 1 < len(raw_lines) and _WRAPPED_URL_PREFIX_RE.search(curr.strip()):
            next_idx = i + 1
            if not raw_lines[next_idx].strip() and next_idx + 1 < len(raw_lines):
                next_idx += 1
            nxt = raw_lines[next_idx].strip()
            if not nxt:
                break
            m = _URL_CONT_SLUG_RE.match(nxt)
            if not m:
                break
            slug, rest = m.group(1), m.group(2).strip()
            if nxt.startswith(("•", "-", "*")) and len(nxt.split()) >= 4:
                break
            curr = f"{curr.rstrip()}{slug}"
            if rest and not rest.startswith("|"):
                raw_lines[next_idx] = rest
                i = next_idx - 1
                break
            if rest.startswith("|"):
                curr = f"{curr} {rest}".strip()
            i = next_idx
        merged.append(curr)
        i += 1
    return "\n".join(merged)


def clean_text(text: str) -> str:
    """Normalize line endings, rejoin wrapped URLs, and clean excessive spacing."""
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\u00a0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.split("\n")]
    # Collapse 3+ consecutive blank lines down to 2 for clean section separation.
    normalized_lines: list[str] = []
    blank_streak = 0
    for line in lines:
        if not line:
            blank_streak += 1
            if blank_streak <= 1:
                normalized_lines.append("")
        else:
            blank_streak = 0
            normalized_lines.append(line)
    return rejoin_wrapped_urls("\n".join(normalized_lines).strip())


def extract_lines(text: str) -> list[str]:
    """Return non-empty cleaned lines from text."""
    return [line.strip() for line in clean_text(text).split("\n") if line.strip()]


def is_bullet_line(line: str) -> bool:
    """Return True when a line starts with a standard bullet marker or numbered item."""
    return bool(BULLET_PREFIX_RE.match(line or ""))


def strip_bullet_prefix(line: str) -> str:
    """Remove leading bullet symbol or list numbering from a line."""
    return BULLET_PREFIX_RE.sub("", (line or "").strip()).strip()


def detect_section_heading(line: str) -> str | None:
    """Map a short heading line to its canonical ATS section key, or None."""
    candidate = re.sub(r"[:|\-–—_]+$", "", (line or "").strip()).strip().lower()
    if not candidate or len(candidate) > 45 or len(candidate.split()) > 5:
        return None
    for canonical, aliases in SECTION_HEADING_MAP.items():
        if candidate in aliases:
            return canonical
    return None


_PROJECT_DEPLOY_HOST_SUFFIXES = (
    ".streamlit.app",
    ".streamlitapp.com",
    ".vercel.app",
    ".netlify.app",
    ".onrender.com",
    ".herokuapp.com",
    ".hf.space",
)


def ensure_https_url(url: str) -> str:
    """Normalize any web/repo/profile URL to start with https:// (preserving mailto: or http(s)://)."""
    cleaned = (url or "").strip().rstrip(".,;:) ")
    if not cleaned:
        return ""
    low = cleaned.lower()
    if low.startswith(("https://", "http://", "mailto:")):
        return cleaned
    if EMAIL_RE.fullmatch(cleaned):
        return f"mailto:{cleaned}"
    return f"https://{cleaned.lstrip('/')}"


def is_github_profile_url(url: str) -> bool:
    """Return True only for personal GitHub profile URLs (github.com/<username>), not repo URLs."""
    norm = ensure_https_url(url)
    if not norm or "github.com/" not in norm.lower():
        return False
    path_part = norm.split("github.com/", 1)[1].split("?", 1)[0].split("#", 1)[0].strip("/")
    segments = [seg for seg in path_part.split("/") if seg]
    return len(segments) == 1


def is_project_deployment_url(url: str) -> bool:
    """Return True for hosted project/app URLs (Streamlit, Vercel, Netlify, Render, Heroku, HF)."""
    norm = ensure_https_url(url).lower()
    if not norm:
        return False
    host = norm.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    if any(host.endswith(sfx) for sfx in _PROJECT_DEPLOY_HOST_SUFFIXES):
        return True
    if "huggingface.co/spaces/" in norm:
        return True
    return False


def extract_contact_info(text: str) -> ContactInfo:
    """Extract name, emails, phone numbers, LinkedIn, GitHub profile, and personal portfolio URLs."""
    # Only scan header lines (before the first section heading) for personal contact URLs.
    header_lines: list[str] = []
    for ln in extract_lines(text):
        if detect_section_heading(ln) is not None and header_lines:
            break
        header_lines.append(ln)
    header_text = "\n".join(header_lines) if header_lines else text

    emails = sorted(set(EMAIL_RE.findall(text)))
    phones = []
    for match in PHONE_RE.findall(text):
        digits = re.sub(r"\D", "", match)
        if 10 <= len(digits) <= 13:
            cleaned_phone = match.strip()
            if cleaned_phone not in phones:
                phones.append(cleaned_phone)

    linkedin_urls = deduplicate_preserve_order(ensure_https_url(u) for u in LINKEDIN_RE.findall(text))
    # Never treat project repo URLs (github.com/user/repo) as the header GitHub profile URL.
    raw_header_githubs = [ensure_https_url(u) for u in GITHUB_RE.findall(header_text)]
    github_urls = deduplicate_preserve_order(u for u in raw_header_githubs if is_github_profile_url(u))
    if not github_urls:
        all_githubs = [ensure_https_url(u) for u in GITHUB_RE.findall(text)]
        github_urls = deduplicate_preserve_order(u for u in all_githubs if is_github_profile_url(u))

    header_urls = [ensure_https_url(u) for u in URL_RE.findall(header_text)]
    portfolio_urls = deduplicate_preserve_order(
        url for url in header_urls
        if url
        and "linkedin.com" not in url.lower()
        and "github.com" not in url.lower()
        and not is_project_deployment_url(url)
    )

    # Guess candidate name from the first short non-contact, non-heading line.
    name = ""
    for line in extract_lines(text)[:6]:
        lowered = line.lower()
        if (
            EMAIL_RE.search(line)
            or PHONE_RE.search(line)
            or "linkedin.com" in lowered
            or "github.com" in lowered
            or detect_section_heading(line) is not None
        ):
            continue
        words = line.split()
        if 1 <= len(words) <= 5 and all(re.match(r"^[A-Za-z.\-']+$", w) for w in words):
            name = line
            break

    return ContactInfo(
        name=name,
        emails=emails,
        phones=phones,
        linkedin_urls=linkedin_urls,
        github_urls=github_urls,
        portfolio_urls=portfolio_urls[:3],
    )


def normalize_skill(skill: str) -> str:
    """Normalize a skill string to a lowercase canonical representation."""
    cleaned = re.sub(r"\s+", " ", (skill or "").strip().lower())
    cleaned = cleaned.strip(".,;:()[]{}")
    return ALIAS_TO_CANONICAL.get(cleaned, cleaned)


def get_skill_variants(skill: str) -> set[str]:
    """Return canonical form and known aliases for a skill."""
    canonical = normalize_skill(skill)
    variants = {canonical, (skill or "").strip().lower()}
    if canonical in SKILL_ALIASES:
        variants.update(SKILL_ALIASES[canonical])
    return {v for v in variants if v}


def skill_in_text(skill: str, text_lower: str) -> tuple[bool, str]:
    """Check if a skill (or alias) appears in text with word-boundary safety.

    Returns (found, matched_variant).
    """
    for variant in sorted(get_skill_variants(skill), key=len, reverse=True):
        # Use custom boundary so tokens like C++ or Node.js match accurately.
        pattern = r"(?<![A-Za-z0-9])" + re.escape(variant) + r"(?![A-Za-z0-9])"
        if re.search(pattern, text_lower):
            return True, variant
    return False, ""


def extract_github_repo_urls(text: str) -> list[str]:
    """Return deduplicated https://github.com/owner/repo URLs found in text."""
    if not text:
        return []
    cleaned_urls = [ensure_https_url(u) for u in GITHUB_REPO_RE.findall(text)]
    return deduplicate_preserve_order(u for u in cleaned_urls if u)


def extract_hard_metrics(text: str) -> list[str]:
    """Extract hard numerical metrics from text while ignoring bare years and tech version numbers."""
    if not text:
        return []
    scrubbed = NON_METRIC_TECH_RE.sub(" ", text)
    matches: list[str] = []
    for match in METRIC_NUMBER_RE.finditer(scrubbed):
        token = match.group(0).strip()
        if not token or YEAR_ONLY_RE.match(token):
            continue
        matches.append(token)
    return matches


def has_measurable_metric(text: str) -> bool:
    """Return True when text includes a measurable quantity rather than only a year."""
    return bool(extract_hard_metrics(text))


_NUMBER_WORD_UNITS: dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_NUMBER_WORD_METRIC_RE = re.compile(
    r"\b("
    r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[-\s]+(?:one|two|three|four|five|six|seven|eight|nine)"
    r"|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    r")\b(?=\s+(?:[a-z]+\s+){0,2}(?:rows?|records?|entries|samples?|columns?|cols?|features?|fields?|tables?|views?|quer(?:y|ies)|measures?|kpis?|endpoints?|dashboards?|charts?|visuals?|reports?|orders?|customers?|users?|transactions?|%|percent))",
    re.I,
)


def _number_word_to_digits(phrase: str) -> str:
    parts = [p for p in re.split(r"[-\s]+", (phrase or "").strip().lower()) if p]
    if len(parts) == 2 and parts[0] in _NUMBER_WORD_UNITS and parts[1] in _NUMBER_WORD_UNITS:
        return str(_NUMBER_WORD_UNITS[parts[0]] + _NUMBER_WORD_UNITS[parts[1]])
    if len(parts) == 1 and parts[0] in _NUMBER_WORD_UNITS:
        return str(_NUMBER_WORD_UNITS[parts[0]])
    return phrase


def normalize_metric_number_words(text: str) -> str:
    """Replace number words preceding metric units (e.g., 'eleven analytical SQL queries' -> '11 analytical SQL queries')."""
    if not text:
        return ""
    return _NUMBER_WORD_METRIC_RE.sub(lambda m: _number_word_to_digits(m.group(1)), text)


def extract_numbers_and_metrics(text: str) -> set[str]:
    """Extract numeric tokens (excluding bare years) for fact-preservation checks."""
    found: set[str] = set()
    for match in re.findall(r"(?:\$|€|£|₹)?\d+(?:[.,]\d+)?%?", text or ""):
        if not YEAR_ONLY_RE.match(match):
            found.add(match)
    return found


def extract_metric_number_tokens(text: str) -> set[str]:
    """Extract comma-normalized digits and unit-bound number words for duplicate/presence checks."""
    normalized = normalize_metric_number_words(text or "")
    tokens: set[str] = set()
    for tok in extract_numbers_and_metrics(normalized):
        tokens.add(tok.replace(",", "").lower())
    return tokens


def contains_unverified_numbers(original: str, rewritten: str) -> list[str]:
    """Detect numeric claims introduced in rewritten text that were absent in original."""
    orig_nums = extract_numbers_and_metrics(original)
    new_nums = extract_numbers_and_metrics(rewritten)
    return sorted(new_nums - orig_nums)


def starts_with_strong_verb(text: str) -> bool:
    """Check whether a bullet point begins with a strong action verb."""
    cleaned = strip_bullet_prefix(text)
    if not cleaned:
        return False
    first_word = re.sub(r"[^a-zA-Z]", "", cleaned.split()[0]).lower()
    return first_word in STRONG_ACTION_VERBS


def is_role_or_project_header(line: str) -> bool:
    """Return True when a non-bullet line is a job title, company, date range, or project header."""
    cleaned = strip_bullet_prefix(line)
    if not cleaned:
        return False
    if is_bullet_line(line):
        return False
    if cleaned.lower().startswith("tools used:"):
        return False
    # Date ranges or month-year stamps (e.g., "Jan 2024 - Present", "2023 – 2024", "05/2023 - 08/2024")
    date_range_re = re.compile(
        r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?:19|20)\d{2}"
        r"|(?:19|20)\d{2}\s*[-–—to]+\s*(?:(?:19|20)\d{2}|present|current|now|ongoing)"
        r"|\b\d{1,2}/(?:19|20)\d{2}\b"
        r"|^(?:19|20)\d{2}\b)",
        re.I,
    )
    if date_range_re.search(cleaned):
        return True
    if "github.com" in cleaned.lower() or URL_RE.search(cleaned):
        return True
    if "|" in cleaned and not cleaned.endswith("."):
        return True
    if any(sep in cleaned for sep in (" — ", " – ")) and len(cleaned.split()) <= 14 and not cleaned.endswith("."):
        return True
    if len(cleaned.split()) <= 8 and not cleaned.endswith((".", "!", "?")):
        return True
    return False


def split_skills_outside_parens(text: str) -> list[str]:
    """Split a skill line on delimiters outside parentheses/brackets so grouped skills stay intact."""
    if not text:
        return []
    tokens: list[str] = []
    current: list[str] = []
    depth = 0
    for ch in text:
        if ch in "([":
            depth += 1
            current.append(ch)
        elif ch in ")]":
            depth = max(0, depth - 1)
            current.append(ch)
        elif depth == 0 and ch in ",|;/•":
            tok = "".join(current).strip()
            if tok:
                tokens.append(tok)
            current = []
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        tokens.append(tail)
    return tokens


def deduplicate_preserve_order(items: Iterable[str]) -> list[str]:
    """Remove case-insensitive duplicates while preserving original order."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = item.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


_DATE_RANGE_HYPHEN_RE = re.compile(
    r"((?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d{2}|\b\d{1,2}/(?:19|20)\d{2})"
    r"\s*[-–—]{1,2}\s*"
    r"((?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d{2}|\b\d{1,2}/(?:19|20)\d{2}|present|current|now|ongoing)\b",
    re.I,
)


def normalize_date_ranges_en_dash(text: str) -> str:
    """Normalize date range hyphens into clean ' – ' (en-dash), e.g. 'Jun 2026 – Sep 2026'."""
    if not text:
        return ""
    return _DATE_RANGE_HYPHEN_RE.sub(lambda m: f"{m.group(1)} \u2013 {m.group(2)}", text)


_ACRONYM_EXPANSIONS: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        "eda",
        re.compile(r"\bEDA\b"),
        "exploratory data analysis",
        "Exploratory Data Analysis (EDA)",
    ),
    (
        "kpi",
        re.compile(r"\bKPIs?\b", re.I),
        "key performance indicator",
        "__KPI_MATCH__",
    ),
    (
        "cte",
        re.compile(r"\bCTEs?\b", re.I),
        "common table expression",
        "__CTE_MATCH__",
    ),
)


def expand_ats_acronyms_first_mention(text: str, seen: set[str] | None = None) -> str:
    """Expand EDA, KPI/KPIs, and CTE/CTEs on their first occurrence across resume prose."""
    if not text:
        return ""
    tracker = seen if seen is not None else set()
    updated = text

    for key, pat, full_low, template in _ACRONYM_EXPANSIONS:
        if key in tracker:
            continue
        if full_low in updated.lower():
            tracker.add(key)
            continue
        match = pat.search(updated)
        if not match:
            continue
        tok = match.group(0)
        # Skip parenthesized already-expanded tokens like "(EDA)" or "(KPIs)"
        before = updated[: match.start()]
        after = updated[match.end() :]
        if before.endswith("(") and after.startswith(")"):
            tracker.add(key)
            continue
        if template == "__KPI_MATCH__":
            expanded = "Key Performance Indicators (KPIs)" if tok.lower().endswith("s") else "Key Performance Indicator (KPI)"
        elif template == "__CTE_MATCH__":
            expanded = "Common Table Expressions (CTEs)" if tok.lower().endswith("s") else "Common Table Expression (CTE)"
        else:
            expanded = template
        updated = f"{before}{expanded}{after}"
        tracker.add(key)

    return updated
