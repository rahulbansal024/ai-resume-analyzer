"""Role-specific baseline profiles, Default Role Mode JDs, and role alignment helpers."""

from __future__ import annotations

from dataclasses import dataclass

from src.models import ParsedJobDescription, ParsedResume
from src.utils.text_utils import skill_in_text


@dataclass(frozen=True)
class RoleProfile:
    """Curated core expectations and sample JD for a target job role."""

    role_name: str
    core_skills: tuple[str, ...]
    focus_areas: tuple[str, ...]
    sample_jd: str


ROLE_PROFILES: dict[str, RoleProfile] = {
    "data analyst": RoleProfile(
        role_name="Data Analyst",
        core_skills=(
            "SQL",
            "Excel",
            "Power BI",
            "Python",
            "Data Cleaning",
            "Data Visualization",
            "Data Analysis",
            "Dashboard Development",
            "Business Insights",
            "Reporting",
        ),
        focus_areas=(
            "SQL querying, data cleaning, and structured data analysis",
            "Interactive dashboard development (Power BI / Tableau / Excel)",
            "Translating raw data into clear business insights and automated reporting",
        ),
        sample_jd="""Job Title: Data Analyst

Responsibilities:
- Perform data cleaning, validation, and exploratory data analysis using Python, SQL, and Excel.
- Build interactive KPI dashboards (dashboard development) in Power BI for business insights.
- Automate recurring weekly and monthly business reporting.
- Present clear data visualization summaries to stakeholders.

Required Skills:
- SQL, Excel, Power BI, Python, Data Cleaning, Data Visualization, Data Analysis

Preferred Skills:
- Dashboard Development, Business Insights, Reporting, Pandas, Git

Qualifications:
- Bachelor's degree in Computer Science, Statistics, Economics, or related field.
- Relevant data analysis projects or internship experience.
""",
    ),
    "business analyst": RoleProfile(
        role_name="Business Analyst",
        core_skills=(
            "SQL", "Excel", "Power BI", "Tableau", "Requirements Gathering",
            "Stakeholder Management", "Data Modeling", "Communication", "JIRA", "User Stories",
        ),
        focus_areas=(
            "Translating business needs into clear user stories and requirements",
            "KPI tracking, Excel/SQL analysis, and stakeholder dashboards",
            "Cross-functional coordination and measurable process improvements",
        ),
        sample_jd="""Job Title: Business Analyst

Responsibilities:
- Gather and document business requirements and write clear user stories in JIRA.
- Analyze operational and sales datasets using SQL and Excel to identify trends.
- Build executive dashboards in Power BI or Tableau and present findings to stakeholders.
- Partner with engineering and product teams to streamline workflows.

Required Skills:
- SQL, Excel, Requirements Gathering, Stakeholder Management, Communication, User Stories

Preferred Skills:
- Power BI, Tableau, JIRA, Data Modeling, Agile

Qualifications:
- Bachelor's degree in Business, Computer Science, Engineering, or related field.
- Experience documenting requirements, workflows, or KPI reports.
""",
    ),
    "data scientist": RoleProfile(
        role_name="Data Scientist",
        core_skills=(
            "Python", "SQL", "Machine Learning", "Statistics", "Pandas",
            "NumPy", "Scikit-Learn", "Data Visualization", "Feature Engineering", "Git",
        ),
        focus_areas=(
            "Statistical analysis, feature engineering, and predictive modeling",
            "End-to-end Python ML experimentation with Scikit-Learn and Pandas",
            "Clear model evaluation metrics and business impact",
        ),
        sample_jd="""Job Title: Data Scientist

Responsibilities:
- Analyze large datasets using Python, Pandas, NumPy, and SQL.
- Build and evaluate predictive machine learning models using Scikit-Learn and statistics.
- Perform feature engineering and communicate insights through data visualization.

Required Skills:
- Python, SQL, Machine Learning, Statistics, Pandas, Scikit-Learn

Preferred Skills:
- NumPy, Data Visualization, Feature Engineering, Git, Docker

Qualifications:
- Bachelor's or Master's degree in Data Science, Computer Science, or Statistics.
- Hands-on machine learning project or internship experience.
""",
    ),
    "ai engineer": RoleProfile(
        role_name="AI Engineer",
        core_skills=(
            "Python", "Machine Learning", "Deep Learning", "Large Language Models",
            "Natural Language Processing", "PyTorch", "RAG", "REST API", "Docker", "Git",
        ),
        focus_areas=(
            "Building, evaluating, and deploying ML/LLM applications in Python",
            "Prompt engineering, RAG pipelines, and API serving (FastAPI/Streamlit)",
            "Model latency, evaluation metrics, and reproducible tooling",
        ),
        sample_jd="""Job Title: AI Engineer

Responsibilities:
- Design and build LLM-powered applications, RAG pipelines, and NLP workflows in Python.
- Develop backend inference APIs using FastAPI and interactive prototypes with Streamlit.
- Evaluate model accuracy, latency, and hallucination safeguards.
- Containerize AI services with Docker and collaborate using Git.

Required Skills:
- Python, Machine Learning, Large Language Models, Natural Language Processing, REST API, Git

Preferred Skills:
- PyTorch, RAG, Prompt Engineering, FastAPI, Streamlit, Docker, Pytest

Qualifications:
- Bachelor's or Master's degree in Computer Science, AI, or related technical field.
- Hands-on AI/ML project or internship experience.
""",
    ),
    "python developer": RoleProfile(
        role_name="Python Developer",
        core_skills=(
            "Python", "SQL", "REST API", "FastAPI", "Django",
            "PostgreSQL", "Pytest", "Git", "Docker", "OOP",
        ),
        focus_areas=(
            "Clean, modular Python backend and automation engineering",
            "REST APIs (FastAPI/Flask/Django), SQL databases, and automated testing",
            "Reliability, runtime optimization, and maintainable code",
        ),
        sample_jd="""Job Title: Python Developer

Responsibilities:
- Develop maintainable backend services and REST APIs using Python, FastAPI, or Django.
- Design relational database queries and schemas in PostgreSQL/SQL.
- Write automated unit and integration tests using Pytest.
- Containerize applications with Docker and collaborate via Git.

Required Skills:
- Python, SQL, REST API, Git, Pytest

Preferred Skills:
- FastAPI, Django, PostgreSQL, Docker, CI/CD

Qualifications:
- Bachelor's degree in Computer Science or related field.
- Strong software engineering fundamentals and project portfolio.
""",
    ),
    "software developer": RoleProfile(
        role_name="Software Developer",
        core_skills=(
            "Python", "Java", "SQL", "Git", "REST API",
            "OOP", "Unit Testing", "Docker", "CI/CD", "Problem Solving",
        ),
        focus_areas=(
            "Clean object-oriented design, data structures, and maintainable code",
            "API integration, database querying, and automated unit testing",
            "Collaborative Git workflows and measurable reliability/performance gains",
        ),
        sample_jd="""Job Title: Software Developer

Responsibilities:
- Design, build, and test modular software features and REST APIs.
- Write SQL queries and maintain clean version control workflows with Git.
- Write unit tests and optimize application performance and reliability.

Required Skills:
- Python, Java, SQL, Git, REST API, OOP

Preferred Skills:
- Unit Testing, Docker, CI/CD, Problem Solving

Qualifications:
- Bachelor's degree in Computer Science or Software Engineering.
- Internship or software engineering project experience.
""",
    ),
    "java developer": RoleProfile(
        role_name="Java Developer",
        core_skills=(
            "Java", "Spring Boot", "SQL", "REST API", "OOP",
            "JUnit", "Maven", "Git", "Microservices", "Docker",
        ),
        focus_areas=(
            "Object-oriented backend design with Java and Spring Boot",
            "RESTful APIs, relational databases (SQL/PostgreSQL/MySQL), and unit testing",
            "Clean architecture, API performance, and CI/CD readiness",
        ),
        sample_jd="""Job Title: Java Developer

Responsibilities:
- Design and develop scalable backend services and REST APIs using Java and Spring Boot.
- Write clean, object-oriented code and unit tests using JUnit.
- Optimize SQL queries and manage relational schemas in PostgreSQL or MySQL.
- Collaborate via Git, Maven, and Docker in an Agile environment.

Required Skills:
- Java, Spring Boot, SQL, REST API, OOP, Git

Preferred Skills:
- JUnit, Maven, Microservices, PostgreSQL, Docker, CI/CD

Qualifications:
- Bachelor's degree in Computer Science or Software Engineering.
- Hands-on backend development experience via internships or projects.
""",
    ),
}

POPULAR_ROLES: tuple[str, ...] = (
    "Data Analyst",
    "Business Analyst",
    "Data Scientist",
    "AI Engineer",
    "Python Developer",
    "Software Developer",
)


def get_role_profile(role_name: str) -> RoleProfile:
    """Return a curated RoleProfile or synthesize a clean generic profile for custom roles."""
    cleaned = (role_name or "").strip()
    key = cleaned.lower()
    if key in ROLE_PROFILES:
        return ROLE_PROFILES[key]

    for profile_key, profile in ROLE_PROFILES.items():
        if profile_key in key or key in profile_key:
            return profile

    display_role = cleaned or "Target Role"
    generic_jd = f"""Job Title: {display_role}

Responsibilities:
- Deliver high-impact technical and analytical work aligned with {display_role} goals.
- Collaborate with cross-functional teams using structured workflows and version control.
- Document solutions clearly and ensure quality through testing and validation.

Required Skills:
- Problem Solving, Communication, Git

Preferred Skills:
- Python, SQL, Unit Testing

Qualifications:
- Bachelor's degree or equivalent practical project/internship experience for {display_role}.
"""
    return RoleProfile(
        role_name=display_role,
        core_skills=("Problem Solving", "Communication", "Git", "Python", "SQL"),
        focus_areas=(
            f"Highlight experience and projects directly relevant to {display_role}",
            "Use concise action-oriented bullets with measurable outcomes",
            "Include core tools and domain keywords naturally where verified",
        ),
        sample_jd=generic_jd,
    )


def build_default_role_jd(role_name: str) -> ParsedJobDescription:
    """Build a transparent Default Role Mode baseline when the user skips pasting a JD."""
    profile = get_role_profile(role_name)
    required = list(profile.core_skills[:7])
    preferred = list(profile.core_skills[7:])
    return ParsedJobDescription(
        raw_text=profile.sample_jd,
        job_title=(role_name or profile.role_name).strip(),
        required_skills=required,
        preferred_skills=preferred,
        responsibilities=list(profile.focus_areas),
        qualifications=[f"Relevant projects, coursework, or internship experience for {profile.role_name}."],
        keywords=list(profile.core_skills),
        extraction_method="default_role",
    )


def evaluate_role_alignment(resume: ParsedResume, target_role: str) -> dict[str, object]:
    """Evaluate how clearly the resume aligns with the selected target job role."""
    profile = get_role_profile(target_role)
    resume_lower = resume.cleaned_text.lower()
    role_lower = (target_role or "").strip().lower()

    role_title_mentioned = bool(role_lower and role_lower in resume_lower)
    matched_core: list[str] = []
    missing_core: list[str] = []

    for skill in profile.core_skills:
        found, _ = skill_in_text(skill, resume_lower)
        if found:
            matched_core.append(skill)
        else:
            missing_core.append(skill)

    coverage_pct = (
        round(100.0 * len(matched_core) / len(profile.core_skills), 1)
        if profile.core_skills
        else 0.0
    )

    return {
        "target_role": target_role or profile.role_name,
        "role_title_mentioned": role_title_mentioned,
        "matched_core_skills": matched_core,
        "missing_core_skills": missing_core,
        "core_coverage_pct": coverage_pct,
        "focus_areas": list(profile.focus_areas),
    }
