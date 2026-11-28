"""GitHub repository auto-discovery and verified metric extraction (API + raw/HTML fallback)."""

from __future__ import annotations

import base64
import csv
import difflib
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlparse
import xml.etree.ElementTree as ET

import requests

from src.config import get_secret
from src.utils.text_utils import ensure_https_url, is_github_profile_url

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com"
GITHUB_WEB_BASE = "https://github.com"
DEFAULT_TIMEOUT_SECONDS = 10
MAX_DATA_FILES = 6
MAX_OTHER_FILES = 8
MAX_RAW_BYTES = 3_000_000  # 3 MB cap for text/code files
MAX_CSV_STREAM_BYTES = 30_000_000  # 30 MB O(1)-memory streaming cap for CSV row counting
MAX_XLSX_BYTES = 15_000_000  # 15 MB cap for XLSX workbooks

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

_RAW_FILENAME_PAREN_RE = re.compile(r"\s*\([^)]*\.(?:csv|xlsx|xls|sql|py|ipynb)\)", re.I)
_RAW_FILENAME_RE = re.compile(r"\b[\w./-]+\.(?:csv|xlsx|xls|sql|py|ipynb)\b", re.I)


def _api_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ResumeForge-AI-Metrics-Extractor",
    }
    token = get_secret("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _web_headers() -> dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (compatible; ResumeForge-AI/1.0)",
        "Accept": "text/html,application/xhtml+xml,text/plain,*/*",
    }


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
    repo_metrics: list[str] = field(default_factory=list)
    verified_facts: list[str] = field(default_factory=list)
    summary_metric: str = ""
    purpose: str = ""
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
            "repo_metrics": list(self.repo_metrics),
            "verified_facts": list(self.verified_facts),
            "summary_metric": self.summary_metric,
            "purpose": self.purpose,
            "files_scanned": list(self.files_scanned),
            "error": self.error,
        }


def strip_raw_filenames(text: str) -> str:
    """Remove raw .csv/.xlsx/.sql/.py/.ipynb filenames from human-readable metric phrases."""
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
        return ensure_https_url(url)
    return f"https://github.com/{parsed[0]}/{parsed[1]}"


def extract_github_username_from_urls(urls: list[str]) -> str:
    """Extract the main GitHub username from personal profile URLs (or fallback from any github.com URL)."""
    for url in urls:
        norm = ensure_https_url(url)
        if is_github_profile_url(norm):
            path_part = norm.split("github.com/", 1)[1].strip("/")
            return path_part.split("/", 1)[0]
    for url in urls:
        parsed = parse_github_repo_url(url)
        if parsed:
            return parsed[0]
    return ""


def discover_github_repos_for_user(
    username: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    session: requests.Session | None = None,
) -> list[dict[str, str]]:
    """Fetch all public repositories for a GitHub username via API, falling back to HTML scraping."""
    user = (username or "").strip().strip("/")
    if not user:
        return []
    http = session or requests.Session()
    repos: list[dict[str, str]] = []
    seen_names: set[str] = set()

    # 1. Primary: GitHub REST API (/users/{username}/repos?per_page=100)
    try:
        resp = http.get(
            f"{GITHUB_API_BASE}/users/{user}/repos",
            params={"per_page": 100, "sort": "updated"},
            headers=_api_headers(),
            timeout=timeout,
        )
        if resp.status_code == 200:
            payload = resp.json()
            if isinstance(payload, list):
                for item in payload:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()
                    if not name or name.lower() in seen_names:
                        continue
                    seen_names.add(name.lower())
                    repos.append(
                        {
                            "name": name,
                            "url": ensure_https_url(str(item.get("html_url") or f"https://github.com/{user}/{name}")),
                            "description": str(item.get("description") or "").strip(),
                            "default_branch": str(item.get("default_branch") or "main").strip(),
                        }
                    )
                if repos:
                    return repos
    except (requests.RequestException, ValueError):
        pass

    # 2. HTML Fallback (zero API rate-limit dependency): https://github.com/{username}?tab=repositories
    try:
        html_resp = http.get(
            f"{GITHUB_WEB_BASE}/{user}",
            params={"tab": "repositories"},
            headers=_web_headers(),
            timeout=timeout,
        )
        if html_resp.status_code == 200 and html_resp.text:
            # Match repository anchors like href="/rahulbansal024/Global-Sales-Performance-Dashboard"
            pattern = re.compile(
                rf'href="/{re.escape(user)}/([A-Za-z0-9_.-]+)"',
                re.I,
            )
            reserved = {"followers", "following", "stars", "repositories", "packages", "projects", "sponsors"}
            for match in pattern.findall(html_resp.text):
                repo_name = match.strip()
                if not repo_name or repo_name.lower() in reserved or repo_name.lower() in seen_names:
                    continue
                seen_names.add(repo_name.lower())
                repos.append(
                    {
                        "name": repo_name,
                        "url": f"https://github.com/{user}/{repo_name}",
                        "description": "",
                        "default_branch": "main",
                    }
                )
    except requests.RequestException:
        pass

    return repos


_STOP_TOKENS = {
    "a", "an", "and", "the", "for", "with", "using", "in", "on", "of", "to", "by",
    "project", "system", "analysis", "app", "application", "link", "github", "repo",
}


def _tokenize_title(text: str) -> list[str]:
    """Strip parenthetical tool stacks and return meaningful lowercase word tokens."""
    no_parens = re.sub(r"\([^)]*\)", " ", text or "")
    no_pipe_links = re.sub(r"\|\s*(?:link|github|repo|demo).*$", "", no_parens, flags=re.I)
    tokens = re.findall(r"[a-z0-9]+", no_pipe_links.lower())
    return [t for t in tokens if len(t) >= 2 and t not in _STOP_TOKENS]


def fuzzy_match_project_to_repo(
    project_title: str,
    repos: list[dict[str, str]],
) -> dict[str, str] | None:
    """Fuzzy-match a resume project title against a user's public GitHub repositories."""
    if not project_title or not repos:
        return None

    clean_title = re.sub(r"\([^)]*\)", " ", project_title)
    clean_title = re.sub(r"\|\s*(?:link|github|repo|demo).*$", "", clean_title, flags=re.I)
    clean_norm = re.sub(r"[^a-z0-9]+", " ", clean_title.lower()).strip()
    proj_tokens = set(_tokenize_title(project_title))
    if not proj_tokens:
        proj_tokens = set(re.findall(r"[a-z0-9]+", clean_norm))
    if not proj_tokens:
        return None

    best_repo: dict[str, str] | None = None
    best_score = 0.0

    for repo in repos:
        repo_name = str(repo.get("name") or "")
        repo_desc = str(repo.get("description") or "")
        repo_norm = re.sub(r"[^a-z0-9]+", " ", repo_name.lower()).strip()
        repo_tokens = set(_tokenize_title(repo_name))
        if not repo_tokens:
            repo_tokens = set(re.findall(r"[a-z0-9]+", repo_norm))
        desc_tokens = set(_tokenize_title(repo_desc))

        overlap = len(proj_tokens & repo_tokens)
        union = len(proj_tokens | repo_tokens) or 1
        jaccard = overlap / union
        containment = overlap / len(proj_tokens)
        seq_ratio = difflib.SequenceMatcher(None, clean_norm, repo_norm).ratio()
        desc_bonus = 0.12 * (len(proj_tokens & desc_tokens) / len(proj_tokens)) if desc_tokens else 0.0

        score = (0.45 * containment) + (0.30 * jaccard) + (0.25 * seq_ratio) + desc_bonus
        # Require meaningful match so unrelated repos are never attached falsely
        if overlap >= 2 or seq_ratio >= 0.62 or (overlap == 1 and containment >= 0.75 and seq_ratio >= 0.50):
            if score > best_score:
                best_score = score
                best_repo = repo

    return best_repo if best_score >= 0.45 else None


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
        col_count = len([h for h in header if h is not None])
        if truncated:
            return 0, col_count
        row_count = sum(1 for row in reader if any(cell.strip() for cell in row))
        return row_count, col_count
    except csv.Error:
        return 0, 0


def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx


def _analyze_xlsx_bytes(raw_bytes: bytes) -> tuple[int, int]:
    """Count verified data rows (excluding header) and columns in an XLSX workbook using stdlib zipfile."""
    if not raw_bytes:
        return 0, 0
    best_rows, best_cols = 0, 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            sheet_names = sorted(
                n for n in zf.namelist()
                if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
            )
            for sname in sheet_names:
                try:
                    xml_bytes = zf.read(sname)
                    root = ET.fromstring(xml_bytes)
                except (KeyError, ET.ParseError):
                    continue
                ns = ""
                if root.tag.startswith("{"):
                    ns = root.tag.split("}", 1)[0] + "}"
                rows_elems = root.findall(f".//{ns}sheetData/{ns}row")
                non_empty_rows = 0
                max_col = 0
                for r_el in rows_elems:
                    cells = r_el.findall(f"{ns}c")
                    row_has_val = False
                    for c_el in cells:
                        v_el = c_el.find(f"{ns}v")
                        is_el = c_el.find(f"{ns}is")
                        if (v_el is not None and v_el.text) or (is_el is not None):
                            row_has_val = True
                            ref = c_el.get("r", "")
                            m_col = re.match(r"([A-Za-z]+)", ref)
                            if m_col:
                                max_col = max(max_col, _col_letters_to_index(m_col.group(1)))
                            else:
                                max_col = max(max_col, len(cells))
                    if row_has_val:
                        non_empty_rows += 1
                data_rows = max(0, non_empty_rows - 1) if non_empty_rows > 1 else 0
                if data_rows > best_rows:
                    best_rows, best_cols = data_rows, max_col
    except (zipfile.BadZipFile, OSError):
        return 0, 0
    return best_rows, best_cols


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


def _data_file_priority(path: str) -> int:
    """Prefer cleaned/processed/final data files (0) over generic files (1) and raw/reference dumps (2)."""
    low = (path or "").lower()
    if any(tok in low for tok in ("cleaned", "clean", "processed", "curated", "prepared", "transformed", "final")):
        return 0
    if any(tok in low for tok in ("raw", "reference", "dump", "backup", "archive", "sample")):
        return 2
    return 1


def _select_repo_files(tree_items: list[dict[str, Any]]) -> list[str]:
    """Select cleaned/largest CSV/XLSX data files plus top .sql, .ipynb, and .py files."""
    data_candidates: list[tuple[int, int, str]] = []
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

        if lower.endswith((".csv", ".xlsx")):
            data_candidates.append((_data_file_priority(path), -size, path))
            continue

        for ext, prio in ext_priority.items():
            if lower.endswith(ext):
                sub_prio = prio * 10
                if lower.endswith("__init__.py") or "/test" in lower or lower.startswith("test"):
                    sub_prio += 5
                other_candidates.append((sub_prio, path))
                break

    data_candidates.sort(key=lambda x: (x[0], x[1], x[2]))
    other_candidates.sort(key=lambda x: (x[0], len(x[1]), x[1]))
    return [p for _, _, p in data_candidates[:MAX_DATA_FILES]] + [p for _, p in other_candidates[:MAX_OTHER_FILES]]


def _scrape_repo_tree_html(
    owner: str,
    repo: str,
    branch: str,
    http: requests.Session,
    timeout: int,
) -> list[dict[str, Any]]:
    """Fallback HTML scraper discovering .csv/.xlsx/.sql/.ipynb/.py files without hitting GitHub API limits."""
    discovered_blobs: list[str] = []
    seen_blobs: set[str] = set()
    dirs_to_visit = [""]
    visited_dirs: set[str] = set()

    blob_re = re.compile(rf'href="/{re.escape(owner)}/{re.escape(repo)}/blob/{re.escape(branch)}/([^"?#]+)"')
    tree_re = re.compile(rf'href="/{re.escape(owner)}/{re.escape(repo)}/tree/{re.escape(branch)}/([^"?#]+)"')

    while dirs_to_visit and len(visited_dirs) < 5:
        sub_dir = dirs_to_visit.pop(0)
        if sub_dir in visited_dirs:
            continue
        visited_dirs.add(sub_dir)
        url = (
            f"{GITHUB_WEB_BASE}/{owner}/{repo}/tree/{branch}/{sub_dir}"
            if sub_dir
            else f"{GITHUB_WEB_BASE}/{owner}/{repo}"
        )
        try:
            resp = http.get(url, headers=_web_headers(), timeout=timeout)
            if resp.status_code != 200:
                continue
        except requests.RequestException:
            continue

        page_html = resp.text or ""
        for raw_path in blob_re.findall(page_html):
            path = unquote(raw_path).strip("/")
            if path and path not in seen_blobs:
                seen_blobs.add(path)
                discovered_blobs.append(path)

        for raw_dir in tree_re.findall(page_html):
            d_path = unquote(raw_dir).strip("/")
            if d_path and d_path not in visited_dirs and d_path not in dirs_to_visit:
                if any(k in d_path.lower() for k in ("data", "sql", "script", "notebook", "src", "analysis")):
                    dirs_to_visit.append(d_path)

    return [{"type": "blob", "path": p, "size": 0} for p in discovered_blobs]


def _stream_csv_counts(
    owner: str,
    repo: str,
    branch: str,
    path: str,
    session: requests.Session,
    timeout: int,
) -> tuple[int, int]:
    """Stream-count exact CSV data rows and header columns in O(1) memory up to MAX_CSV_STREAM_BYTES."""
    url = f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{path}"
    resp = session.get(url, headers=_web_headers(), timeout=timeout, stream=True)
    if resp.status_code != 200:
        return 0, 0

    total = 0
    truncated = False
    first_chunk = b""
    row_lines = 0
    partial = b""

    # Stream raw chunks cleanly; also support mock responses whose iter_content yields full text once
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        if total + len(chunk) > MAX_CSV_STREAM_BYTES:
            truncated = True
            break
        total += len(chunk)
        if not first_chunk:
            first_chunk = chunk[:8192]
        buf = partial + chunk
        lines = buf.split(b"\n")
        partial = lines[-1]
        for ln in lines[:-1]:
            if ln.strip():
                row_lines += 1

    if not truncated and partial.strip():
        row_lines += 1

    col_count = 0
    if first_chunk:
        header_line = first_chunk.split(b"\n", 1)[0].decode("utf-8", errors="replace")
        try:
            header = next(csv.reader([header_line]), None)
            if header:
                col_count = len([h for h in header if h is not None])
        except csv.Error:
            col_count = 0

    if truncated:
        return 0, col_count
    data_rows = max(0, row_lines - 1) if row_lines > 1 else 0
    return data_rows, col_count


def _fetch_raw_bytes(
    owner: str,
    repo: str,
    branch: str,
    path: str,
    session: requests.Session,
    timeout: int,
    max_bytes: int = MAX_RAW_BYTES,
) -> tuple[bytes, bool]:
    """Download raw file bytes up to max_bytes via raw.githubusercontent.com (no API quota)."""
    url = f"{GITHUB_RAW_BASE}/{owner}/{repo}/{branch}/{path}"
    resp = session.get(url, headers=_web_headers(), timeout=timeout, stream=True)
    if resp.status_code != 200:
        return b"", False
    chunks: list[bytes] = []
    total = 0
    truncated = False
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        if total + len(chunk) > max_bytes:
            remaining = max_bytes - total
            if remaining > 0:
                chunks.append(chunk[:remaining])
            truncated = True
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks), truncated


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


_PURPOSE_PRIMARY_HEADINGS = (
    "problem statement",
    "business problem",
    "problem",
    "objective",
    "objectives",
    "purpose",
    "project purpose",
    "goal",
    "goals",
    "business value",
    "motivation",
)
_PURPOSE_SECONDARY_HEADINGS = (
    "overview",
    "project overview",
    "about",
    "summary",
    "introduction",
    "key insights",
    "insights",
)


def _clean_markdown_prose(raw: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", raw or "")
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[`*_>#]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_purpose_from_readme(readme_text: str, description: str = "") -> str:
    """Extract a concise 1-sentence problem/purpose statement from README sections or repo description."""
    sections: dict[str, list[str]] = {}
    current = "_intro"
    sections[current] = []

    for line in (readme_text or "").splitlines():
        stripped = line.strip()
        heading_match = re.match(r"^#{1,6}\s+(.+?)\s*#*$", stripped)
        if heading_match:
            current = re.sub(r"[^a-z0-9\s]", "", heading_match.group(1).lower()).strip()
            sections.setdefault(current, [])
            continue
        if not stripped or stripped.startswith(("![", "[![", "---", "```")):
            continue
        if stripped.startswith(("- ", "* ", "• ")):
            # Only treat bulleted insights as prose under Insights/Problem/Objective headings.
            if any(h in current for h in _PURPOSE_PRIMARY_HEADINGS + ("insight",)):
                sections.setdefault(current, []).append(stripped.lstrip("-*• "))
            continue
        sections.setdefault(current, []).append(stripped)

    def _pick_sentence(chunks: list[str]) -> str:
        joined = _clean_markdown_prose(" ".join(chunks))
        if not joined or len(joined.split()) < 5:
            return ""
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", joined) if len(s.strip().split()) >= 5]
        if not sentences:
            return ""
        best = sentences[0]
        if len(best) > 190:
            best = best[:187].rsplit(" ", 1)[0].rstrip(".,;:") + "."
        elif not best.endswith((".", "!", "?")):
            best += "."
        return best

    for heading_group in (_PURPOSE_PRIMARY_HEADINGS, _PURPOSE_SECONDARY_HEADINGS):
        for key in heading_group:
            for sec_name, lines in sections.items():
                if sec_name == key or key in sec_name:
                    candidate = _pick_sentence(lines)
                    if candidate:
                        return candidate

    intro_candidate = _pick_sentence(sections.get("_intro", []))
    if intro_candidate:
        return intro_candidate

    desc_clean = _clean_markdown_prose(description)
    if len(desc_clean.split()) >= 5:
        if not desc_clean.endswith((".", "!", "?")):
            desc_clean += "."
        return desc_clean[:190]
    return ""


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
        filtered = [item for mag, item in scored if mag >= 100 or "customer" in item.lower() or "order" in item.lower()]
        return filtered or [scored[0][1]]
    return [item for _, item in scored]


def fetch_github_repo_metrics(
    repo_url: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    session: requests.Session | None = None,
) -> GitHubRepoMetrics:
    """Fetch public GitHub metadata, README, and data/SQL/code files via API with raw/HTML fallback."""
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
    headers = _api_headers()

    default_branch = "main"
    api_rate_limited = False

    # 1. Repo metadata (fall back cleanly to raw/HTML mode on 403/429 rate-limit)
    try:
        meta_resp = http.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}",
            headers=headers,
            timeout=timeout,
        )
        if meta_resp.status_code == 404:
            metrics.error = f"GitHub repository '{owner}/{repo}' was not found (or is private)."
            return metrics
        if meta_resp.status_code in {403, 429}:
            api_rate_limited = True
        else:
            meta_resp.raise_for_status()
            meta = meta_resp.json()
            metrics.description = str(meta.get("description") or "").strip()
            metrics.language = str(meta.get("language") or "").strip()
            metrics.stars = int(meta.get("stargazers_count") or 0)
            metrics.forks = int(meta.get("forks_count") or 0)
            default_branch = str(meta.get("default_branch") or "main").strip()
    except (requests.RequestException, ValueError):
        api_rate_limited = True

    # 2. Fetch README.md (API first, raw.githubusercontent.com fallback across main/master)
    readme_text = ""
    if not api_rate_limited:
        try:
            rm_resp = http.get(
                f"{GITHUB_API_BASE}/repos/{owner}/{repo}/readme",
                headers=headers,
                timeout=timeout,
            )
            if rm_resp.status_code == 200:
                rm_data = rm_resp.json()
                encoded = rm_data.get("content", "")
                if encoded and rm_data.get("encoding") == "base64":
                    readme_text = base64.b64decode(encoded).decode("utf-8", errors="replace")
                elif rm_data.get("download_url"):
                    raw_rm = http.get(str(rm_data["download_url"]), headers=_web_headers(), timeout=timeout)
                    if raw_rm.status_code == 200:
                        readme_text = raw_rm.text
        except (requests.RequestException, ValueError):
            pass

    if not readme_text:
        candidate_branches = [default_branch] if not api_rate_limited else ["main", "master"]
        for br in candidate_branches:
            for rm_name in ("README.md", "readme.md", "Readme.md"):
                raw_b, _ = _fetch_raw_bytes(owner, repo, br, rm_name, http, timeout)
                if raw_b:
                    default_branch = br
                    readme_text = raw_b.decode("utf-8", errors="replace")
                    break
            if readme_text:
                break

    readme_only = GitHubRepoMetrics(repo_url=normalized_url)
    if readme_text:
        metrics.files_scanned.append("README.md")
        _extract_metrics_from_text(readme_text, metrics)
        _extract_metrics_from_text(readme_text, readme_only)
    readme_dataset_rows = [
        r for r in readme_only.row_counts if re.search(r"\b(?:rows?|records?|entries|samples)\b", r, re.I)
    ]
    readme_dataset_cols = [
        c for c in readme_only.scale_metrics if re.search(r"\b(?:columns?|cols?|features?|fields?)\b", c, re.I)
    ]

    # 3. Fetch repository file tree (API tree first, HTML scraper fallback when rate-limited)
    all_paths: list[str] = []
    tree_items: list[dict[str, Any]] = []
    if not api_rate_limited:
        try:
            tree_resp = http.get(
                f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1",
                headers=headers,
                timeout=timeout,
            )
            if tree_resp.status_code == 200:
                tree_items = tree_resp.json().get("tree", []) or []
            elif tree_resp.status_code in {403, 429}:
                api_rate_limited = True
        except (requests.RequestException, ValueError):
            api_rate_limited = True

    if not tree_items:
        tree_items = _scrape_repo_tree_html(owner, repo, default_branch, http, timeout)
        if not tree_items and default_branch == "main":
            master_items = _scrape_repo_tree_html(owner, repo, "master", http, timeout)
            if master_items:
                default_branch = "master"
                tree_items = master_items

    all_paths = [str(i.get("path", "")) for i in tree_items if i.get("type") == "blob"]

    dataset_results: list[tuple[int, int, int]] = []
    notebook_shapes: list[tuple[int, int]] = []
    total_sql_tables = 0
    total_sql_views = 0
    total_sql_queries = 0
    total_api_routes = 0

    for path in _select_repo_files(tree_items):
        lower = path.lower()
        tier = _data_file_priority(path)
        if lower.endswith(".csv"):
            try:
                rows_c, cols_c = _stream_csv_counts(owner, repo, default_branch, path, http, timeout)
            except requests.RequestException:
                continue
            if rows_c > 0 or cols_c > 0:
                metrics.files_scanned.append(path)
            if rows_c > 0:
                dataset_results.append((tier, rows_c, cols_c))
            elif cols_c > 0:
                metrics.scale_metrics.append(f"{cols_c} columns")
            continue

        byte_cap = MAX_XLSX_BYTES if lower.endswith(".xlsx") else MAX_RAW_BYTES
        try:
            raw_bytes, _ = _fetch_raw_bytes(
                owner, repo, default_branch, path, http, timeout, max_bytes=byte_cap
            )
        except requests.RequestException:
            continue
        if not raw_bytes:
            continue
        metrics.files_scanned.append(path)
        if lower.endswith(".xlsx"):
            rows_x, cols_x = _analyze_xlsx_bytes(raw_bytes)
            if rows_x > 0:
                dataset_results.append((tier, rows_x, cols_x))
            elif cols_x > 0:
                metrics.scale_metrics.append(f"{cols_x} columns")
        elif lower.endswith(".sql"):
            t_c, v_c, q_c = _analyze_sql_content(raw_bytes.decode("utf-8", errors="replace"))
            total_sql_tables += t_c
            total_sql_views += v_c
            total_sql_queries += q_c
        elif lower.endswith(".ipynb"):
            notebook_shapes.extend(_analyze_ipynb_content(raw_bytes.decode("utf-8", errors="replace"), metrics))
        elif lower.endswith(".py"):
            r_c, py_t_c = _analyze_py_content(raw_bytes.decode("utf-8", errors="replace"), metrics)
            total_api_routes += r_c
            total_sql_tables += py_t_c

    # Prioritize README-documented counts first, then cleaned/processed datasets, then largest dataset.
    repo_metric_items: list[str] = []
    if readme_dataset_rows:
        repo_metric_items.append(readme_dataset_rows[0])
        if readme_dataset_cols:
            repo_metric_items.append(readme_dataset_cols[0])
        elif dataset_results:
            _, _, best_cols = max(dataset_results, key=lambda x: (-x[0], x[1], x[2]))
            if best_cols > 0:
                repo_metric_items.append(f"{best_cols} columns")
        metrics.row_counts = list(readme_dataset_rows) + [
            r for r in metrics.row_counts if r not in readme_dataset_rows
        ]
    elif dataset_results:
        _, best_rows, best_cols = max(dataset_results, key=lambda x: (-x[0], x[1], x[2]))
        col_phrase = readme_dataset_cols[0] if readme_dataset_cols else (f"{best_cols} columns" if best_cols > 0 else "")
        if col_phrase:
            metrics.row_counts.append(f"{best_rows:,} records across {col_phrase}")
        else:
            metrics.row_counts.append(f"{best_rows:,} records")
        repo_metric_items.append(f"{best_rows:,} records")
        if col_phrase:
            repo_metric_items.append(col_phrase)
    elif notebook_shapes:
        best_rows, best_cols = max(notebook_shapes, key=lambda x: (x[0], x[1]))
        col_phrase = readme_dataset_cols[0] if readme_dataset_cols else (f"{best_cols} columns" if best_cols > 0 else "")
        if col_phrase:
            metrics.row_counts.append(f"{best_rows:,} records across {col_phrase}")
        else:
            metrics.row_counts.append(f"{best_rows:,} records")
        repo_metric_items.append(f"{best_rows:,} records")
        if col_phrase:
            repo_metric_items.append(col_phrase)

    if total_sql_tables > 0:
        noun = "table" if total_sql_tables == 1 else "tables"
        phrase = f"{total_sql_tables} relational SQL {noun}"
        metrics.sql_counts.append(phrase)
        repo_metric_items.append(phrase)
    if total_sql_views > 0:
        noun = "view" if total_sql_views == 1 else "views"
        phrase = f"{total_sql_views} SQL {noun}"
        metrics.sql_counts.append(phrase)
        repo_metric_items.append(phrase)
    if total_sql_queries > 0:
        noun = "query" if total_sql_queries == 1 else "queries"
        phrase = f"{total_sql_queries} analytical SQL {noun}"
        metrics.sql_counts.append(phrase)
        repo_metric_items.append(phrase)
    if total_api_routes > 0:
        noun = "endpoint" if total_api_routes == 1 else "endpoints"
        phrase = f"{total_api_routes} REST API {noun}"
        metrics.scale_metrics.append(phrase)
        repo_metric_items.append(phrase)

    metrics.row_counts = _prioritize_scale_metrics(metrics.row_counts)
    metrics.sql_counts = _dedupe(metrics.sql_counts)
    metrics.dax_counts = _dedupe(metrics.dax_counts)
    metrics.kpi_counts = _dedupe(metrics.kpi_counts)
    metrics.ml_scores = _dedupe(metrics.ml_scores)
    metrics.scale_metrics = _dedupe(metrics.scale_metrics)
    metrics.tools_detected = _detect_tools_from_repo(readme_text, all_paths, metrics.language)
    metrics.purpose = _extract_purpose_from_readme(readme_text, metrics.description)

    # repo_metrics holds crisp individual verified tokens (e.g. ["1,173 records", "9 columns", ...])
    if not repo_metric_items:
        repo_metric_items = list(metrics.row_counts[:2])
    repo_metric_items.extend(metrics.dax_counts[:2] + metrics.kpi_counts[:2] + metrics.ml_scores[:2])
    metrics.repo_metrics = _dedupe(repo_metric_items)

    # verified_facts keeps clean combined phrases for bullet insertion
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
    logger.info(
        "Extracted repo_metrics for %s/%s: %s (files=%s)",
        owner,
        repo,
        metrics.repo_metrics,
        metrics.files_scanned,
    )
    return metrics
