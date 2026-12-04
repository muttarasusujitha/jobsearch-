"""HTTP backend service for the dashboard and job-agent workers."""

from __future__ import annotations

import os
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict, field_validator, HttpUrl, TypeAdapter

from . import db
from .config import CONFIG_DIR, DATA_DIR, ConfigError, load_settings
from .resume import ResumeError, extract_resume, infer_profile, write_profile

ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = CONFIG_DIR / "profile.toml"
LOG_FILE = DATA_DIR / "agent.log"
ACTIVE_PROCESSES: dict[str, subprocess.Popen[str]] = {}

app = FastAPI(title="Job Agent API", version="1.0.0")
cors_origins = [origin.strip() for origin in os.environ.get("JOBAGENT_FRONTEND_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8501,http://localhost:8501").split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware, allow_origins=cors_origins, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


class StatusChange(BaseModel):
    status: str
    note: str = "Changed in dashboard"


class BulkStatusChange(BaseModel):
    ids: list[int] = Field(min_length=1)
    status: str
    note: str = "Changed in dashboard"


class ManualApplication(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str = ""
    platform: str = Field(min_length=1)
    url: str

    @field_validator("url")
    @classmethod
    def valid_application_url(cls, value: str) -> str:
        return str(TypeAdapter(HttpUrl).validate_python(value))


class AgentRequest(BaseModel):
    action: Literal["discover", "match", "track", "login", "apply", "run"]
    platform: str | None = None
    rescore: bool = False
    dry_run: bool = False
    limit: int | None = Field(default=None, ge=1)


class PreferencesUpdate(BaseModel):
    roles: list[str] = Field(min_length=1, max_length=20)
    locations: list[str] = Field(max_length=20)
    max_required_experience_years: int = Field(default=1, ge=0, le=50)
    enabled_platforms: list[str] = Field(min_length=1, max_length=20)


def _profile():
    try:
        return load_settings(), ""
    except ConfigError as exc:
        return None, str(exc)


def _write_local_preferences(settings, roles: list[str], locations: list[str], max_years: int, enabled: list[str]) -> None:
    """Persist dashboard settings in an ignored override, preserving profile.toml."""
    from .platforms import PLATFORMS

    invalid = sorted(set(enabled) - set(PLATFORMS))
    if invalid:
        raise HTTPException(400, f"Unsupported job sources: {', '.join(invalid)}")
    path = settings.path.parent / "preferences.local.toml"
    content = (
        "[preferences]\n"
        f"roles = {json.dumps(roles, ensure_ascii=False)}\n"
        f"locations = {json.dumps(locations, ensure_ascii=False)}\n"
        f"max_required_experience_years = {int(max_years)}\n\n"
        "[platforms]\n"
        f"enabled = {json.dumps(enabled, ensure_ascii=False)}\n"
    )
    path.write_text(content, encoding="utf-8")


def _task_status(task_id: str) -> dict[str, object]:
    database = db.connect()
    row = database.service_tasks.find_one({"task_id": task_id})
    if not row:
        raise HTTPException(404, "Task not found")
    process = ACTIVE_PROCESSES.get(task_id)
    status = row["status"]
    exit_code = row.get("exit_code")
    if process:
        result = process.poll()
        if result is not None:
            status = "completed" if result == 0 else "failed"
            exit_code = result
            database.service_tasks.update_one(
                {"task_id": task_id}, {"$set": {"status": status, "exit_code": exit_code, "updated_at": db.now_iso()}}
            )
            ACTIVE_PROCESSES.pop(task_id, None)
    return {
        "task_id": task_id, "action": row["action"], "platform": row.get("platform"),
        "status": status, "exit_code": exit_code,
    }


@app.on_event("startup")
def initialize_database() -> None:
    db.ping()
    db.connect()


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    db.ping()
    return {"status": "ok", "service": "job-agent-api", "database": "mongodb"}


@app.get("/api/v1/profile")
def profile() -> dict[str, object]:
    settings, error = _profile()
    if not settings:
        return {"configured": False, "error": error, "profile_exists": PROFILE_PATH.exists()}
    return {
        "configured": True, "error": "", "profile_exists": PROFILE_PATH.exists(),
        "path": str(settings.path), "personal": {
            "first_name": settings.personal.get("first_name", ""),
            "last_name": settings.personal.get("last_name", ""),
            "city": settings.personal.get("city", ""),
        },
        "preferences": settings.preferences, "limits": settings.limits,
        "email": {"enabled": bool(settings.email.get("enabled", False))},
        "enabled_platforms": settings.enabled_platforms, "review_mode": settings.review_mode,
    }


@app.put("/api/v1/preferences")
def update_preferences(update: PreferencesUpdate) -> dict[str, object]:
    settings, error = _profile()
    if not settings:
        raise HTTPException(409, error or "Create a resume profile first")
    roles = [value.strip() for value in update.roles if value.strip()]
    locations = [value.strip() for value in update.locations if value.strip()]
    if not roles:
        raise HTTPException(400, "Add at least one job title")
    if not update.enabled_platforms:
        raise HTTPException(400, "Enable at least one job source")
    _write_local_preferences(settings, roles, locations, update.max_required_experience_years, update.enabled_platforms)
    return {"status": "saved", "roles": roles, "locations": locations,
            "max_required_experience_years": update.max_required_experience_years,
            "enabled_platforms": update.enabled_platforms}


@app.get("/api/v1/connections")
def list_connections() -> list[dict[str, object]]:
    from .platforms import PLATFORMS

    settings, _ = _profile()
    if not settings:
        return []
    rows = db.connect().connections.find({}, {"_id": 0})
    by_platform = {row.get("platform"): row for row in rows}
    return [
        {"platform": name, "connected": bool(by_platform.get(name, {}).get("connected", False)),
         "verified_at": by_platform.get(name, {}).get("verified_at"),
         "error": (str(by_platform.get(name, {}).get("error", "")).splitlines() or [""])[0][:240]}
        for name, adapter in PLATFORMS.items()
        if adapter(settings).login_urls()
    ]


@app.get("/api/v1/source-health")
def source_health() -> list[dict[str, object]]:
    """Return the last discovery outcome for every source the agent has run."""
    return list(db.connect().source_health.find({}, {"_id": 0}).sort("platform", 1))


@app.get("/api/v1/jobs")
def list_jobs() -> list[dict[str, object]]:
    database = db.connect()
    cursor = database.jobs.find({}, {"_id": 0}).sort("status_updated_at", -1)
    return list(cursor)


@app.get("/api/v1/dashboard")
def dashboard_data() -> dict[str, object]:
    database = db.connect()
    return {
        "last_event": db.latest_event(database),
        "today_start_utc": db.start_of_local_day_utc(),
        "statuses": db.STATUSES,
        "recent_events": db.recent_events(database),
    }


@app.get("/api/v1/jobs/notes")
def latest_job_notes(ids: str = "") -> dict[str, str]:
    try:
        job_ids = [int(value) for value in ids.split(",") if value.strip()]
    except ValueError as exc:
        raise HTTPException(400, "Job IDs must be comma separated integers") from exc
    return {str(key): value for key, value in db.latest_notes(db.connect(), job_ids).items()}


@app.get("/api/v1/jobs/{job_id}")
def get_job(job_id: int) -> dict[str, object]:
    row = db.connect().jobs.find_one({"id": job_id}, {"_id": 0})
    if not row:
        raise HTTPException(404, "Opening not found")
    return row


@app.post("/api/v1/jobs/{job_id}/status")
def change_status(job_id: int, change: StatusChange) -> dict[str, str]:
    database = db.connect()
    if not database.jobs.find_one({"id": job_id}, {"_id": 1}):
        raise HTTPException(404, "Job not found")
    try:
        db.set_status(database, job_id, change.status, change.note)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "updated"}


@app.post("/api/v1/jobs/status")
def change_many_statuses(change: BulkStatusChange) -> dict[str, int]:
    database = db.connect()
    existing = {row["id"] for row in database.jobs.find({"id": {"$in": change.ids}}, {"id": 1})}
    missing = sorted(set(change.ids) - existing)
    if missing:
        raise HTTPException(404, f"Jobs not found: {missing}")
    try:
        for job_id in change.ids:
            db.set_status(database, job_id, change.status, change.note)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"updated": len(change.ids)}


@app.post("/api/v1/jobs/manual")
def create_manual_application(application: ManualApplication) -> dict[str, object]:
    if not application.url.startswith(("http://", "https://")):
        raise HTTPException(400, "URL must start with http:// or https://")
    job_id = db.create_manual_application(
        db.connect(), platform=application.platform, url=application.url,
        title=application.title, company=application.company, location=application.location,
    )
    return {"id": job_id, "status": "applied"}


@app.post("/api/v1/profile/preview")
async def preview_resume(file: UploadFile = File(...)) -> dict[str, object]:
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(413, "Resume must be 10 MB or smaller")
    try:
        extracted = extract_resume(file.filename or "resume", content)
    except ResumeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"text": extracted[:12000], "suggestions": infer_profile(extracted)}


@app.post("/api/v1/profile")
async def save_resume_profile(
    file: UploadFile = File(...),
    first_name: str = Form(...),
    last_name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    city: str = Form(""),
    country: str = Form("India"),
    roles: str = Form(...),
    locations: str = Form(...),
    experience_years: int = Form(..., ge=0, le=50),
    skills: str = Form(""),
    platforms: list[str] = Form(...),
    replace_existing: bool = Form(False),
) -> dict[str, str]:
    if PROFILE_PATH.exists() and not replace_existing:
        raise HTTPException(409, "A profile already exists; explicitly confirm replacement to overwrite it")
    from .platforms import PLATFORMS

    allowed_platforms = set(PLATFORMS)
    if not platforms or any(platform not in allowed_platforms for platform in platforms):
        raise HTTPException(400, "Choose one or more supported job sources")
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(413, "Resume must be 10 MB or smaller")
    filename = file.filename or "resume.pdf"
    try:
        extract_resume(filename, content)
        write_profile(
            PROFILE_PATH,
            first_name=first_name.strip(), last_name=last_name.strip(), email=email.strip(), phone=phone.strip(),
            city=city.strip(), country=country.strip() or "India",
            roles=[value.strip() for value in re.split(r"[,\r\n]+", roles) if value.strip()],
            locations=[value.strip() for value in locations.split(",") if value.strip()],
            experience_years=experience_years,
            skills=[value.strip() for value in skills.split(",") if value.strip()],
            platforms=platforms, resume_filename=filename, resume_content=content,
        )
    except ResumeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "saved", "config_path": str(PROFILE_PATH)}


@app.post("/api/v1/agents")
def start_agent(request: AgentRequest) -> dict[str, str]:
    if os.environ.get("JOBAGENT_DEMO") == "1":
        raise HTTPException(409, "Agents are disabled in demo mode")
    settings, error = _profile()
    if not settings:
        raise HTTPException(409, error or "Create a profile before starting agents")
    if request.action in {"apply", "run"} and settings.limits.get("manual_apply_only", False):
        raise HTTPException(409, "This profile is manual-application-only")
    if request.action == "login" and request.platform not in settings.enabled_platforms:
        enabled = list(settings.enabled_platforms)
        if request.platform:
            enabled.append(request.platform)
        _write_local_preferences(
            settings, settings.preferences.get("roles", []), settings.preferences.get("locations", []),
            int(settings.preferences.get("max_required_experience_years", 1)), list(dict.fromkeys(enabled)),
        )

    command = [sys.executable, "-m", "jobagent", request.action]
    if request.action == "login":
        if not request.platform:
            raise HTTPException(400, "A platform is required for login")
        command.append(request.platform)
    else:
        if request.platform:
            command.extend(["--platform", request.platform])
        if request.action == "match" and request.rescore:
            command.append("--rescore")
        if request.action in {"apply", "run"}:
            if request.dry_run:
                command.append("--dry-run")
            if request.action == "run":
                command.append("--auto-apply")
            elif request.limit:
                command.extend(["--limit", str(request.limit)])

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    task_id = uuid4().hex
    with open(LOG_FILE, "a", encoding="utf-8") as output:
        process = subprocess.Popen(
            command, cwd=ROOT,
            stdin=subprocess.PIPE if request.action == "login" else subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT, text=True,
        )
    ACTIVE_PROCESSES[task_id] = process
    now = db.now_iso()
    db.connect().service_tasks.insert_one({
        "task_id": task_id, "action": request.action, "platform": request.platform,
        "status": "running", "exit_code": None, "created_at": now, "updated_at": now,
    })
    return {"task_id": task_id, "status": "running"}


@app.get("/api/v1/agents/{task_id}")
def agent_status(task_id: str) -> dict[str, object]:
    return _task_status(task_id)


@app.post("/api/v1/agents/{task_id}/finish-login")
def finish_login(task_id: str) -> dict[str, str]:
    task = _task_status(task_id)
    if task["action"] != "login":
        raise HTTPException(400, "This task is not a login")
    process = ACTIVE_PROCESSES.get(task_id)
    if not process or process.poll() is not None or process.stdin is None:
        raise HTTPException(409, "Login process is no longer waiting")
    process.stdin.write("\n")
    process.stdin.flush()
    process.stdin.close()
    return {"status": "checking login"}


@app.get("/api/v1/agent-log")
def agent_log() -> dict[str, list[str]]:
    if not LOG_FILE.exists():
        return {"lines": []}
    return {"lines": LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]}
