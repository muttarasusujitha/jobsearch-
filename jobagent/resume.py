"""Local resume parsing and profile creation for manual-application mode."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


class ResumeError(ValueError):
    """Raised when an uploaded resume cannot be read locally."""


SKILLS = (
    "python", "django", "flask", "fastapi", "sql", "postgresql", "mysql", "mongodb",
    "aws", "azure", "gcp", "docker", "kubernetes", "terraform", "git", "linux",
    "javascript", "typescript", "react", "node.js", "java", "spring", "c#", ".net",
    "pandas", "numpy", "spark", "power bi", "tableau", "machine learning", "rest api",
)
ROLE_PATTERNS = (
    "Software Engineer", "Backend Developer", "Frontend Developer", "Full Stack Developer",
    "Python Developer", "Data Analyst", "Data Scientist", "Data Engineer", "DevOps Engineer",
    "QA Engineer", "Product Manager", "Business Analyst", "Mobile Developer",
)

TARGET_COMPANIES = [
    "Amazon", "Zepto", "Zomato", "Blinkit", "UST", "Flipkart", "Myntra",
    "Capgemini", "Cognizant", "Wipro", "IBM", "Cisco", "Honeywell",
    "JPMorgan", "JPMorganChase", "JPMC", "JP Morgan", "Tata Consultancy Services", "TCS",
    "Deloitte", "Accenture", "HP", "HP Inc.", "HCL", "HCLTech", "PayPal", "Paytm",
    "BICS Global",
]


def extract_resume(filename: str, content: bytes) -> str:
    """Extract text from a PDF, DOCX, or plain-text resume without uploading it."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - installation is a project dependency
            raise ResumeError("PDF support is unavailable. Install pypdf and try again.") from exc
        from io import BytesIO

        text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages)
    elif suffix == ".docx":
        try:
            from docx import Document
        except ImportError as exc:  # pragma: no cover
            raise ResumeError("DOCX support is unavailable. Install python-docx and try again.") from exc
        from io import BytesIO

        text = "\n".join(paragraph.text for paragraph in Document(BytesIO(content)).paragraphs)
    elif suffix == ".txt":
        text = content.decode("utf-8", errors="replace")
    else:
        raise ResumeError("Upload a PDF, DOCX, or TXT resume.")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 40:
        raise ResumeError("I could not extract enough text from that resume. Try a text-based PDF or DOCX file.")
    return text


def infer_profile(text: str) -> dict[str, Any]:
    """Suggest editable search preferences from resume text; never sends it anywhere."""
    lowered = text.lower()
    skills = [skill for skill in SKILLS if re.search(rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])", lowered)]
    roles = [role for role in ROLE_PATTERNS if role.lower() in lowered]
    if not roles and "python" in skills:
        roles = ["Python Developer", "Backend Developer"]

    email = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", text, re.I)
    phone = re.search(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,5}\)?[\s.-]?)?\d{5}[\s.-]?\d{5}", text)
    years = re.search(r"(\d{1,2})\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience", lowered)
    return {
        "email": email.group(0) if email else "",
        "phone": phone.group(0).strip() if phone else "",
        "roles": roles,
        "skills": skills,
        "experience_years": int(years.group(1)) if years else 0,
    }


def _toml(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def write_profile(
    path: Path,
    *,
    first_name: str,
    last_name: str,
    email: str,
    phone: str,
    city: str,
    country: str,
    roles: list[str],
    locations: list[str],
    experience_years: int,
    skills: list[str],
    platforms: list[str],
    resume_filename: str,
    resume_content: bytes,
) -> None:
    """Write a local profile with review-first, user-triggered applications."""
    path.parent.mkdir(parents=True, exist_ok=True)
    resume_path = path.parent / f"resume{Path(resume_filename).suffix.lower()}"
    resume_path.write_bytes(resume_content)
    values = {
        "first_name": first_name, "last_name": last_name, "email": email, "phone": phone,
        "city": city, "country": country, "resume_path": resume_path.name,
        "roles": roles, "locations": locations, "experience_years": experience_years,
        "skills": skills, "platforms": platforms,
    }
    config = f'''# Generated locally from the dashboard. Review and edit as needed.
[personal]
first_name = {_toml(values["first_name"])}
last_name = {_toml(values["last_name"])}
email = {_toml(values["email"])}
phone = {_toml(values["phone"])}
city = {_toml(values["city"])}
country = {_toml(values["country"])}
resume_path = {_toml(values["resume_path"])}

[preferences]
roles = {_toml(values["roles"])}
locations = {_toml(values["locations"])}
experience_years = {values["experience_years"]}
max_required_experience_years = 1
must_have_keywords = []
nice_to_have_keywords = {_toml(values["skills"])}
exclude_keywords = []
exclude_title_keywords = []
exclude_companies = []
preferred_companies = {_toml(TARGET_COMPANIES)}
strict_location = false
experience_tolerance = 1
min_score = 50

[limits]
review_mode = true
manual_apply_only = false
daily_max = 5
per_platform_daily_max = 3

[platforms]
enabled = {_toml(values["platforms"])}

[platforms.linkedin]
easy_apply_only = false
posted_within = "r604800"
max_pages = 2
remote_country = {_toml(values["country"])}

[platforms.naukri]
job_age_days = 7
max_pages = 2

[platforms.amazon]
max_pages = 2

[platforms.smartrecruiters]
companies = [{{ identifier = "Zomato1", company = "Zomato" }}]
max_pages = 2
max_details_per_company = 40

[platforms.oracle]
sites = [{{ url = "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/jobs", company = "JPMorgan Chase" }}]
max_pages = 3

[platforms.workday]
sites = [
  {{ url = "https://accenture.wd103.myworkdayjobs.com/AccentureCareers", company = "Accenture" }},
  {{ url = "https://cisco.wd5.myworkdayjobs.com/Cisco_Careers", company = "Cisco" }},
]
max_pages = 2
max_details_per_site = 10

[platforms.successfactors]
sites = [
  {{ url = "https://jobs.sap.com", company = "SAP" }},
  {{ url = "https://careers.wipro.com", company = "Wipro" }},
  {{ url = "https://careers.hcltech.com", company = "HCLTech" }},
  {{ url = "https://careers.ey.com", company = "EY" }},
]
max_pages = 2
max_details_per_site = 10

[platforms.greenhouse]
boards = ["groww"]

[platforms.lever]
companies = ["cred", "meesho", "paytm"]

[platforms.ashby]
companies = ["sycamore", "gainsight", "bolna", "sarvam", "ema", "avoca"]

[platforms.wellfound]
max_pages = 1
'''
    path.write_text(config, encoding="utf-8")
