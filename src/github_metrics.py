"""Public GitHub REST API extractor for strictly verified, recruiter-ready project facts."""

from __future__ import annotations

import base64
import csv
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import requests

GITHUB_API_BASE = "https://api.github.com"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com"
DEFAULT_TIMEOUT_SECONDS = 10
MAX_CSV_FILES = 5
MAX_OTHER_FILES = 8
MAX_RAW_BYTES = 2_000_000  # 2 MB cap per raw file

_SKIP_DIR_PARTS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "build",
}

_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "ResumeForge-AI-Metrics-Extractor",
}

_RAW_FILENAME_PAREN_RE = re.compile(r"\s*\([^)]*\.(?:csv|sql|py|ipynb)\)", re.I)
_RAW_FILENAME_RE = re.compile(r"\b[\w./-]+\.(?:csv|sql|py|ipynb)\b", re.I)


@dataclass
class GitHubRepoMetrics:
    """Strictly verified metrics and technical facts extracted from a public GitHub repository."""

    repo_url: str
    owner: str = ""
    repo: str = ""
    description: str = ""
    language: str = ""
    stars: int = 0
    forks: int = 0
    row_counts: list[str] = field(default_factory=list)
    sql_counts: list[str] = field(default_factory=list)
    dax_counts: list[str] = field(default_factory=list)
    kpi_counts: list[str] = field(default_factory=list)
    ml_scores: list[str] = field(default_factory=list)
    scale_metrics: list[str] = field(default_factory=list)
    tools_detected: list[str] = field(default_factory=list)
    verified_facts: list[str] = field(default_factory=list)
    summary_metric: str = ""
    files_scanned: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize extracted facts for safe storage in session_state / UserConfirmations."""
        return {
            "repo_url": self.repo_url,
            "owner": self.owner,
            "repo": self.repo,
            "description": self.description,
            "language": self.language,
            "stars": self.stars,
            "forks": self.forks,
            "row_counts": list(self.row_counts),
            "sql_counts": list(self.sql_counts),
            "dax_counts": list(self.dax_counts),
            "kpi_counts": list(self.kpi_counts),
            "ml_scores": list(self.ml_scores),
            "scale_metrics": list(self.scale_metrics),
            "tools_detected": list(self.tools_detected),
            "verified_facts": list(self.verified_facts),
            "summary_metric": self.summary_metric,
            "files_scanned": list(self.files_scanned),
            "error": self.error,
        }


def strip_raw_filenames(text: str) -> str:
    """Remove raw .csv/.sql/.py/.ipynb filenames from human-readable metric phrases."""
    cleaned = _RAW_FILENAME_PAREN_RE.sub("", text or "")
    cleaned = _RAW_FILENAME_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;-")
    return cleaned


def parse_github_repo_url(url: str) -> tuple[str, str] | None:
    """Extract (owner, repo) from a GitHub repository URL, or return None if invalid/profile-only."""
    raw = (url or "").strip().rstrip("/")
    if not raw:
        return None
    if not raw.lower().startswith(("http://", "https://")):
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host not in {"github.com", "www.github.com"}:
        return None

    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    owner = parts[0].strip()
    repo = parts[1].strip()
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo or owner.lower() in {"orgs", "topics", "search", "explore", "settings"}:
        return None
    return owner, repo


def normalize_github_repo_url(url: str) -> str:
    """Return canonical https://github.com/owner/repo URL if valid, else cleaned input."""
    parsed = parse_github_repo_url(url)
    if not parsed:
        return (url or "").strip()
    return f"https://github.com/{parsed[0]}/{parsed[1]}"


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = re.sub(r"\s+", " ", strip_raw_filenames(item)).strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if low not in seen:
            seen.add(low)
            out.append(cleaned)
    return out


# Strictly anchored metric patterns — never fabricate or match arbitrary version numbers.
_README_SCALE_RE = re.compile(
    r"\b(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?\s*[KkMmBb]|\d+(?:\.\d+)?\+?)\s+"
    r"(rows|records|entries|samples|transactions|customers|users|orders|items|products|documents|files)\b",
    re.I,
)
_README_COL_RE = re.compile(
    r"\b(\d+(?:\.\d+)?\+?)\s+(columns|cols|features|attributes|fields|variables)\b",
    re.I,
)
_README_SQL_RE = re.compile(
    r"\b(\d+\+?)\s+(?:relational\s+|analytical\s+)?(?:sql\s+)?(tables|views|queries|stored procedures|ctes|schemas)\b",
    re.I,
)
_README_DAX_KPI_RE = re.compile(
    r"\b(\d+\+?)\s+(dax\s+measures?|measures?|kpis?|dashboards?|charts?|visuals?|visualizations?|reports?)\b",
    re.I,
)
_ML_METRIC_AFTER_RE = re.compile(
    r"\b(accuracy|f1[- ]?score|f1|r2|r\^2|r²|roc[- ]?auc|auc|precision|recall|rmse|mae|mape)\s*(?:[:=-]+|\bof\b|\bis\b)\s*(\d+(?:\.\d+)?\s*%?)\b",
    re.I,
)
_ML_METRIC_BEFORE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?\s*%)\s+(accuracy|f1[- ]?score|precision|recall|auc|roc[- ]?auc)\b",
    re.I,
)
_SHAPE_RE = re.compile(r"\((\d{2,7})\s*,\s*(\d{1,4})\)")


def _parse_numeric_magnitude(text: str) -> float:
    """Return numeric magnitude from strings like '51,290', '27K', or '1.5M' for ranking."""
    m = re.search(r"(\d+(?:[.,]\d+)*)\s*([kmb])?", text or "", re.I)
    if not m:
        return 0.0
    num = float(m.group(1).replace(",", ""))
    suffix = (m.group(2) or "").lower()
    if suffix == "k":
        num *= 1_000
    elif suffix == "m":
        num *= 1_000_000
    elif suffix == "b":
        num *= 1_000_000_000
    return num


def _extract_metrics_from_text(text: str, metrics: GitHubRepoMetrics) -> None:
    """Extract strictly explicit metrics from README, markdown, or notebook text."""
    if not text:
        return

    for num, unit in _README_SCALE_RE.findall(text):
        metrics.row_counts.append(f"{num.strip()} {unit.lower()}")

    for num, unit in _README_COL_RE.findall(text):
        metrics.scale_metrics.append(f"{num.strip()} {unit.lower()}")

    for num, unit in _README_SQL_RE.findall(text):
        unit_low = unit.lower()
        label = unit_low if "sql" in unit_low else f"SQL {unit_low}"
        metrics.sql_counts.append(f"{num.strip()} {label}")

    for num, unit in _README_DAX_KPI_RE.findall(text):
        unit_low = re.sub(r"\s+", " ", unit.lower()).strip()
        if "dax" in unit_low or unit_low.startswith("measure"):
            metrics.dax_counts.append(f"{num.strip()} {unit_low}")
        else:
            metrics.kpi_counts.append(f"{num.strip()} {unit_low}")

    for metric_name, val in _ML_METRIC_AFTER_RE.findall(text):
        norm_name = (
            metric_name.strip().upper()
            if metric_name.lower() in {"f1", "r2", "r²", "r^2", "auc", "rmse", "mae", "mape"}
            else metric_name.strip().title()
        )
        val_clean = val.strip()
        num_only = float(val_clean.rstrip("%"))
        if norm_name in {"Accuracy", "Precision", "Recall", "F1", "F1-Score", "F1 Score", "R2", "R²", "R^2", "AUC", "ROC-AUC"}:
            if "%" not in val_clean and 1.0 < num_only <= 100.0:
                val_clean = f"{val_clean}%"
            elif num_only > 100.0:
                continue
        metrics.ml_scores.append(f"{val_clean} {norm_name}")

    for val, metric_name in _ML_METRIC_BEFORE_RE.findall(text):
        metrics.ml_scores.append(f"{val.strip()} {metric_name.strip().title()}")


def _analyze_csv_content(content: str, truncated: bool) -> tuple[int, int]:
    """Return (verified_row_count_or_0_if_truncated, column_count) from CSV content."""
    if not content:
        return 0, 0
    try:
        reader = csv.reader(io.StringIO(content))
        header = next(reader, None)
        if not header:
            return 0, 0
        col_count = len(header)
        if truncated:
            return 0, col_count
        row_count = sum(1 for row in reader if any(cell.strip() for cell in row))
        return row_count, col_count
    except csv.Error:
        return 0, 0


def _analyze_sql_content(content: str) -> tuple[int, int, int]:
    """Return (table_count, view_count, query_count) from a .sql file."""
    if not content:
        return 0, 0, 0
    tables = len(re.findall(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TABLE\b", content, re.I))
    views = len(re.findall(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?VIEW\b", content, re.I))
    statements = [s.strip() for s in content.split(";") if s.strip()]
    select_queries = sum(
        1
        for stmt in statements
        if re.search(r"^(?:WITH\b|SELECT\b)", re.sub(r"^\s*--.*$", "", stmt, flags=re.M).strip(), re.I)
    )
    return tables, views, select_queries


def _analyze_ipynb_content(content: str, metrics: GitHubRepoMetrics) -> list[tuple[int, int]]:
    """Extract verified dataset shapes and ML metrics from Jupyter notebook markdown and cell outputs."""
    shapes: list[tuple[int, int]] = []
    if not content:
        return shapes
    try:
        nb = json.loads(content)
    except ValueError:
        return shapes
    cells = nb.get("cells", [])
    if not isinstance(cells, list):
        return shapes

    for cell in cells:
        if not isinstance(cell, dict):
            continue
        cell_type = cell.get("cell_type")
        source = cell.get("source", [])
        source_text = "".join(source) if isinstance(source, list) else str(source or "")

        if cell_type == "markdown":
            _extract_metrics_from_text(source_text, metrics)

        for out in cell.get("outputs", []) or []:
            if not isinstance(out, dict):
                continue
            out_parts: list[str] = []
            if "text" in out:
                t = out["text"]
                out_parts.append("".join(t) if isinstance(t, list) else str(t))
            data = out.get("data", {})
            if isinstance(data, dict) and "text/plain" in data:
                tp = data["text/plain"]
                out_parts.append("".join(tp) if isinstance(tp, list) else str(tp))
            combined_out = "\n".join(out_parts)
            if combined_out:
                _extract_metrics_from_text(combined_out, metrics)
                for rows_s, cols_s in _SHAPE_RE.findall(combined_out):
                    rows_i, cols_i = int(rows_s), int(cols_s)
                    if rows_i >= 50 and cols_i >= 2:
                        shapes.append((rows_i, cols_i))
    return shapes


def _analyze_py_content(content: str, metrics: GitHubRepoMetrics) -> tuple[int, int]:
    """Extract REST API route count, SQL table count, and explicit comment/docstring metrics."""
    if not content:
        return 0, 0
    routes = len(re.findall(r"@(?:app|router|bp)\.(?:get|post|put|delete|patch|route)\(", content, re.I))
    sql_tables = len(re.findall(r"\bCREATE\s+TABLE\b", content, re.I))
    comment_lines = [
        ln.strip()
        for ln in content.splitlines()
        if ln.strip().startswith("#") or '"""' in ln or "'''" in ln
    ]
    if comment_lines:
        _extract_metrics_from_text("\n".join(comment_lines), metrics)
    return routes, sql_tables


def _select_repo_files(tree_items: list[dict[str, Any]]) -> list[str]:
    """Select largest CSVs (for primary fact-table detection) plus top .sql, .ipynb, and .py files."""
    csv_candidates: list[tuple[int, str]] = []
    other_candidates: list[tuple[int, str]] = []
    ext_priority = {".sql": 1, ".ipynb": 2, ".py": 3}

    for item in tree_items:
        if item.get("type") != "blob":
            continue
        path = str(item.get("path", ""))
        if not path:
            continue
        parts_lower = {p.lower() for p in path.split("/")[:-1]}
        if parts_lower & _SKIP_DIR_PARTS:
            continue
        lower = path.lower()
        size = int(item.get("size") or 0)

        if lower.endswith(".csv"):
            # Negative size so largest primary fact tables sort first (e.g., orders.csv before people.csv)
            csv_candidates.append((-size, path))
            continue

        for ext, prio in ext_priority.items():
            if lower.endswith(ext):
                sub_prio = prio * 10
                if lower.endswith("__init__.py") or "/test" in lower or lower.startswith("test"):
                    sub_prio += 5
                other_candidates.append((sub_prio, path))
                break

    csv_candidates.sort(key=lambda x: (x[0], x[1]))
    other_candidates.sort(key=lambda x: (x[0], len(x[1]), x[1]))
    selected_csvs = [p for _, p in csv_candidates[:MAX_CSV_FILES]]
    selected_others = [p for _, p in other_candidates[:MAX_OTHER_FILES]]
    return selected_csvs + selected_others


def _fetch_raw_text(
    owner: str,
    repo: str,
    branch: str,
    path: str,
    session: requests.Session,
    timeout: int,
) -> tuple[str, bool]:
    """Download raw file text up to MAX_RAW_BYTES; return (text, was_truncated)."""
    url = f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{path}"
    resp = session.get(url, headers=_HEADERS, timeout=timeout, stream=True)
    if resp.status_code != 200:
        return "", False
    chunks: list[bytes] = []
    total = 0
    truncated = False
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        if total + len(chunk) > MAX_RAW_BYTES:
            remaining = MAX_RAW_BYTES - total
            if remaining > 0:
                chunks.append(chunk[:remaining])
            truncated = True
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks).decode("utf-8", errors="replace"), truncated


def _detect_tools_from_repo(readme_text: str, file_paths: list[str], primary_lang: str) -> list[str]:
    tools: list[str] = []
    if primary_lang:
        tools.append(primary_lang)
    exts = {p.rsplit(".", 1)[-1].lower() for p in file_paths if "." in p}
    if "sql" in exts:
        tools.append("SQL")
    if "ipynb" in exts:
        tools.append("Jupyter Notebook")
    if "pbix" in exts:
        tools.append("Power BI")
    if "twb" in exts or "twbx" in exts:
        tools.append("Tableau")

    low = readme_text.lower()
    for tool_name, pattern in (
        ("Python", r"\bpython\b"),
        ("SQL", r"\bsql\b"),
        ("MySQL", r"\bmysql\b"),
        ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
        ("Power BI", r"\bpower\s*bi\b"),
        ("DAX", r"\bdax\b"),
        ("Tableau", r"\btableau\b"),
        ("Pandas", r"\bpandas\b"),
        ("Scikit-learn", r"\bscikit[- ]learn\b|\bsklearn\b"),
        ("Streamlit", r"\bstreamlit\b"),
        ("Excel", r"\bexcel\b"),
        ("FastAPI", r"\bfastapi\b"),
    ):
        if re.search(pattern, low):
            tools.append(tool_name)
    return _dedupe(tools)


def _prioritize_scale_metrics(row_counts: list[str]) -> list[str]:
    """Keep largest primary dataset scale metrics and drop tiny dimension counts when large ones exist."""
    deduped = _dedupe(row_counts)
    if len(deduped) <= 1:
        return deduped
    scored = sorted(
        ((_parse_numeric_magnitude(item), item) for item in deduped),
        key=lambda x: x[0],
        reverse=True,
    )
    max_mag = scored[0][0]
    if max_mag >= 500:
        # Filter out tiny dimension-table counts (e.g., 13 rows) when a primary fact table exists
        filtered = [item for mag, item in scored if mag >= 100 or "customer" in item.lower() or "order" in item.lower()]
        return filtered or [scored[0][1]]
    return [item for _, item in scored]


def fetch_github_repo_metrics(
    repo_url: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    session: requests.Session | None = None,
) -> GitHubRepoMetrics:
    """Fetch public GitHub repository metadata, README, and code/data files to extract verified facts."""
    normalized_url = normalize_github_repo_url(repo_url)
    parsed = parse_github_repo_url(normalized_url)
    if not parsed:
        return GitHubRepoMetrics(
            repo_url=(repo_url or "").strip(),
            error="Please provide a full repository URL like https://github.com/username/repository.",
        )

    owner, repo = parsed
    metrics = GitHubRepoMetrics(repo_url=normalized_url, owner=owner, repo=repo)
    http = session or requests.Session()

    try:
        meta_resp = http.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}",
            headers=_HEADERS,
            timeout=timeout,
        )
        if meta_resp.status_code == 404:
            metrics.error = f"GitHub repository '{owner}/{repo}' was not found (or is private)."
            return metrics
        if meta_resp.status_code in {403, 429}:
            metrics.error = "GitHub public API rate limit reached. Please try again shortly or enter metrics manually."
            return metrics
        meta_resp.raise_for_status()
        meta = meta_resp.json()
    except requests.exceptions.Timeout:
        metrics.error = "Timed out connecting to GitHub API."
        return metrics
    except (requests.RequestException, ValueError) as exc:
        metrics.error = f"Could not reach GitHub API: {exc}"
        return metrics

    metrics.description = str(meta.get("description") or "").strip()
    metrics.language = str(meta.get("language") or "").strip()
    metrics.stars = int(meta.get("stargazers_count") or 0)
    metrics.forks = int(meta.get("forks_count") or 0)
    default_branch = str(meta.get("default_branch") or "main").strip()

    # 1. Fetch README.md
    readme_text = ""
    try:
        rm_resp = http.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/readme",
            headers=_HEADERS,
            timeout=timeout,
        )
        if rm_resp.status_code == 200:
            rm_data = rm_resp.json()
            encoded = rm_data.get("content", "")
            if encoded and rm_data.get("encoding") == "base64":
                readme_text = base64.b64decode(encoded).decode("utf-8", errors="replace")
            elif rm_data.get("download_url"):
                raw_rm = http.get(str(rm_data["download_url"]), headers=_HEADERS, timeout=timeout)
                if raw_rm.status_code == 200:
                    readme_text = raw_rm.text
            if readme_text:
                metrics.files_scanned.append("README.md")
                _extract_metrics_from_text(readme_text, metrics)
    except (requests.RequestException, ValueError):
        pass

    # 2. Fetch repository file tree in 1 API call and inspect largest CSVs + SQL/ipynb/py files
    all_paths: list[str] = []
    csv_results: list[tuple[int, int]] = []
    notebook_shapes: list[tuple[int, int]] = []
    total_sql_tables = 0
    total_sql_views = 0
    total_sql_queries = 0
    total_api_routes = 0

    try:
        tree_resp = http.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1",
            headers=_HEADERS,
            timeout=timeout,
        )
        if tree_resp.status_code == 200:
            tree_items = tree_resp.json().get("tree", []) or []
            all_paths = [str(i.get("path", "")) for i in tree_items if i.get("type") == "blob"]
            for path in _select_repo_files(tree_items):
                try:
                    raw_content, was_truncated = _fetch_raw_text(
                        owner, repo, default_branch, path, http, timeout
                    )
                except requests.RequestException:
                    continue
                if not raw_content:
                    continue
                metrics.files_scanned.append(path)
                lower = path.lower()
                if lower.endswith(".csv"):
                    rows_c, cols_c = _analyze_csv_content(raw_content, was_truncated)
                    if rows_c > 0:
                        csv_results.append((rows_c, cols_c))
                    elif cols_c > 0:
                        metrics.scale_metrics.append(f"{cols_c} columns")
                elif lower.endswith(".sql"):
                    t_c, v_c, q_c = _analyze_sql_content(raw_content)
                    total_sql_tables += t_c
                    total_sql_views += v_c
                    total_sql_queries += q_c
                elif lower.endswith(".ipynb"):
                    notebook_shapes.extend(_analyze_ipynb_content(raw_content, metrics))
                elif lower.endswith(".py"):
                    r_c, py_t_c = _analyze_py_content(raw_content, metrics)
                    total_api_routes += r_c
                    total_sql_tables += py_t_c
    except (requests.RequestException, ValueError):
        pass

    # Keep ONLY the largest primary fact table from CSVs (never tiny dimension tables like 13-row lookup files)
    if csv_results:
        best_rows, best_cols = max(csv_results, key=lambda x: (x[0], x[1]))
        metrics.row_counts.append(f"{best_rows:,} records across {best_cols} columns")
    elif notebook_shapes:
        best_rows, best_cols = max(notebook_shapes, key=lambda x: (x[0], x[1]))
        metrics.row_counts.append(f"{best_rows:,} records across {best_cols} columns")

    if total_sql_tables > 0:
        noun = "table" if total_sql_tables == 1 else "tables"
        metrics.sql_counts.append(f"{total_sql_tables} relational SQL {noun}")
    if total_sql_views > 0:
        noun = "view" if total_sql_views == 1 else "views"
        metrics.sql_counts.append(f"{total_sql_views} SQL {noun}")
    if total_sql_queries > 0:
        noun = "query" if total_sql_queries == 1 else "queries"
        metrics.sql_counts.append(f"{total_sql_queries} analytical SQL {noun}")
    if total_api_routes > 0:
        noun = "endpoint" if total_api_routes == 1 else "endpoints"
        metrics.scale_metrics.append(f"{total_api_routes} REST API {noun}")

    metrics.row_counts = _prioritize_scale_metrics(metrics.row_counts)
    metrics.sql_counts = _dedupe(metrics.sql_counts)
    metrics.dax_counts = _dedupe(metrics.dax_counts)
    metrics.kpi_counts = _dedupe(metrics.kpi_counts)
    metrics.ml_scores = _dedupe(metrics.ml_scores)
    metrics.scale_metrics = _dedupe(metrics.scale_metrics)
    metrics.tools_detected = _detect_tools_from_repo(readme_text, all_paths, metrics.language)

    # Assemble clean, non-redundant verified facts (no raw filenames, no nested parentheses)
    ordered_facts = _dedupe(
        metrics.row_counts[:2]
        + metrics.sql_counts[:2]
        + metrics.dax_counts[:2]
        + metrics.kpi_counts[:2]
        + metrics.ml_scores[:2]
        + metrics.scale_metrics[:2]
    )
    metrics.verified_facts = ordered_facts
    if ordered_facts:
        metrics.summary_metric = ", ".join(ordered_facts[:2])
    return metrics
