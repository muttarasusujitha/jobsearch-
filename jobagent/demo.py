"""Fills a separate database with realistic sample data so you can see the dashboard
before setting anything up: python -m jobagent demo"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from . import db

COMPANIES = {
    "workday": ["Adobe", "Salesforce", "Accenture", "Dell Technologies", "Intel"],
    "successfactors": ["SAP", "Wipro", "HCLTech", "EY"],
    "amazon": ["Amazon"],
    "linkedin": ["Google", "Microsoft", "Cisco", "Swiggy", "PhonePe", "Flipkart", "Intuit", "Oracle"],
    "naukri": ["Infosys", "TCS", "Capgemini", "Cognizant", "IBM", "Tech Mahindra"],
    "greenhouse": ["Razorpay", "Postman", "Groww"],
    "lever": ["CRED", "Meesho"],
    "wellfound": ["Zepto", "Zomato", "Atlan"],
}
TITLES = [
    "Python Developer", "Backend Developer", "Software Engineer", "Software Engineer II",
    "Software Development Engineer", "Application Developer", "Backend Engineer (Python)",
    "Python Django Developer", "API Engineer", "Platform Engineer",
]
CITIES = ["Bengaluru, Karnataka", "Hyderabad, Telangana", "Remote, India", "Bengaluru (Hybrid)", "Hyderabad (Hybrid)"]
SKILLS = ["django", "fastapi", "sql", "aws", "docker", "rest api", "flask"]
ATTENTION_NOTES = [
    "Unanswered: Do you have a valid passport?",
    "CAPTCHA required",
    "No Easy Apply button (external application)",
    "[My Experience] Unanswered: From (MM/YYYY)",
    "Apply by hand on amazon.jobs",
]
# Final status weights for jobs that were applied to.
OUTCOMES = [("applied", 30), ("viewed", 18), ("shortlisted", 8), ("interview", 5), ("offer", 1), ("rejected", 14)]
PATHS = {
    "applied": ["applied"],
    "viewed": ["applied", "viewed"],
    "shortlisted": ["applied", "viewed", "shortlisted"],
    "interview": ["applied", "viewed", "shortlisted", "interview"],
    "offer": ["applied", "viewed", "shortlisted", "interview", "offer"],
    "rejected": ["applied", "rejected"],
}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _demo_job_url(company: str, title: str, location: str) -> str:
    """Return a useful destination for a sample job instead of a dead placeholder.

    Demo records intentionally do not represent real vacancies.  A live search is
    nevertheless much more helpful than linking every card to example.com.
    """
    query = f"{title} {company} jobs {location}"
    return f"https://www.google.com/search?{urlencode({'q': query})}"


def seed(n: int = 220, rng_seed: int = 7) -> None:
    rnd = random.Random(rng_seed)
    database = db.connect()
    database.jobs.delete_many({})
    database.events.delete_many({})
    database.processed_emails.delete_many({})
    database.counters.delete_many({})
    now = datetime.now(timezone.utc)
    for i in range(n):
        platform = rnd.choices(list(COMPANIES), weights=[5, 3, 2, 6, 4, 2, 1, 2])[0]
        company = rnd.choice(COMPANIES[platform])
        title = rnd.choice(TITLES)
        location = rnd.choice(CITIES)
        found = now - timedelta(days=rnd.uniform(0, 30), hours=rnd.uniform(0, 12))
        hits = rnd.sample(SKILLS, rnd.randint(1, 4))
        score = round(min(100, 45 + len(hits) * 8 + rnd.uniform(0, 20)), 1)
        reasons = f"Title ~ '{title.split(' (')[0]}' ({rnd.randint(70, 100)}%) | Skills: {', '.join(hits)} | Location OK"
        roll = rnd.random()
        if roll < 0.18:
            final, path_ = "matched", ["matched"]
        elif roll < 0.30:
            final, path_ = "skipped", ["skipped"]
        elif roll < 0.36:
            final, path_ = "approved", ["matched", "approved"]
        elif roll < 0.42:
            final, path_ = "needs_attention", ["matched", "approved", "needs_attention"]
        else:
            final = rnd.choices([o for o, _ in OUTCOMES], weights=[w for _, w in OUTCOMES])[0]
            path_ = ["matched", "approved"] + PATHS[final]

        t = found
        events = [("discovered", "", t)]
        applied_at = None
        # Spread the status changes between discovery and now.
        step = (now - found) / (len(path_) + 1)
        for status in path_:
            t = t + step * rnd.uniform(0.4, 1.0)
            note = ""
            if status == "needs_attention":
                note = "Apply by hand on amazon.jobs" if platform == "amazon" else rnd.choice(ATTENTION_NOTES[:4])
            elif status in ("viewed", "shortlisted", "interview", "offer", "rejected"):
                note = f"Email: Update on your application to {company}"
            elif status == "matched":
                note = f"Score {score}"
            if status == "applied":
                applied_at = t
            events.append((status, note, t))
        if final == "matched":
            score = max(score, 55)

        db.insert_job(database, {
            "platform": platform, "external_id": f"demo-{i}",
            "url": _demo_job_url(company, title, location), "apply_url": None,
            "title": title, "company": company, "location": location, "description": "",
            "posted_at": None, "discovered_at": _iso(found), "score": score,
            "match_reasons": reasons, "status": final, "status_updated_at": _iso(events[-1][2]),
            "applied_at": _iso(applied_at) if applied_at else None, "notes": "",
        }, [(status, note, _iso(ts)) for status, note, ts in events])
