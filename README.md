# AI Resume Analyzer & Job Optimizer (ResumeForge AI)

A **100% local, privacy-first web application** built with Python, Streamlit, and Ollama that analyzes your resume for a specific target job role (and optional job description), collects missing factual details through smart questions, rewrites bullets with strong action verbs, independently re-scores the generated resume, and exports an ATS-friendly `.docx` and `.pdf` plus full optimization reports.

---

## 10-Step Workflow

1. **Dashboard:** Overview of your ATS score, role/job match, keyword alignment, and quick actions.
2. **Target Job Role:** Answer *"Which job role are you targeting?"* (e.g., Data Analyst, Business Analyst, Data Scientist, AI Engineer, Python Developer, Software Developer).
3. **Upload Resume:** Upload PDF or DOCX, inspect extracted text, and detect layout risks (tables, columns, images, headers/footers).
4. **Job Description (Optional):** Paste a specific job posting for **Targeted Job Description Mode**, or skip to use **Default Role Mode** industry baselines.
5. **ATS Analysis:** Transparent 7-criterion ATS score (`0–100`), weak bullets, spelling/grammar checks, and missing keywords/skills.
6. **Smart Questions:** Short targeted questions to collect real missing details (links, verified metrics, tools used, certifications, achievements) without fabrication.
7. **Resume Optimization:** Edit, approve, or reject tailored summary, `Action Verb + Task + Tools + Impact` bullet rewrites, grammar fixes, and genuine missing skills.
8. **Before & After Comparison:** Independently re-parses the generated `.docx` using the exact same scoring engine and shows Original vs. Optimized scores, criteria that improved, and criteria that still need work.
9. **Resume Preview & Editing:** Dark section editor paired with a live white-paper ATS resume preview.
10. **Export Center:** Download **Optimized Resume (`.docx` & `.pdf`)**, **Full ATS & Comparison Report (`.docx`, `.md`, `.json`)**, **Missing Keywords Report (`.md`, `.csv`)**, and **Improvement Summary (`.md`)**.

---

## Setup & How to Run (Windows PowerShell)

1. Ensure Python 3.10+ and [Ollama](https://ollama.com) are installed:
   ```powershell
   ollama serve
   ollama pull phi4-mini
   ```
2. Navigate to the project folder and activate `.venv`:
   ```powershell
   cd D:\ai-resume-analyzer
   .\.venv\Scripts\Activate.ps1
   ```
3. Run the application:
   ```powershell
   streamlit run app.py
   ```

---

## Environment Configuration (Deployment Preparation)

Configuration is centralized in [src/config.py](src/config.py) using environment variables with local defaults:
- `OLLAMA_BASE_URL` (default: `http://127.0.0.1:11434`)
- `OLLAMA_TIMEOUT_SECONDS` (default: `90`)
- `MAX_UPLOAD_MB` (default: `10`)

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
