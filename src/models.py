"""Shared data models for the AI Resume Analyzer & Job Optimizer."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ResumeLayoutStats:
    """Layout and formatting diagnostics extracted from a resume file."""

    page_count: int = 1
    word_count: int = 0
    line_count: int = 0
    bullet_count: int = 0
    table_count: int = 0
    image_count: int = 0
    has_headers_or_footers: bool = False
    multi_column_suspected: bool = False
    non_empty_chars: int = 0


@dataclass
class ContactInfo:
    """Contact fields detected from the resume text."""

    name: str = ""
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    linkedin_urls: list[str] = field(default_factory=list)
    github_urls: list[str] = field(default_factory=list)
    portfolio_urls: list[str] = field(default_factory=list)


@dataclass
class ParsedResume:
    """Normalized representation of an uploaded PDF or DOCX resume."""

    filename: str
    file_type: str
    raw_text: str
    cleaned_text: str
    lines: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    sections: dict[str, list[str]] = field(default_factory=dict)
    detected_headings: list[str] = field(default_factory=list)
    contact: ContactInfo = field(default_factory=ContactInfo)
    layout: ResumeLayoutStats = field(default_factory=ResumeLayoutStats)
    warnings: list[str] = field(default_factory=list)
    link_map: dict[str, str] = field(default_factory=dict)


@dataclass
class ParsedJobDescription:
    """Structured components extracted from a pasted job description."""

    raw_text: str
    job_title: str = ""
    required_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    responsibilities: list[str] = field(default_factory=list)
    qualifications: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    extraction_method: str = "heuristic"
    warnings: list[str] = field(default_factory=list)


@dataclass
class ATSCriterionScore:
    """Single scoring criterion in the ATS compatibility breakdown."""

    name: str
    score: float
    max_score: float
    status: str
    details: str
    recommendations: list[str] = field(default_factory=list)


@dataclass
class MissingMetricEntry:
    """Experience, internship, or project entry flagged for lacking hard numerical metrics."""

    entry_id: str
    section: str  # "Experience", "Internships", or "Projects"
    entry_title: str
    bullets: list[str] = field(default_factory=list)
    unquantified_bullets: list[str] = field(default_factory=list)
    bullet_ids: list[str] = field(default_factory=list)
    github_url: str = ""


@dataclass
class ATSAudit:
    """Complete ATS compatibility analysis and score breakdown."""

    total_score: float
    max_score: float = 100.0
    criteria: list[ATSCriterionScore] = field(default_factory=list)
    standard_headings_found: list[str] = field(default_factory=list)
    missing_standard_headings: list[str] = field(default_factory=list)
    formatting_risks: list[str] = field(default_factory=list)
    unnecessary_content: list[str] = field(default_factory=list)
    weak_bullets: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    missing_metric_entries: list[MissingMetricEntry] = field(default_factory=list)
    analysis_mode: str = "Standard ATS Audit"
    ats_disclaimer: str = (
        "ATS scores are transparent estimates based on documented criteria because employer ATS "
        "systems use different screening rules."
    )


@dataclass
class SkillMatchItem:
    """Match status for an individual skill from the job description."""

    skill: str
    category: str  # "required" or "preferred"
    status: str  # "matched", "partial", or "missing"
    evidence: str = ""


@dataclass
class JobMatchResult:
    """Transparent comparison between a resume and a job description."""

    total_score: float
    max_score: float = 100.0
    required_score: float = 0.0
    required_max: float = 45.0
    preferred_score: float = 0.0
    preferred_max: float = 15.0
    keyword_score: float = 0.0
    keyword_max: float = 20.0
    responsibility_score: float = 0.0
    responsibility_max: float = 20.0
    matched_skills: list[SkillMatchItem] = field(default_factory=list)
    partial_skills: list[SkillMatchItem] = field(default_factory=list)
    missing_skills: list[SkillMatchItem] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
    missing_keywords: list[str] = field(default_factory=list)
    matched_qualifications: list[str] = field(default_factory=list)
    qualification_gaps: list[str] = field(default_factory=list)
    score_explanation: list[str] = field(default_factory=list)


@dataclass
class GrammarIssue:
    """Grammar, spelling, or phrasing issue detected in the resume."""

    original_text: str
    issue_type: str
    explanation: str
    suggested_fix: str
    source: str = "rule"
    accepted: bool = False


@dataclass
class KeywordPlacementSuggestion:
    """Honest suggestion showing where a genuine missing keyword could fit naturally."""

    keyword: str
    category: str
    suggested_section: str
    reason: str
    target_snippet: str = ""


@dataclass
class SmartQuestion:
    """Targeted question to collect genuine missing details from the user."""

    id: str
    question: str
    category: str  # "contact", "metric", "skill", "qualification"
    hint: str = ""
    target_id: str = ""
    related_skill: str = ""
    entry_id: str = ""
    section: str = ""
    entry_title: str = ""
    bullet_ids: list[str] = field(default_factory=list)
    allow_github: bool = False
    default_github_url: str = ""


@dataclass
class BulletRewrite:
    """Proposed improvement for a resume bullet or description."""

    id: str
    section: str
    original: str
    improved: str
    rationale: str
    needs_metric_confirmation: bool = False
    metric_prompt: str = ""
    user_metric_value: str = ""
    github_metric_source: str = ""
    accepted: bool = False
    fact_warning: str = ""


@dataclass
class UserConfirmations:
    """Tracks explicit user approvals to uphold honesty and fact protection."""

    confirmed_skills: list[str] = field(default_factory=list)
    custom_summary: str = ""
    accepted_summary: bool = True
    accepted_bullet_ids: list[str] = field(default_factory=list)
    accepted_grammar_originals: list[str] = field(default_factory=list)
    metric_inputs: dict[str, str] = field(default_factory=dict)
    smart_question_answers: dict[str, str] = field(default_factory=dict)
    github_repo_urls: dict[str, str] = field(default_factory=dict)
    github_extracted_facts: dict[str, dict] = field(default_factory=dict)
    profile_linkedin_url: str = ""
    profile_github_url: str = ""
    project_link_inputs: dict[str, str] = field(default_factory=dict)
    project_purposes: dict[str, str] = field(default_factory=dict)
    confirmed_honesty_declaration: bool = False


@dataclass
class OptimizedResumeContent:
    """Final user-reviewed content used to generate an ATS-friendly DOCX resume."""

    header_name: str
    contact_line: str
    summary: str = ""
    skills: list[str] = field(default_factory=list)
    categorized_skills: list[str] = field(default_factory=list)
    unshown_skills: list[str] = field(default_factory=list)
    experience_bullets: list[str] = field(default_factory=list)
    project_bullets: list[str] = field(default_factory=list)
    internship_bullets: list[str] = field(default_factory=list)
    education_lines: list[str] = field(default_factory=list)
    certifications_lines: list[str] = field(default_factory=list)
    additional_sections: dict[str, list[str]] = field(default_factory=dict)
    project_links: dict[str, str] = field(default_factory=dict)
    contact_links: dict[str, str] = field(default_factory=dict)


@dataclass
class OptimizationComparison:
    """Transparent before-and-after evaluation comparing original vs. optimized DOCX."""

    original_ats: ATSAudit
    optimized_ats: ATSAudit
    original_match: JobMatchResult | None
    optimized_match: JobMatchResult | None
    original_resume: ParsedResume
    optimized_resume: ParsedResume
    ats_delta: float = 0.0
    match_delta: float = 0.0
    newly_matched_keywords: list[str] = field(default_factory=list)
    still_missing_keywords: list[str] = field(default_factory=list)
    newly_matched_skills: list[str] = field(default_factory=list)
    still_missing_skills: list[str] = field(default_factory=list)
    improvement_drivers: list[str] = field(default_factory=list)
    still_needs_improvement: list[str] = field(default_factory=list)
    formatting_changes: list[str] = field(default_factory=list)
    analysis_mode: str = "Default Role Mode"


@dataclass
class OptimizationReport:
    """Full downloadable report summarizing scores, gaps, and improvements."""

    generated_at: str
    job_title: str
    resume_filename: str
    match_score: float
    ats_score: float
    ats_audit: ATSAudit
    job_match: JobMatchResult
    grammar_issues: list[GrammarIssue] = field(default_factory=list)
    bullet_rewrites: list[BulletRewrite] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    confirmed_skills_added: list[str] = field(default_factory=list)
    optimization_notes: list[str] = field(default_factory=list)
    comparison: OptimizationComparison | None = None


@dataclass
class InstantATSSummary:
    """Compact instant ATS score summary rendered immediately after resume upload."""

    overall_score: float
    status_label: str
    status_tone: str  # "ready", "good", "fair", or "needs_work"
    analysis_mode: str
    breakdown: list[tuple[str, float, float]] = field(default_factory=list)
    quick_fixes: list[str] = field(default_factory=list)
