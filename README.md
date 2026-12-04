# Job Agent

A Python tool that finds jobs, applies to them for you, and tracks what happens next. It uses no AI models. Matching, form filling and email tracking all run on rules you control in one config file.

## What it does

| Agent | What it does |
|---|---|
| Discovery | Collects openings from LinkedIn, Naukri, Wellfound, Amazon, and company career pages on Greenhouse, Lever (including Paytm), Ashby, Workday (Accenture, Salesforce, Adobe, Dell, Intel) and SuccessFactors (SAP, Wipro, HCLTech, EY) |
| Matcher | Scores each job 0–100 on title, skills, location and experience, and skips bad fits |
| Applier | Fills and submits applications: LinkedIn Easy Apply, the Naukri apply button and chatbot, Wellfound, Greenhouse/Lever/Ashby forms, and the multi-page Workday flow |
| Tracker | Reads your inbox over IMAP and moves each application through Applied → Viewed → Shortlisted → Interview → Offer / Rejected |

The **dashboard** is a React and Tailwind CSS app with separate pages for overview, openings, company openings, application tracking, job sources, and profile settings. Opening and company cards are clickable. The FastAPI backend continues to run the search agents and serve job data.

## Services and resume based manual search

The application runs locally as separate services: Streamlit serves the dashboard, FastAPI provides the backend API, agent commands run as worker processes, and MongoDB stores openings, application history, processed email IDs, and worker task state. The dashboard talks to the backend over HTTP; it does not access the database directly. `python -m jobagent dashboard` starts the API and dashboard together for local use.

In **Profile & preferences**, upload a PDF, DOCX, or TXT resume. The backend extracts skills and likely job titles locally; review the suggestions, set target locations, and select job sources. The default experience target is jobs asking for 0–1 years. Connect LinkedIn or Naukri from **Job sources** by signing in manually in the browser window, then choose **Find new openings**. Indeed and Foundit open role-and-location searches; Instahyre and Cutshort open their job-search pages. The generated profile is manual-application-only: it finds and scores jobs, and you submit each application yourself.

## Setup (on your own computer)

The agents control a real, visible browser that is logged into your accounts, so run this on your laptop, not a server.

```bash
cd job-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium

# Install the JavaScript dashboard dependencies once.
cd frontend
npm install
cd ..

# MongoDB must be running. The default connection is mongodb://127.0.0.1:27017.
# To use another MongoDB server, set MONGODB_URI and optionally MONGODB_DATABASE.

# Existing installs only: migrate the old data/jobagent.db; keeps that file unchanged.
python -m jobagent migrate
python -m jobagent init            # optional: creates config/profile.toml
python -m jobagent dashboard       # starts the API and React dashboard at http://127.0.0.1:8501
```

On Windows PowerShell, set a custom database URI with:

```powershell
$env:MONGODB_URI = "mongodb://127.0.0.1:27017"
$env:MONGODB_DATABASE = "jobagent"
```

The resume setup flow saves a profile before live search. For existing installations, migrate first so the current jobs and status history appear in MongoDB. To see sample data, run `python -m jobagent demo`; it seeds the separate MongoDB database `jobagent_demo`, leaves your live database alone, and disables agent buttons.

Greenhouse, Lever and Ashby don't need a login. Add the company board names to the config. For example, `https://job-boards.greenhouse.io/razorpay` has the token `razorpay`.

Workday sites (Accenture and other MNCs) need a separate candidate account for each company. Add the company's job-list URL under `[platforms.workday] sites`, then run `python -m jobagent login workday`. It opens each site so you can create an account or sign in once. To find which system a company uses, click Apply on one of its jobs and look at the address bar. The config file lists the URL patterns.

For Gmail tracking, turn on 2-step verification, create an [App Password](https://myaccount.google.com/apppasswords), and put it in `JOBAGENT_EMAIL_PASSWORD`. Your password is never written to a file.

## Daily use

```bash
python -m jobagent discover        # find and score new jobs
#  -> approve jobs in the dashboard "Review queue" (when review_mode = true)
python -m jobagent apply --dry-run --limit 3   # fill forms without submitting, to check answers
python -m jobagent apply           # apply to approved jobs, within your daily limits
python -m jobagent track           # update statuses from email
python -m jobagent status          # counts per status

python -m jobagent run --loop-minutes 180      # do all three every 3 hours
python -m jobagent run --auto-apply --loop-minutes 1   # no review, new round 1 minute after the last ends
python -m jobagent match --rescore             # re-score after changing preferences
```

Use `--platform linkedin` (repeatable) to limit a command to certain sites.

To apply fully automatically, double-click `start.bat` (Windows) or run `./start.sh` (Mac/Linux). It runs `run --auto-apply --loop-minutes 1`: matched jobs, including any already in the review queue, are applied to without approval, and `daily_max` / `per_platform_daily_max` still cap the total. Keep the window open while it runs.

## How each job moves

```
discovered → matched (review queue) → approved → applied → viewed → shortlisted → interview → offer
                 ↘ skipped                ↘ needs_attention / failed               ↘ rejected
```

- **matched**: passed your rules and is waiting for you to approve it. Set `review_mode = false` to apply automatically.
- **needs_attention**: the agent stopped instead of guessing. Common causes are a screening question with no rule, a CAPTCHA, or an "apply on company site" link. The dashboard shows why. Apply by hand and click "I applied", or add a rule and click "Retry".

## Teaching it new answers

Questions the agent can't answer are listed in "Needs attention", for example `Unanswered: Do you have a valid driving licence?`. Add a rule to the config:

```toml
[[answers.custom]]
pattern = "driving licen"
answer = "Yes"
```

`pattern` is a case-insensitive regular expression. For dropdowns and radio buttons, the answer is matched to the closest option.

## Safety limits

- `daily_max` and `per_platform_daily_max` cap how many applications are sent each day. `min_delay_seconds` and `max_delay_seconds` set the random wait between applications.
- When a site shows a CAPTCHA or security check, the agent pauses and asks you to complete it in the browser window. It doesn't try to solve CAPTCHAs or hide that it's automated. In `--headless` mode it can't pause, so those jobs go to "Needs attention".
- Your inbox is opened read-only, so emails stay unread.
- **Account risk:** LinkedIn, Naukri, Indeed and Glassdoor don't allow automated applying in their terms and can restrict accounts that do it. Keep limits low (10–15 a day per site) and use review mode.

## Project layout

```
config/profile.example.toml   all settings: profile, preferences, limits, answers, platforms, email
jobagent/
  cli.py                      commands (python -m jobagent ...)
  api.py                      FastAPI backend service
  config.py  db.py  models.py  migration.py
  matching.py                 scoring rules
  answers.py                  screening-question rules and the cover letter template
  browser.py                  Playwright sessions, CAPTCHA pause, generic form filler
  agents/                     discovery, matcher, applier, tracker
  platforms/                  one adapter per site
frontend/                     React, Vite, and Tailwind CSS interface
dashboard/app.py              Legacy Streamlit dashboard
data/                         browser profiles and agent.log (git-ignored)
MongoDB                       jobagent database (jobs, events, email records, service tasks)
```

## Company coverage

New/confirmed direct feeds for this company list:

| Company | Source | Application |
|---|---|---|
| Amazon | Amazon Jobs public search | Apply by hand from the job listing |
| Zomato | SmartRecruiters public postings API | Apply by hand on the Zomato career page |
| JPMorgan Chase | Oracle Candidate Experience job search | Apply by hand on the JPMorgan Chase career page |
| Cisco, Accenture | Workday public job search | Manual-only profile; application is completed by you |
| Paytm | Lever public postings API | Manual-only profile; application is completed by you |

The existing profile also has Workday and SuccessFactors company site entries; each entry can be checked in `config/profile.toml`.

Zepto, Blinkit, Flipkart, Myntra, UST, Capgemini, Cognizant, Wipro, IBM, Honeywell, TCS, Deloitte, HP, HCLTech, PayPal and BICS Global are included in `preferred_companies`. That gives matching jobs a higher score when they are found on LinkedIn or Naukri; it does not make those company career sites direct feeds. LinkedIn and Naukri require you to sign in from the dashboard before discovery can use them. `easy_apply_only = false` also lets LinkedIn discovery include jobs that send you to the employer's application page.

The resume setup offers LinkedIn, Naukri, Amazon, Oracle, SmartRecruiters and Workday. Its default selection includes all six, so direct feeds and both job boards are searched after you save the profile. LinkedIn and Naukri still require your own login. The Explore tab also has one-click links to the official careers pages for every company in your list.

## Adding more sites

Indeed, Foundit, Instahyre and Cutshort open as external searches from Explore; their listings are not imported into the dashboard. Glassdoor, WorkIndia, Y Combinator (Work at a Startup), Hiring.cafe and Himalayas are not built yet. A new automatic feed needs an allowed and stable job-listings interface; add a `Platform` adapter only when one is available.

## When a site changes its layout

Job sites change their HTML often. Each browser adapter keeps its CSS selectors in a `SEL` dict at the top of the file. If discovery finds 0 jobs, or applying always stops at the same step, update those selectors. Run with `-v` to get detailed logs in `data/agent.log`.
