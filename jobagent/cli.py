"""Command line entry point: python -m jobagent <command>"""

from __future__ import annotations

import argparse
import logging
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from . import db
from .config import DATA_DIR, DEFAULT_CONFIG, EXAMPLE_CONFIG, ROOT, ConfigError, load_settings


def _setup_logging(verbose: bool) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(), logging.FileHandler(DATA_DIR / "agent.log", encoding="utf-8")],
    )


def cmd_init(args: argparse.Namespace) -> None:
    if DEFAULT_CONFIG.exists() and not args.force:
        print(f"{DEFAULT_CONFIG} already exists (use --force to overwrite).")
        return
    shutil.copy(EXAMPLE_CONFIG, DEFAULT_CONFIG)
    print(f"Created {DEFAULT_CONFIG}. Edit it, put your resume next to it, then log in to each site:")
    print("  python -m jobagent login linkedin")


def cmd_login(args: argparse.Namespace) -> None:
    from .browser import BrowserSession
    from .platforms import PLATFORMS

    settings = load_settings(args.config)
    cls = PLATFORMS[args.platform]
    adapter = cls(settings)
    urls = adapter.login_urls()
    if not urls:
        print(f"{args.platform} doesn't need a login.")
        return
    connections = db.connect().connections
    site_results = []
    try:
        with BrowserSession(adapter.profile, headless=False) as session:
            if session.context is None:
                raise RuntimeError("Browser context did not start")
            pages = []
            for index, url in enumerate(urls):
                page = session.new_page() if index == 0 else session.context.new_page()
                page.goto(url)
                pages.append((url, page))
            input(f"Sign in to each of the {len(pages)} open site tab(s), then press Enter here... ")
            for url, page in pages:
                # Revisit the intended company before checking: a Google account
                # page or another tenant must not count as this site's login.
                page.goto(url)
                verified = adapter.is_logged_in(page)
                site_results.append({"url": url, "connected": verified, "checked_at": db.now_iso()})
                print(f"{url}: {'verified' if verified else 'sign-in not confirmed'}")
            ok = all(site["connected"] for site in site_results)
        if not ok:
            message = f"Sign-in to {args.platform} could not be confirmed. Check the browser window and try again."
            connections.update_one({"platform": args.platform}, {"$set": {
                "platform": args.platform, "connected": False, "error": message, "updated_at": db.now_iso(),
                "sites": site_results, "verified_at": None,
            }}, upsert=True)
            print(message)
            raise SystemExit(1)
        connections.update_one({"platform": args.platform}, {"$set": {
            "platform": args.platform, "connected": True, "verified_at": db.now_iso(), "error": "",
            "sites": site_results,
        }}, upsert=True)
        print(f"{args.platform} sign-in confirmed. Session saved.")
    except SystemExit:
        raise
    except Exception as exc:
        connections.update_one({"platform": args.platform}, {"$set": {
            "platform": args.platform, "connected": False, "error": str(exc), "updated_at": db.now_iso(),
            "sites": site_results, "verified_at": None,
        }}, upsert=True)
        raise


def cmd_discover(args: argparse.Namespace) -> None:
    from .agents import run_discovery

    print(run_discovery(load_settings(args.config), args.platform, headless=args.headless))


def cmd_match(args: argparse.Namespace) -> None:
    from .agents import match_pending, rescore_all

    settings = load_settings(args.config)
    conn = db.connect()
    print(rescore_all(conn, settings) if args.rescore else match_pending(conn, settings))


def cmd_apply(args: argparse.Namespace) -> None:
    from .agents import run_applications

    settings = load_settings(args.config)
    print(run_applications(settings, args.platform, headless=args.headless, dry_run=args.dry_run, limit=args.limit))


def cmd_track(args: argparse.Namespace) -> None:
    from .agents import run_tracker

    print(run_tracker(load_settings(args.config)))


def cmd_run(args: argparse.Namespace) -> None:
    from .agents import run_applications, run_discovery, run_tracker

    log = logging.getLogger("jobagent")
    while True:
        settings = load_settings(args.config)  # re-read so config edits apply without restarting
        if args.auto_apply:
            # Same as review_mode = false: matched jobs are applied to without waiting for approval.
            settings.raw.setdefault("limits", {})["review_mode"] = False
            # Also release jobs already waiting in the review queue.
            conn = db.connect()
            for row in db.jobs_with_status(conn, "matched"):
                db.set_status(conn, row["id"], "approved", "Auto-approved (--auto-apply)")
        apply_step = ("apply", run_applications, dict(platforms=args.platform, headless=args.headless, dry_run=args.dry_run))
        steps = [
            # Apply to jobs already approved first, so a slow discovery round doesn't hold them back.
            apply_step,
            ("discover", run_discovery, dict(platforms=args.platform, headless=args.headless)),
            apply_step,
            ("track", run_tracker, {}),
        ]
        for step, fn, kwargs in steps:
            try:
                log.info("== %s: %s", step, fn(settings, **kwargs))
            except Exception as exc:
                log.error("== %s failed: %s", step, exc)
        if not args.loop_minutes:
            break
        log.info("Sleeping %d minutes...", args.loop_minutes)
        time.sleep(args.loop_minutes * 60)


def cmd_status(args: argparse.Namespace) -> None:
    conn = db.connect()
    for status, n in db.status_counts(conn).items():
        print(f"{status:16} {n}")


def cmd_migrate(args: argparse.Namespace) -> None:
    from .migration import migrate_sqlite

    source = Path(args.source) if args.source else DATA_DIR / "jobagent.db"
    try:
        result = migrate_sqlite(source, db.connect())
    except (FileNotFoundError, RuntimeError) as exc:
        sys.exit(f"Migration failed: {exc}")
    action = "Already migrated" if result["already_migrated"] else "Migrated"
    print(f"{action} {result['jobs']} jobs, {result['events']} events, and {result['processed_emails']} processed emails from {source}.")
    print("The original SQLite database was kept unchanged.")


def _streamlit(env: dict[str, str] | None = None) -> None:
    # Run from the project folder so .streamlit/config.toml (the theme) is picked up.
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", str(ROOT / "dashboard" / "app.py")],
        cwd=ROOT, env=env, check=False,
    )


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _port_available(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _wait_for_api(url: str, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Backend API stopped before becoming ready. Check MongoDB and agent.log.")
        try:
            with urlopen(f"{url}/api/v1/health", timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("Backend API did not become ready. Check that MongoDB is running.")


def _run_dashboard_stack(env: dict[str, str], dashboard_port: int | None = None) -> None:
    """Run the HTTP API and React frontend as separate local services."""
    api_port = _free_port()
    api_url = f"http://127.0.0.1:{api_port}"
    front_port = dashboard_port or 8501
    if not _port_available(front_port):
        if dashboard_port:
            raise RuntimeError(f"Dashboard port {front_port} is already in use.")
        front_port = _free_port()
    frontend_origin = f"http://127.0.0.1:{front_port}"
    env = dict(
        env, JOBAGENT_API_URL=api_url, VITE_API_URL=api_url,
        VITE_DEMO="1" if env.get("JOBAGENT_DEMO") == "1" else "0",
        JOBAGENT_FRONTEND_ORIGINS=f"{frontend_origin},http://localhost:{front_port}",
    )
    env.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
    api_process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "jobagent.api:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=ROOT, env=env,
    )
    try:
        _wait_for_api(api_url, api_process)
        print(f"Backend API: {api_url} · Database: MongoDB/{env.get('MONGODB_DATABASE', 'jobagent')}")
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm:
            raise RuntimeError("Node.js and npm are required for the React dashboard. Install Node.js, then run `npm install` in frontend/.")
        print(f"Dashboard: {frontend_origin}")
        if sys.platform == "win32":
            command = ["cmd", "/c", npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(front_port)]
        else:
            command = [npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(front_port)]
        subprocess.run(command, cwd=ROOT / "frontend", env=env, check=False)
    finally:
        api_process.terminate()
        try:
            api_process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            api_process.kill()


def cmd_dashboard(args: argparse.Namespace) -> None:
    import os

    _run_dashboard_stack(dict(os.environ), args.port)


def cmd_demo(args: argparse.Namespace) -> None:
    import os

    from .demo import seed

    demo_dir = ROOT / "data-demo"
    db.configure(database_name="jobagent_demo")
    seed()
    print(f"Sample data written to MongoDB/jobagent_demo. Your real database is untouched.")
    env = dict(os.environ, JOBAGENT_DATA_DIR=str(demo_dir), JOBAGENT_DEMO="1",
               JOBAGENT_CONFIG=str(EXAMPLE_CONFIG), MONGODB_DATABASE="jobagent_demo")
    _run_dashboard_stack(env, args.port)


def cmd_api(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("jobagent.api:app", host=args.host, port=args.port, reload=args.reload)


def build_parser() -> argparse.ArgumentParser:
    from .platforms import PLATFORMS

    p = argparse.ArgumentParser(prog="jobagent", description="Rule-based job application agent")
    p.add_argument("--config", help=f"Config file (default: {DEFAULT_CONFIG})")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="Create config/profile.toml from the example")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("login", help="Open a browser to log in to a site once")
    s.add_argument("platform", choices=sorted(PLATFORMS))
    s.set_defaults(func=cmd_login)

    def add_common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--platform", action="append", choices=sorted(PLATFORMS), help="Limit to this platform (repeatable)")
        sp.add_argument("--headless", action="store_true", help="Hide the browser (CAPTCHAs can't be handled)")

    s = sub.add_parser("discover", help="Find new jobs and score them")
    add_common(s)
    s.set_defaults(func=cmd_discover)

    s = sub.add_parser("match", help="Score discovered jobs")
    s.add_argument("--rescore", action="store_true", help="Re-score matched and skipped jobs after editing preferences")
    s.set_defaults(func=cmd_match)

    s = sub.add_parser("apply", help="Apply to approved jobs")
    add_common(s)
    s.add_argument("--dry-run", action="store_true", help="Fill forms but don't submit")
    s.add_argument("--limit", type=int, help="Max applications this run")
    s.set_defaults(func=cmd_apply)

    s = sub.add_parser("track", help="Read your inbox and update statuses")
    s.set_defaults(func=cmd_track)

    s = sub.add_parser("run", help="Discover, apply and track in one go")
    add_common(s)
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--loop-minutes", type=int, default=0, help="Repeat every N minutes")
    s.add_argument("--auto-apply", action="store_true", help="Apply to matched jobs without review (overrides review_mode)")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("status", help="Show counts per status")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("migrate", help="Import the old SQLite database into MongoDB")
    s.add_argument("--source", help="SQLite file (default: data/jobagent.db)")
    s.set_defaults(func=cmd_migrate)

    s = sub.add_parser("dashboard", help="Run the backend API and web dashboard services")
    s.add_argument("--port", type=int, default=None, help="Streamlit port (default: 8501)")
    s.set_defaults(func=cmd_dashboard)

    s = sub.add_parser("demo", help="Open the dashboard with sample data (doesn't touch your real data)")
    s.add_argument("--port", type=int, default=None, help="Streamlit port (default: 8501)")
    s.set_defaults(func=cmd_demo)

    s = sub.add_parser("api", help="Run only the MongoDB-backed HTTP API service")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=cmd_api)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    try:
        args.func(args)
    except ConfigError as exc:
        sys.exit(f"Config error: {exc}")
    except KeyboardInterrupt:
        sys.exit("Stopped.")
