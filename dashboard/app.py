"""Job Agent dashboard. Run with: python -m jobagent dashboard  (or: python -m jobagent demo)"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode

import altair as alt
import httpx
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ui  # noqa: E402

st.set_page_config(page_title="Job Agent", page_icon="💼", layout="wide", initial_sidebar_state="expanded")
st.markdown(ui.CSS, unsafe_allow_html=True)

DEMO = os.environ.get("JOBAGENT_DEMO") == "1"
API_URL = os.environ.get("JOBAGENT_API_URL", "http://127.0.0.1:8000").rstrip("/")
TRACKED = ["applied", "viewed", "shortlisted", "interview", "offer", "rejected"]
BOARD = ["applied", "viewed", "shortlisted", "interview", "offer", "rejected"]
STATUSES = list(ui.STATUS_META)
TAB_LABELS = [
    "\U0001f4ca Overview", "\U0001f5c2\ufe0f Pipeline", "\U0001f3af Matching", "\u2795 Application entry",
    "\U0001f4e8 Applied", "\u2b50 Shortlisted", "\U0001f3a4 Interview / Offer", "\u26a0\ufe0f Attention",
    "\U0001f50d Explore", "\U0001f9fe Resume & settings",
]


class APIError(RuntimeError):
    pass


def api_request(method: str, path: str, **kwargs):
    try:
        response = httpx.request(method, f"{API_URL}/api/v1{path}", timeout=30, **kwargs)
    except httpx.RequestError as exc:
        raise APIError(f"Backend service is unavailable at {API_URL}. Start it with `python -m jobagent dashboard`.") from exc
    if response.is_error:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        if isinstance(detail, list):
            detail = "; ".join(
                f"{item.get('loc', ['Field'])[-1]}: {item.get('msg', 'Invalid value')}"
                if isinstance(item, dict) else str(item)
                for item in detail
            )
        raise APIError(str(detail))
    return response.json()


# ------------------------------------------------------------------ data
def load_jobs() -> pd.DataFrame:
    df = pd.DataFrame(api_request("GET", "/jobs"))
    if df.empty:
        return pd.DataFrame(columns=["id", "platform", "title", "company", "location", "score", "status", "match_reasons", "url", "discovered_at", "applied_at", "status_updated_at"])
    for col in ("discovered_at", "applied_at", "status_updated_at"):
        df[col] = pd.to_datetime(df[col], errors="coerce", utc=True).dt.tz_convert(None)
    return df


def last_notes(ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    result = api_request("GET", "/jobs/notes", params={"ids": ",".join(map(str, ids))})
    return {int(key): value for key, value in result.items()}


def run_agent(*args: str) -> None:
    if DEMO:
        st.toast("Demo mode: agents are disabled.", icon="🧪")
        return
    if args and args[0] == "apply" and settings and settings.limits.get("manual_apply_only", False):
        st.toast("Manual application mode is on. Open a listing and apply yourself.", icon="✋")
        return
    action = args[0]
    request = {"action": action}
    if action == "match" and "--rescore" in args:
        request["rescore"] = True
    if action == "apply":
        request["dry_run"] = "--dry-run" in args
        if "--limit" in args:
            request["limit"] = int(args[args.index("--limit") + 1])
    try:
        task = api_request("POST", "/agents", json=request)
    except APIError as exc:
        st.error(str(exc))
        return
    st.session_state["last_agent_task"] = task["task_id"]
    st.session_state["last_agent_action"] = action
    st.toast(f"Started {action} worker", icon="🚀")


def start_login(platform: str) -> None:
    """Open a visible browser for the user to sign in to a supported job board."""
    if DEMO or not settings:
        st.warning("Save a resume profile and switch to live mode before connecting an account.")
        return
    try:
        task = api_request("POST", "/agents", json={"action": "login", "platform": platform})
    except APIError as exc:
        st.error(str(exc))
        return
    st.session_state[f"login_task_{platform}"] = task["task_id"]


def launch_live_profile() -> str:
    """Start an isolated API plus dashboard against the live MongoDB database."""
    existing_url = st.session_state.get("live_dashboard_url")
    existing_process = st.session_state.get("live_dashboard_process")
    if existing_url and existing_process and existing_process.poll() is None:
        return existing_url

    with socket.socket() as port_socket:
        port_socket.bind(("127.0.0.1", 0))
        port = port_socket.getsockname()[1]
    env = os.environ.copy()
    env.pop("JOBAGENT_DEMO", None)
    env["JOBAGENT_CONFIG"] = str(ROOT / "config" / "profile.toml")
    env["JOBAGENT_DATA_DIR"] = str(ROOT / "data")
    env["MONGODB_DATABASE"] = "jobagent"
    process = subprocess.Popen(
        [sys.executable, "-m", "jobagent", "dashboard", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    url = f"http://localhost:{port}/"
    st.session_state["live_dashboard_process"] = process
    st.session_state["live_dashboard_url"] = url
    return url


def set_many(ids: list[int], status: str, note: str) -> None:
    api_request("POST", "/jobs/status", json={"ids": [int(job_id) for job_id in ids], "status": status, "note": note})


def set_status(job_id: int, status: str, note: str) -> None:
    api_request("POST", f"/jobs/{int(job_id)}/status", json={"status": status, "note": note})


def create_manual_application(title: str, company: str, location: str, platform: str, url: str) -> None:
    api_request("POST", "/jobs/manual", json={"title": title, "company": company, "location": location, "platform": platform, "url": url})


def open_listing(row, key: str) -> None:
    url = str(row.get("url") or "")
    if url.startswith(("http://", "https://")):
        st.link_button("Open listing", url, key=key, use_container_width=True)
    else:
        st.caption("No listing link")


def application_table(data: pd.DataFrame, key: str) -> None:
    if data.empty:
        st.markdown(ui.empty_state("📭", "Nothing here yet", "Applications will appear on this page as their status changes."), unsafe_allow_html=True)
        return
    view = data[["id", "status", "platform", "title", "company", "location", "applied_at", "status_updated_at", "url"]]
    edited = st.data_editor(
        view,
        hide_index=True,
        use_container_width=True,
        height=min(600, 38 * (len(view) + 1) + 4),
        disabled=[c for c in view.columns if c != "status"],
        column_config={
            "id": None,
            "status": st.column_config.SelectboxColumn("Status", options=TRACKED, required=True, width="small"),
            "platform": st.column_config.TextColumn("Platform", width="small"),
            "title": st.column_config.TextColumn("Role", width="large"),
            "company": "Company",
            "location": "Location",
            "applied_at": st.column_config.DatetimeColumn("Applied", format="DD MMM, HH:mm"),
            "status_updated_at": st.column_config.DatetimeColumn("Updated", format="DD MMM, HH:mm"),
            "url": st.column_config.LinkColumn("Link", display_text="Open ↗", width="small"),
        },
        key=key,
    )
    changed = edited[edited["status"] != view["status"]]
    if not changed.empty:
        st.info(f"{len(changed)} status change(s) not saved yet.")
        if st.button("💾 Save changes", type="primary", key=f"{key}_save"):
            for _, row in changed.iterrows():
                api_request("POST", f"/jobs/{int(row['id'])}/status", json={"status": row["status"], "note": "Changed in dashboard"})
            st.rerun()


def resume_setup() -> None:
    """Upload a resume to the backend service and create a manual-only search profile."""
    st.markdown(ui.section("Resume profile", "upload in the sidebar, review suggestions, then search manually"), unsafe_allow_html=True)
    st.caption("The backend stores your resume locally and uses it to suggest preferences. Applications are never submitted automatically.")
    if st.session_state.pop("profile_saved_notice", False) and not DEMO:
        st.success("Resume profile saved. Search controls are ready to use.")
    profile_exists = bool(profile_data.get("profile_exists") or st.session_state.get("live_profile_saved"))
    if DEMO and profile_exists:
        st.success("Your reviewed resume profile is ready for live search.")
        if st.button("Start live search with this profile", type="primary", key="start_live_profile"):
            st.session_state["live_dashboard_url"] = launch_live_profile()
        live_url = st.session_state.get("live_dashboard_url")
        if live_url:
            st.link_button("Open live job dashboard", live_url, type="primary")
    upload = st.session_state.get("sidebar_resume_upload")
    if not upload:
        st.info("Choose a PDF, DOCX, or TXT file using Upload resume in the left sidebar.")
        return
    st.success(f"Selected resume: {upload.name}. Review the extracted details below, then save your profile.")

    file_content = upload.getvalue()
    preview_key = f"{upload.name}:{upload.size}"
    if st.session_state.get("resume_preview_key") != preview_key:
        try:
            preview = api_request(
                "POST", "/profile/preview",
                files={"file": (upload.name, file_content, upload.type or "application/octet-stream")},
            )
        except APIError as exc:
            st.error(str(exc))
            return
        st.session_state["resume_preview_key"] = preview_key
        st.session_state["resume_preview"] = preview
    preview = st.session_state["resume_preview"]
    extracted = preview["text"]
    suggestion = preview["suggestions"]
    if not extracted:
        st.error("No resume text could be extracted. Try a text-based PDF or DOCX.")
        return

    with st.expander("Preview extracted text", expanded=False):
        st.text(extracted[:6000])

    st.caption("Review these suggestions before saving. Resume extraction is local and may need a few corrections.")
    with st.form("resume_profile_form"):
        overwrite_profile = st.checkbox("Replace the existing profile and resume", value=False) if profile_exists else False
        c1, c2 = st.columns(2)
        first_name = c1.text_input("First name")
        last_name = c2.text_input("Last name")
        email = c1.text_input("Email", value=suggestion["email"])
        phone = c2.text_input("Phone", value=suggestion["phone"])
        city = c1.text_input("Your city", placeholder="e.g. Bengaluru")
        country = c2.text_input("Country", value="India")
        roles = st.text_input("Target roles", value=", ".join(suggestion["roles"]), placeholder="e.g. Backend Developer, Python Developer")
        locations = st.text_input("Preferred locations", placeholder="e.g. Bengaluru, Remote")
        experience = st.number_input("Years of experience", min_value=0, max_value=50, value=suggestion["experience_years"], step=1)
        skills = st.text_input("Skills to match", value=", ".join(suggestion["skills"]), placeholder="e.g. Python, FastAPI, SQL")
        searchable_platforms = ["linkedin", "naukri", "amazon", "oracle", "smartrecruiters", "workday"]
        platforms = st.multiselect(
            "Where to search",
            searchable_platforms,
            default=searchable_platforms,
            format_func=lambda p: ui.PLATFORM_META[p][0],
        )
        saved = st.form_submit_button("Save resume profile", type="primary")

    if saved:
        if profile_exists and not overwrite_profile:
            st.error("A profile already exists. Check the replace option above before saving over it.")
            return
        values = [first_name.strip(), last_name.strip(), email.strip(), phone.strip(), roles.strip(), locations.strip()]
        if not all(values):
            st.error("First name, last name, email, phone, target roles, and locations are required.")
            return
        if not platforms:
            st.error("Choose at least one platform to search.")
            return
        form_data = [
            ("first_name", first_name.strip()), ("last_name", last_name.strip()),
            ("email", email.strip()), ("phone", phone.strip()), ("city", city.strip()),
            ("country", country.strip() or "India"),
            ("roles", ",".join(item.strip() for item in roles.split(",") if item.strip())),
            ("locations", ",".join(item.strip() for item in locations.split(",") if item.strip())),
            ("experience_years", str(int(experience))),
            ("skills", ",".join(item.strip() for item in skills.split(",") if item.strip())),
            ("replace_existing", str(overwrite_profile).lower()),
        ] + [("platforms", platform) for platform in platforms]
        try:
            api_request(
                "POST", "/profile", data=form_data,
                files={"file": (upload.name, file_content, upload.type or "application/octet-stream")},
            )
        except APIError as exc:
            st.error(str(exc))
            return
        st.session_state["live_profile_saved"] = True
        st.session_state["profile_saved_notice"] = True
        st.rerun()


def utc_naive(dt: datetime) -> pd.Timestamp:
    return pd.Timestamp(dt.astimezone(timezone.utc).replace(tzinfo=None))


try:
    profile_data = api_request("GET", "/profile")
    dashboard_data = api_request("GET", "/dashboard")
    if profile_data.get("configured"):
        settings = SimpleNamespace(
            personal=profile_data.get("personal", {}), preferences=profile_data.get("preferences", {}),
            limits=profile_data.get("limits", {}), email=profile_data.get("email", {}),
            enabled_platforms=profile_data.get("enabled_platforms", []),
            review_mode=profile_data.get("review_mode", True), path=profile_data.get("path", "config/profile.toml"),
        )
    else:
        settings = None
    config_error = profile_data.get("error", "")
    all_jobs = load_jobs()
    api_error = ""
except APIError as exc:
    profile_data = {"configured": False, "profile_exists": False}
    dashboard_data = {"last_event": None, "today_start_utc": datetime.now(timezone.utc).isoformat(), "statuses": STATUSES, "recent_events": []}
    settings = None
    config_error = str(exc)
    api_error = str(exc)
    all_jobs = pd.DataFrame(columns=["id", "platform", "title", "company", "location", "score", "status", "match_reasons", "url", "discovered_at", "applied_at", "status_updated_at"])

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown(
        '<div class="side-brand"><div class="logo">💼</div><div><div class="name">Job Agent</div>'
        f'<div class="tag">{"Demo data" if DEMO else "Manual job search" if settings and settings.limits.get("manual_apply_only", False) else "Rule-based autopilot"}</div></div></div>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="side-label">Resume profile</div>', unsafe_allow_html=True)
    sidebar_resume = st.file_uploader(
        "Upload resume", type=["pdf", "docx", "txt"], key="sidebar_resume_upload",
        help="Choose a PDF, DOCX, or TXT file up to 10 MB.",
    )
    if sidebar_resume:
        st.caption(f"Selected: {sidebar_resume.name}")
        upload_id = sidebar_resume.file_id
        if st.session_state.get("resume_navigation_id") != upload_id:
            st.session_state["resume_navigation_id"] = upload_id
            st.query_params["job_tabs"] = TAB_LABELS[9]
            st.rerun()
    else:
        st.session_state.pop("resume_navigation_id", None)
    st.markdown('<div class="side-label">Search and connect</div>', unsafe_allow_html=True)
    manual_only = bool(settings and settings.limits.get("manual_apply_only", False))
    if DEMO:
        st.info("Sample data is active. Set up a resume profile, then switch to live mode.")
    elif manual_only:
        if st.button("Fetch matching openings", type="primary", use_container_width=True, disabled=not settings):
            run_agent("discover")
        st.caption("Apply yourself from each job listing. This dashboard only finds and ranks openings.")
    elif st.button("🚀  Apply to approved jobs", type="primary", use_container_width=True):
        run_agent("apply")
    if DEMO:
        if profile_data.get("profile_exists") or st.session_state.get("live_profile_saved"):
            if st.button("Use saved profile in live mode", type="primary", use_container_width=True):
                st.session_state["live_dashboard_url"] = launch_live_profile()
            live_url = st.session_state.get("live_dashboard_url")
            if live_url:
                st.link_button("Open live dashboard", live_url, use_container_width=True)
        else:
            st.caption("Upload a resume in Resume & settings to configure live search.")
    elif settings:
        for platform in ("linkedin", "naukri"):
            if platform not in settings.enabled_platforms:
                continue
            label = ui.PLATFORM_META.get(platform, (platform.title(), ""))[0]
            task_key = f"login_task_{platform}"
            task_id = st.session_state.get(task_key)
            task = None
            if task_id:
                try:
                    task = api_request("GET", f"/agents/{task_id}")
                except APIError as exc:
                    st.warning(str(exc))
            if task and task["status"] == "running":
                st.info(f"Sign in to {label} in the opened browser, then confirm here.")
                if st.button("I finished signing in", key=f"finish_login_{platform}", use_container_width=True):
                    api_request("POST", f"/agents/{task_id}/finish-login")
                    st.rerun()
            elif task_id:
                st.caption(f"Login task: {task['status'] if task else 'unknown'}; see Agent log for details.")
                if st.button(f"Connect {label} again", key=f"connect_again_{platform}"):
                    st.session_state.pop(task_key, None)
                    start_login(platform)
                    st.rerun()
            elif st.button(f"Connect {label}", key=f"connect_{platform}", use_container_width=True):
                start_login(platform)
                st.rerun()
    c1, c2 = st.columns(2)
    if c1.button("🔎 Discover", use_container_width=True, disabled=DEMO or not settings or manual_only):
        run_agent("discover")
    if c2.button("📧 Track", use_container_width=True, disabled=DEMO or not settings or not bool(settings.email.get("enabled", False))):
        run_agent("track")
    c3, c4 = st.columns(2)
    if c3.button("🧪 Dry run", use_container_width=True, disabled=DEMO or not settings or manual_only):
        run_agent("apply", "--dry-run", "--limit", "3")
    if c4.button("♻️ Re-score", use_container_width=True, disabled=DEMO or not settings):
        run_agent("match", "--rescore")
    if st.button("🔄  Refresh data", use_container_width=True):
        st.rerun()

    last_task_id = st.session_state.get("last_agent_task")
    if last_task_id:
        try:
            task = api_request("GET", f"/agents/{last_task_id}")
            task_label = st.session_state.get("last_agent_action", task.get("action", "Agent"))
            if task["status"] == "running":
                st.info(f"{task_label.title()} worker is running. Refresh data to update its status.")
            elif task["status"] == "completed":
                st.success(f"{task_label.title()} worker completed.")
            else:
                st.error(f"{task_label.title()} worker failed (exit code {task.get('exit_code')}). See Agent log.")
        except APIError as exc:
            st.caption(f"Worker status unavailable: {exc}")

    st.markdown('<div class="side-label">Filter</div>', unsafe_allow_html=True)
    platforms = sorted(all_jobs["platform"].unique()) if not all_jobs.empty else []
    labels = {p: ui.PLATFORM_META.get(p, (p.title(), ""))[0] for p in platforms}
    chosen = st.multiselect("Platforms", platforms, default=platforms, format_func=lambda p: labels[p], label_visibility="collapsed")

    st.markdown('<div class="side-label">Agent log</div>', unsafe_allow_html=True)
    with st.expander("Latest output", expanded=False):
        try:
            lines = api_request("GET", "/agent-log")["lines"]
            st.code("\n".join(lines) or "(empty)", language="text")
        except APIError as exc:
            st.caption(str(exc))

jobs = all_jobs[all_jobs["platform"].isin(chosen)] if chosen else all_jobs

# ------------------------------------------------------------------ numbers
counts = jobs["status"].value_counts().to_dict() if not jobs.empty else {}
today_start = utc_naive(datetime.fromisoformat(str(dashboard_data["today_start_utc"])))
week_start = utc_naive(datetime.now(timezone.utc) - timedelta(days=7))
applied_mask = jobs["applied_at"].notna() if not jobs.empty else pd.Series(dtype=bool)
applied_total = int(applied_mask.sum()) if not jobs.empty else 0
applied_today = int((jobs["applied_at"] >= today_start).sum()) if not jobs.empty else 0
applied_week = int((jobs["applied_at"] >= week_start).sum()) if not jobs.empty else 0
found_week = int((jobs["discovered_at"] >= week_start).sum()) if not jobs.empty else 0
responded = int(jobs[applied_mask & jobs["status"].isin(["viewed", "shortlisted", "interview", "offer"])].shape[0]) if applied_total else 0
response_rate = f"{responded / applied_total:.0%}" if applied_total else "—"
daily_goal = int(settings.limits.get("daily_max", 25)) if settings else 25

# ------------------------------------------------------------------ header
name = settings.personal.get("first_name", "") if settings else ""
last_event = dashboard_data.get("last_event")
subtitle = f"Last activity {ui.ago(last_event)}" if last_event else "No activity yet"
if settings:
    subtitle += " · Manual applications" if settings.limits.get("manual_apply_only", False) else f" · {'Review mode on' if settings.review_mode else 'Auto-apply on'}"
st.markdown(ui.hero(f"Welcome back{', ' + name if name else ''} 👋", subtitle, applied_today, daily_goal), unsafe_allow_html=True)

if api_error:
    st.error(api_error)
elif config_error and not DEMO:
    st.warning(f"{config_error}  Agents can't run until the config is set up.", icon="⚙️")
if DEMO and (profile_data.get("profile_exists") or st.session_state.get("live_profile_saved")):
    st.info("Your resume profile is ready. Choose **Use saved profile in live mode** in the sidebar to fetch real openings.")

st.markdown(
    ui.kpi_grid([
        ("Openings found", len(jobs), f"<b>+{found_week}</b> this week", "🔎", "#6366F1"),
        ("To review", counts.get("matched", 0), "waiting for approval", "✅", "#8B5CF6"),
        ("Applied", applied_total, f"<b>+{applied_week}</b> this week", "📨", "#3B82F6"),
        ("Shortlisted", counts.get("shortlisted", 0), f"{counts.get('viewed', 0)} viewed", "⭐", "#10B981"),
        ("Interviews", counts.get("interview", 0), f"{counts.get('offer', 0)} offers", "🎯", "#14B8A6"),
        ("Response rate", response_rate, f"{counts.get('needs_attention', 0)} need attention", "📈", "#F59E0B"),
    ], links=[
        f"?job_tabs={quote(TAB_LABELS[index], safe='')}"
        for index in (8, 2, 4, 5, 6, 7)
    ]),
    unsafe_allow_html=True,
)

tabs = st.tabs(TAB_LABELS, key="job_tabs", bind="query-params")

# ------------------------------------------------------------------ overview
with tabs[0]:
    if jobs.empty:
        st.markdown(ui.empty_state("🛰️", "No jobs yet", "Fill in config/profile.toml, then click Discover in the sidebar."), unsafe_allow_html=True)
    else:
        left, right = st.columns([3, 2], gap="large")
        with left:
            with st.container(border=True):
                st.markdown(ui.section("Applications over time", "last 30 days"), unsafe_allow_html=True)
                since = utc_naive(datetime.now(timezone.utc) - timedelta(days=30))
                applied = jobs[jobs["applied_at"] >= since].copy()
                if applied.empty:
                    st.caption("Nothing applied in the last 30 days.")
                else:
                    applied["day"] = applied["applied_at"].dt.floor("D")
                    per_day = applied.groupby(["day", "platform"]).size().reset_index(name="applications")
                    per_day["Platform"] = per_day["platform"].map(lambda p: ui.PLATFORM_META.get(p, (p, ""))[0])
                    domain = sorted(per_day["Platform"].unique())
                    rng = [next((c for k, (lbl, c) in ui.PLATFORM_META.items() if lbl == d), "#94A3B8") for d in domain]
                    chart = (
                        alt.Chart(per_day)
                        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                        .encode(
                            x=alt.X("day:T", title=None, axis=alt.Axis(format="%d %b", grid=False)),
                            y=alt.Y("sum(applications):Q", title=None),
                            color=alt.Color("Platform:N", scale=alt.Scale(domain=domain, range=rng), legend=alt.Legend(orient="bottom", title=None)),
                            tooltip=["day:T", "Platform:N", "applications:Q"],
                        )
                        .properties(height=260)
                        .configure_view(strokeWidth=0)
                    )
                    st.altair_chart(chart, use_container_width=True)

            with st.container(border=True):
                st.markdown(ui.section("Funnel", "where every job is right now"), unsafe_allow_html=True)
                order = [s for s in STATUSES if counts.get(s)]
                funnel = pd.DataFrame({
                    "status": order,
                    "Status": [ui.STATUS_META[s][0] for s in order],
                    "jobs": [counts[s] for s in order],
                })
                bars = (
                    alt.Chart(funnel)
                    .mark_bar(cornerRadiusTopRight=6, cornerRadiusBottomRight=6, height=18)
                    .encode(
                        y=alt.Y("Status:N", sort=[ui.STATUS_META[s][0] for s in order], title=None, axis=alt.Axis(labelFontWeight="bold")),
                        x=alt.X("jobs:Q", title=None, axis=alt.Axis(grid=False, labels=False, ticks=False, domain=False)),
                        color=alt.Color("status:N", scale=alt.Scale(domain=order, range=[ui.STATUS_CHART_COLOR[s] for s in order]), legend=None),
                        tooltip=["Status:N", "jobs:Q"],
                    )
                )
                text = bars.mark_text(align="left", dx=6, fontWeight="bold", color="#334155").encode(text="jobs:Q")
                st.altair_chart((bars + text).properties(height=max(160, 30 * len(order))).configure_view(strokeWidth=0), use_container_width=True)

        with right:
            with st.container(border=True):
                st.markdown(ui.section("By platform", "all openings"), unsafe_allow_html=True)
                by_platform = jobs.groupby("platform").size().reset_index(name="jobs")
                by_platform["Platform"] = by_platform["platform"].map(lambda p: ui.PLATFORM_META.get(p, (p, ""))[0])
                donut = (
                    alt.Chart(by_platform)
                    .mark_arc(innerRadius=62, cornerRadius=4, padAngle=0.015)
                    .encode(
                        theta="jobs:Q",
                        color=alt.Color(
                            "Platform:N",
                            scale=alt.Scale(
                                domain=list(by_platform["Platform"]),
                                range=[ui.PLATFORM_META.get(p, ("", "#94A3B8"))[1] for p in by_platform["platform"]],
                            ),
                            legend=alt.Legend(orient="right", title=None),
                        ),
                        tooltip=["Platform:N", "jobs:Q"],
                    )
                    .properties(height=230)
                    .configure_view(strokeWidth=0)
                )
                st.altair_chart(donut, use_container_width=True)

            with st.container(border=True):
                st.markdown(ui.section("Recent updates", "from email and agents"), unsafe_allow_html=True)
                ev = pd.DataFrame(dashboard_data.get("recent_events", []))
                if ev.empty:
                    st.caption("No updates yet.")
                else:
                    ev["created_at"] = pd.to_datetime(ev["created_at"], utc=True).dt.tz_convert(None)
                    ev = ev[ev["platform"].isin(chosen)] if chosen else ev
                    st.markdown(ui.timeline(ev.to_dict("records")), unsafe_allow_html=True)

# ------------------------------------------------------------------ pipeline
with tabs[1]:
    st.markdown(ui.section("Application pipeline", "newest first · click a title to open the posting"), unsafe_allow_html=True)
    cols = st.columns(len(BOARD), gap="small")
    for col, status in zip(cols, BOARD, strict=True):
        with col:
            subset = jobs[jobs["status"] == status].sort_values("status_updated_at", ascending=False)
            st.markdown(ui.kanban_column(status, subset.to_dict("records")), unsafe_allow_html=True)

# ------------------------------------------------------------------ matching
with tabs[2]:
    st.markdown(ui.section("Matching queue", "review the strongest matches before applying"), unsafe_allow_html=True)
    queue = jobs[jobs["status"] == "matched"].sort_values("score", ascending=False)
    if queue.empty:
        st.markdown(ui.empty_state("🎉", "You're all caught up", "New matches show up here when review_mode = true."), unsafe_allow_html=True)
    else:
        top = st.columns([2, 2, 3])
        threshold = top[0].slider("Approve everything scoring at least", 0, 100, 75, step=5)
        above = queue[queue["score"] >= threshold]
        top[1].markdown("<div style='height:1.8rem'></div>", unsafe_allow_html=True)
        bulk_label = "Save" if manual_only else "Approve"
        if top[1].button(f"✅ {bulk_label} {len(above)} jobs ≥ {threshold}", type="primary", disabled=above.empty):
            set_many(list(above["id"]), "approved", f"Bulk approved (score ≥ {threshold})")
            st.rerun()
        top[2].markdown(
            f"<div style='height:1.8rem'></div><span class='m'>{len(queue)} jobs waiting · "
            f"average score {queue['score'].mean():.0f}</span>",
            unsafe_allow_html=True,
        )

        show = st.select_slider("Show", options=[10, 25, 50, 100], value=25, key="review_show")
        for _, r in queue.head(show).iterrows():
            card, link_action, actions = st.columns([6, 1.5, 1], vertical_alignment="center")
            card.markdown(ui.job_card(r, show_score=True), unsafe_allow_html=True)
            with link_action:
                open_listing(r, f"open_match_{int(r['id'])}")
            match_action = "Save match" if manual_only else "Approve"
            if actions.button(match_action, key=f"ap{r['id']}", type="primary", use_container_width=True):
                set_status(int(r["id"]), "approved", "Approved in dashboard")
                st.rerun()
            if actions.button("Skip", key=f"sk{r['id']}", use_container_width=True):
                set_status(int(r["id"]), "skipped", "Skipped in dashboard")
                st.rerun()


# ------------------------------------------------------------------ application entry
with tabs[3]:
    if st.session_state.pop("application_saved_notice", False):
        st.success("Application saved. It is now listed under Applied.")
    st.markdown(ui.section("Application entry", "add an application manually or review approved jobs"), unsafe_allow_html=True)
    form, approved_col = st.columns([1, 1], gap="large")
    with form:
        with st.form("manual_application_form", clear_on_submit=False):
            st.markdown("**Enter an application**")
            title = st.text_input("Job title", placeholder="e.g. Python Developer")
            company = st.text_input("Company", placeholder="e.g. Acme Inc.")
            location = st.text_input("Location", placeholder="e.g. Bengaluru / Remote")
            platform_options = sorted(ui.PLATFORM_META)
            platform = st.selectbox("Platform", platform_options, format_func=lambda p: ui.PLATFORM_META[p][0])
            url = st.text_input("Application or posting URL", placeholder="https://...")
            submitted = st.form_submit_button("Add to Applied", type="primary", use_container_width=True)
        if submitted:
            if not title.strip() or not company.strip() or not url.strip():
                st.error("Job title, company, and URL are required.")
            elif not url.strip().lower().startswith(("http://", "https://")):
                st.error("URL must start with http:// or https://.")
            else:
                try:
                    create_manual_application(title.strip(), company.strip(), location.strip(), platform, url.strip())
                except APIError as exc:
                    st.error(f"Could not save the application: {exc}")
                else:
                    st.session_state["application_saved_notice"] = True
                    st.rerun()
    with approved_col:
        approved = jobs[jobs["status"] == "approved"].sort_values("status_updated_at", ascending=False)
        st.markdown(f"**Approved and ready to apply · {len(approved)}**")
        if approved.empty:
            st.caption("Approved jobs will appear here before the next Apply run.")
        else:
            for _, r in approved.head(30).iterrows():
                job_card, open_action, action = st.columns([6, 1.5, 1], vertical_alignment="center")
                job_card.markdown(ui.job_card(r, show_status=False), unsafe_allow_html=True)
                with open_action:
                    open_listing(r, f"open_approved_{int(r['id'])}")
                if manual_only and action.button("I applied", key=f"manual_applied_{r['id']}", type="primary", use_container_width=True):
                    set_status(int(r["id"]), "applied", "Marked applied by user")
                    st.rerun()

# ------------------------------------------------------------------ applied
with tabs[4]:
    st.markdown(ui.section("Applied applications", "every application currently marked Applied"), unsafe_allow_html=True)
    application_table(jobs[jobs["status"] == "applied"].sort_values("applied_at", ascending=False), "applied_editor")

# ------------------------------------------------------------------ shortlisted
with tabs[5]:
    st.markdown(ui.section("Shortlisted applications", "employers who have moved your application forward"), unsafe_allow_html=True)
    application_table(jobs[jobs["status"] == "shortlisted"].sort_values("status_updated_at", ascending=False), "shortlisted_editor")

# ------------------------------------------------------------------ interview / offer
with tabs[6]:
    st.markdown(ui.section("Interview and offer", "the applications that need your closest attention"), unsafe_allow_html=True)
    application_table(jobs[jobs["status"].isin(["interview", "offer"])].sort_values("status_updated_at", ascending=False), "interview_offer_editor")

# ------------------------------------------------------------------ needs attention
with tabs[7]:
    attention = jobs[jobs["status"].isin(["needs_attention", "failed"])]
    if attention.empty:
        st.markdown(ui.empty_state("✨", "Nothing needs you", "The agent stops here when it hits a CAPTCHA, an unknown question or an external site."), unsafe_allow_html=True)
    else:
        st.caption(
            "Open the job, finish it by hand, then click **I applied**. If the same question keeps coming up, "
            "add an [[answers.custom]] rule to the config and click **Retry**."
        )
        notes = last_notes([int(i) for i in attention["id"]])
        for _, r in attention.iterrows():
            card, open_action, actions = st.columns([6, 1.5, 1.8], vertical_alignment="center")
            card.markdown(ui.job_card(r, note=notes.get(int(r["id"]), "")), unsafe_allow_html=True)
            with open_action:
                open_listing(r, f"open_attention_{int(r['id'])}")
            if actions.button("I applied", key=f"done{r['id']}", type="primary", use_container_width=True):
                set_status(int(r["id"]), "applied", "Applied manually")
                st.rerun()
            a, b = actions.columns(2)
            if a.button("↻", key=f"retry{r['id']}", help="Retry", use_container_width=True):
                set_status(int(r["id"]), "approved", "Retry from dashboard")
                st.rerun()
            if b.button("✕", key=f"skip{r['id']}", help="Skip", use_container_width=True):
                set_status(int(r["id"]), "skipped", "Skipped in dashboard")
                st.rerun()

# ------------------------------------------------------------------ explore
with tabs[8]:
    with st.expander("Search job boards", expanded=True):
        role_options = list(settings.preferences.get("roles", [])) if settings else []
        location_options = list(settings.preferences.get("locations", [])) if settings else []
        c_role, c_location = st.columns(2)
        role = c_role.selectbox("Role", role_options, key="portal_search_role") if role_options else c_role.text_input("Role", placeholder="e.g. Python Developer")
        location = c_location.selectbox("Location", location_options, key="portal_search_location") if location_options else c_location.text_input("Location", value="India")
        role = role.strip()
        location = location.strip()
        if role:
            def portal_slug(value: str) -> str:
                return "-".join(part for part in re.split(r"[^a-z0-9]+", value.lower()) if part)

            linkedin_url = "https://www.linkedin.com/jobs/search/?" + urlencode({"keywords": role, "location": location})
            naukri_url = f"https://www.naukri.com/{portal_slug(role)}-jobs"
            if location.lower() == "remote":
                naukri_url += "?wfhType=2"
            elif location:
                naukri_url += f"-in-{portal_slug(location)}"
            indeed_url = "https://in.indeed.com/jobs?" + urlencode({"q": role, "l": location})
            foundit_url = "https://www.foundit.in/srp/results?" + urlencode({"query": role, "locations": location})
            links = [
                ("LinkedIn", linkedin_url),
                ("Naukri", naukri_url),
                ("Indeed", indeed_url),
                ("Foundit", foundit_url),
                ("Instahyre", "https://www.instahyre.com/"),
                ("Cutshort", "https://cutshort.io/search-jobs"),
            ]
            for offset in range(0, len(links), 3):
                cols = st.columns(3)
                for col, (name, url) in zip(cols, links[offset:offset + 3]):
                    col.link_button(name, url, use_container_width=True)
            st.caption("LinkedIn and Naukri can also import listings into this dashboard after you connect your accounts and fetch openings. Indeed and Foundit open prefilled searches; Instahyre uses your profile-matched opportunities; Cutshort opens its job search. These four sites do not currently import listings into the dashboard.")
        else:
            st.caption("Enter a role to open searches on these job boards.")
    with st.expander("Official careers pages for your company list"):
        st.caption("These open the employer's own jobs page. Amazon, Paytm, Zomato and JPMorgan Chase have dedicated feeds; Cisco and Accenture use the configured Workday feed, and HCLTech uses SuccessFactors. The other links are for manual browsing or backup.")
        company_career_pages = [
            ("Amazon", "https://www.amazon.jobs/en/"),
            ("Zepto", "https://www.zepto.com/s/careers"),
            ("Zomato", "https://careers.smartrecruiters.com/Zomato1?oga=true"),
            ("Blinkit", "https://blinkit.com/careers/jobs"),
            ("Flipkart", "https://www.flipkartcareers.com/jobslist"),
            ("Myntra", "https://jobs.myntra.com/home"),
            ("UST", "https://www.ust.com/en/careers"),
            ("Capgemini", "https://jobs.capgemini.com/in-en"),
            ("Cognizant", "https://careers.cognizant.com/india-en/jobs/"),
            ("Wipro", "https://careers.wipro.com/viewalljobs/"),
            ("IBM", "https://www.ibm.com/in-en/careers/search"),
            ("Cisco", "https://careers.cisco.com/global/en/india"),
            ("Honeywell", "https://careers.honeywell.com/en/sites/Honeywell/jobs?location=India&locationLevel=country"),
            ("JPMorgan Chase", "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/jobs"),
            ("TCS", "https://www.tcs.com/careers/india"),
            ("Deloitte", "https://southasiacareers.deloitte.com/"),
            ("Accenture", "https://www.accenture.com/in-en/careers"),
            ("HP", "https://apply.hp.com/"),
            ("HCLTech", "https://careers.hcltech.com/go/India/9553955/"),
            ("PayPal", "https://careers.pypl.com/locations/india/"),
            ("Paytm", "https://jobs.lever.co/paytm"),
            ("BICS Global", "https://www.bicsglobal.com/careers"),
        ]
        for offset in range(0, len(company_career_pages), 3):
            cols = st.columns(3)
            for col, (company, url) in zip(cols, company_career_pages[offset:offset + 3]):
                col.link_button(company, url, use_container_width=True)
    e1, e2, e3 = st.columns([3, 2, 2])
    q = e1.text_input("Search all openings", placeholder="e.g. python, Adobe, Bengaluru", key="all_q")
    status_filter = e2.multiselect("Status", STATUSES, format_func=lambda s: ui.STATUS_META[s][0], key="all_status")
    min_score = e3.slider("Minimum score", 0, 100, 0, step=5, key="all_score")
    view = jobs
    if q:
        hay = view["title"].fillna("") + " " + view["company"].fillna("") + " " + view["location"].fillna("")
        view = view[hay.str.contains(q, case=False, regex=False)]
    if status_filter:
        view = view[view["status"].isin(status_filter)]
    if min_score:
        view = view[view["score"].fillna(0) >= min_score]
    st.caption(f"{len(view)} openings")
    st.dataframe(
        view[["status", "score", "platform", "title", "company", "location", "match_reasons", "discovered_at", "url"]],
        hide_index=True,
        use_container_width=True,
        height=560,
        column_config={
            "status": st.column_config.TextColumn("Status", width="small"),
            "score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f", width="small"),
            "platform": st.column_config.TextColumn("Platform", width="small"),
            "title": st.column_config.TextColumn("Role", width="large"),
            "company": "Company",
            "location": "Location",
            "match_reasons": st.column_config.TextColumn("Why", width="large"),
            "discovered_at": st.column_config.DatetimeColumn("Found", format="DD MMM"),
            "url": st.column_config.LinkColumn("Link", display_text="Open ↗", width="small"),
        },
    )

# ------------------------------------------------------------------ settings
with tabs[9]:
    resume_setup()
    st.divider()
    if not settings:
        st.markdown(ui.empty_state("⚙️", "No config yet", "Run: python -m jobagent init, then edit config/profile.toml."), unsafe_allow_html=True)
    else:
        p, lim = settings.preferences, settings.limits
        s1, s2, s3 = st.columns(3, gap="large")
        with s1, st.container(border=True):
            st.markdown(ui.section("What you're looking for"), unsafe_allow_html=True)
            st.markdown("**Roles**<br>" + "".join(f'<span class="chip">{ui.esc(r)}</span>' for r in p.get("roles", [])), unsafe_allow_html=True)
            st.markdown("**Locations**<br>" + "".join(f'<span class="chip">{ui.esc(r)}</span>' for r in p.get("locations", [])), unsafe_allow_html=True)
            profile_skills = list(dict.fromkeys(p.get("must_have_keywords", []) + p.get("nice_to_have_keywords", [])))
            st.markdown("**Skills to match**<br>" + "".join(f'<span class="chip">{ui.esc(r)}</span>' for r in profile_skills), unsafe_allow_html=True)
            st.markdown(f"**Experience** {ui.esc(p.get('experience_years', '—'))} years · **Min score** {ui.esc(p.get('min_score', 50))}")
        with s2, st.container(border=True):
            if lim.get("manual_apply_only", False):
                st.markdown(ui.section("Application mode"), unsafe_allow_html=True)
                st.metric("Applications", "Manual")
                st.caption("The dashboard finds and ranks openings. Open each listing and submit the application yourself.")
            else:
                st.markdown(ui.section("Safety limits"), unsafe_allow_html=True)
                st.metric("Daily maximum", lim.get("daily_max", 25))
                st.metric("Per platform per day", lim.get("per_platform_daily_max", 10))
                st.caption(f"Wait {lim.get('min_delay_seconds', 25)}–{lim.get('max_delay_seconds', 70)}s between applications · "
                           f"{'Review mode' if settings.review_mode else 'Auto-apply'}")
        with s3, st.container(border=True):
            st.markdown(ui.section("Platforms enabled"), unsafe_allow_html=True)
            st.markdown("<br>".join(ui.platform_chip(x) for x in settings.enabled_platforms), unsafe_allow_html=True)
        st.caption(f"Edit these in `{settings.path}`, then click ♻️ Re-score in the sidebar.")
