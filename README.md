# Multi-MNC Job Tracker – India

Tracks public job listings at 25 major IT, consulting and product companies. It keeps only jobs in
India, classifies experience level and category, detects new, changed and closed postings, runs
every 6 hours, serves a Streamlit dashboard, sends Telegram/email alerts for your watch lists, and
exports to Excel/CSV.

**Ground rules:** we read only official, publicly accessible sources. We respect robots.txt and rate
limits, and we never get around CAPTCHAs, bot challenges, logins or IP restrictions. Companies whose
sites block automated access are listed as *unavailable*, never faked.

## Status

| Phase | What | State |
|---|---|---|
| 1 | Source investigation → [docs/PHASE1_SOURCE_AVAILABILITY.md](docs/PHASE1_SOURCE_AVAILABILITY.md) | ✅ done |
| 2 | Architecture, HTTP client, scraper interface, company registry | ✅ done |
| 3 | Accenture, Wipro, Capgemini, Cognizant scrapers (TCS and Infosys are unavailable) | ✅ done |
| 4 | SQLite database, versioned migrations, job normalization, storage pipeline | ✅ done |
| 5 | India-only filter, experience levels, job categories | ✅ done |
| 6 | New-job detection, change tracking, closed listings, duplicates | ✅ done |
| 7 | Remaining company integrations | ✅ done |
| 8 | Scheduler (every 6 hours) | ✅ done |
| 9 | Streamlit dashboard, watch lists, Excel/CSV exports | ✅ done |
| 10 | Telegram and email notifications | ✅ done |
| 11 | End-to-end and CLI tests, lint, final docs | ✅ done |

Integration status of every company: `python main.py companies`
(19 active, 6 unavailable, none planned or pending).

### Active integrations

India listing sizes are from the Phase 7 probes (2026-12-16). "Live" is the smoke run of the scraper
against the real site.

| Company | Source | India listing | Live | Notes |
|---|---|---|---|---|
| Capgemini | India-site job API | 888 | ✅ full run | No posting date published. |
| Cognizant | Official XML job feed | 374 (of 1,962) | ✅ full run | Worldwide feed, filtered to India. |
| Wipro | SuccessFactors sitemap + job pages | ~5,566 | ✅ sample | First import spread over several runs by the detail budget. |
| Oracle | Oracle Recruiting Cloud, India facet | 465 | ✅ | Detail call per new job. |
| KPMG | Oracle Recruiting Cloud (2 India sites) | 615 | ✅ | Experienced + campus sites. |
| Amazon | amazon.jobs search JSON | 1,987 | ✅ | Full description in the listing (~20 requests per run). |
| Microsoft | Eightfold pcsx API | 195 | ✅ | Host rate-limits: 6 s between requests. |
| IBM | IBM careers search API | 2,898 | ✅ | Job pages answer bots with an empty 202, so **no full description**: the search snippet is kept in `extra`. |
| DXC Technology | m-cloud job API | India share of 1,378 | ✅ | API ignores country filters; India selected by country code. |
| Cisco | Phenom site, `qcountry=India` | 368 | ✅ | Job page per new job for the description. |
| Google | Careers results page (embedded data) | 252 | ✅ | Positional data, checked for shape; no posting date published. |
| EY | SuccessFactors search pages + job pages | 4,311 | ✅ search + job page | First import spread over several runs. |
| Deloitte | South Asia (SuccessFactors) + USI (Avature) | 2,473 + 706 | ✅ search + job page (both) | USI rows saying "Multiple Locations" are kept because the site section is "Deloitte US – India Offices". |
| LTIMindtree | SuccessFactors search (careers.ltm.com) | 2 | ✅ | The portal lists only 41 jobs worldwide; may under-report if India hiring moved elsewhere. |
| Tech Mahindra | CurrentOpportunity.aspx (ASP.NET pages) | — | ✅ | Cards give role, skills, experience range and city only: **no description**, no per-job URL. |
| Genpact, Adobe | Workday job API | 1,692 / 61 (search total) | ✅ API answered | Genpact's host also dropped connections at times. |
| Intel, Accenture | Workday job API | — | ⚠️ Cloudflare challenge | Built and tested on recorded Workday data. A challenged run is recorded as `blocked` and retried next run, never bypassed. |

### Unavailable (documented, not faked)

| Company | Why |
|---|---|
| TCS | Akamai "Access Denied" in Phase 1. robots.txt became reachable in Phase 7, but no permitted job-listing source was found. |
| Infosys | Akamai 403 in Phase 1; now a browser-rendered app with no server-side job data or permitted API. |
| Mphasis | RippleHire serves a JavaScript bot interstitial. |
| PwC | pwc.in returns Akamai 403; PwC's Workday returns a Cloudflare challenge. |
| HCLTech | Job pages publish no location, and the location-aware search API (`/services/`) is disallowed by robots.txt, so India jobs can't be identified. |
| SAP | robots.txt disallows query URLs; the location search renders in the browser only; the sitemap lists no jobs. |

Shared adapters in `companies/adapters/`: Workday, SuccessFactors (sitemap mode and search-page
mode), Oracle Recruiting Cloud, Phenom, Avature, plus parsing helpers.

**First imports:** large sites (Wipro, EY, Deloitte, IBM's listing) are imported over several runs.
`MAX_DETAIL_FETCHES_PER_COMPANY` (1,500) caps job-page downloads per run, and those jobs are marked as
initial import, not as new.

**Network errors:** if robots.txt can't be fetched, nothing is fetched from that site for 15 minutes.
The run log says "robots.txt could not be fetched", not "disallowed".

## Setup

Python 3.11+ is required (developed on 3.14, Windows).

```powershell
py -3 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

```powershell
.venv\Scripts\python main.py init-db
```

Then run one cycle, open the dashboard, and leave the scheduler running:

```powershell
.venv\Scripts\python main.py run-once
```

```powershell
.venv\Scripts\python main.py dashboard
```

```powershell
.venv\Scripts\python main.py schedule
```

The first cycle is slow for large sites (see "First imports" above). Jobs from a company's first
import are marked as initial import: they're searchable but never shown as "new" and never alerted.

## Commands

| Command | What it does |
|---|---|
| `init-db` | Create or upgrade the database (also done automatically by other commands). |
| `companies` | All 25 companies: integration status, enabled, job count, last run. |
| `run-once [-c KEY]… [-n N]` | One full scrape cycle now, then alerts. `-n` caps jobs per company for testing. |
| `schedule [--hours H] [--no-initial-run]` | Run a cycle every `SCRAPE_INTERVAL_HOURS` (6) until stopped. |
| `scheduler-status` | Last cycle, next run, and whether the scheduler process is alive. |
| `scrape [-c KEY]…` | Scrape without the cycle lock, status file or alerts (debugging). |
| `stats` / `report [--hours 24]` | Stored-job summary / new, recently posted, changed and closed jobs. |
| `dashboard [--port 8501] [--address localhost]` | Open the Streamlit dashboard. |
| `export FILE.xlsx\|FILE.csv [filters]` | Export jobs. Filters: `-t TEXT`, `-c KEY`, `--category`, `--experience`, `--city`, `--status`, `--posted-from`, `--new-hours`. |
| `notify [--dry-run] [--test telegram\|email]` | Send pending alerts now, preview them, or send a test message. |
| `enable KEY` / `disable KEY` | Turn a company's scraper on or off (stored jobs are kept). |
| `reclassify` | Re-run the India filter and classifiers on stored jobs after rule changes. |
| `robots URL` | Check whether robots.txt allows a URL. |

To start the scheduler automatically when you log on to Windows (run once in PowerShell, from the
project folder):

```powershell
Register-ScheduledTask -TaskName "MNC Job Tracker" -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Action (New-ScheduledTaskAction -Execute "$PWD\.venv\Scripts\python.exe" -Argument "main.py schedule" -WorkingDirectory "$PWD")
```

## Configuration

Everything comes from environment variables or `.env` (see `.env.example`). Secrets are never
logged or printed.

| Variable | Default | Meaning |
|---|---|---|
| `SCRAPE_INTERVAL_HOURS` | 6 | Time between cycles. |
| `SCRAPE_WORKERS` | 4 | Companies scraped in parallel (each site keeps its own pacing). |
| `DATABASE_URL` | `sqlite:///data/jobs.db` | SQLite database. |
| `DATA_DIR` / `LOG_DIR` | `data/` / `logs/` | Lock and status files / JSON-lines logs. |
| `LOG_LEVEL` | INFO | Console and file log level. |
| `REQUEST_TIMEOUT`, `MIN_REQUEST_INTERVAL`, `MAX_RETRIES`, `BACKOFF_BASE`, `MAX_BACKOFF` | 30, 2.0, 3, 2.0, 60 | HTTP politeness: keep them conservative. |
| `MAX_DETAIL_FETCHES_PER_COMPANY` | 1500 | Job pages fetched per company per run; the rest wait. |
| `CLOSE_AFTER_MISSED_RUNS` / `MAX_CLOSE_FRACTION` | 2 / 0.5 | When a missing job is closed / glitch guard. |
| `USER_AGENT` | identifies the tool | Sent with every request. |
| `TELEGRAM_*`, `SMTP_*`, `EMAIL_*`, `NOTIFY_*` | empty | See "Notifications" below. |

## Testing

```powershell
.venv\Scripts\python -m pytest
```

257 offline tests: recorded pages from every source, the database and migrations, classification,
change detection, scheduling, dashboard pages (Streamlit AppTest), exports, resume reading and matching,
notifications (fake Telegram/SMTP), the CLI, and an end-to-end test of four scheduled cycles. No live website is
contacted. Developer tools:

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
.venv\Scripts\python -m pytest --cov=. --cov-report=term-missing
```

```powershell
.venv\Scripts\python -m ruff check --select F,E9,B .
```

Coverage is 94%. Live sites are checked by hand with `run-once -c KEY -n 5`.

## Known limitations

- **6 companies are unavailable** (table above). They stay listed, with the reason, and are never
  scraped or faked.
- **Intel and Accenture** currently answer with a Cloudflare challenge. Their runs are recorded as
  `blocked` and retried each cycle; they start working if the challenge is lifted.
- **Thin sources:** IBM has no full description (job pages refuse bots); Tech Mahindra publishes
  no description or per-job link; Capgemini and Google publish no posting date. Those fields stay
  empty. Missing experience is shown as "Experience Not Specified", never assumed to be fresher.
- **Remote jobs** are kept only when the listing says candidates in India are eligible.
- **State** is taken from the source, or from the location text when it names exactly one state. It
  is never guessed from the city.
- **Site changes:** scrapers check the shape of what they read and fail loudly (`failed` in the run
  log and on the Companies page) rather than storing wrong data. Fix the adapter and re-run.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| A company shows `blocked` | The site sent a bot challenge or 403. Nothing to do: it's retried next cycle. |
| "robots.txt could not be fetched" | Network or DNS problem. That site is paused for 15 minutes. |
| `run-once` says another cycle is running | A cycle holds `data/scrape.lock`. A stale lock (dead process or over 12 h) is removed automatically. |
| Dashboard says "scheduler not running" | Start it with `python main.py schedule` (or the scheduled task above). |
| No alerts arrive | Run `notify --test telegram` (or `email`) to check settings, then make sure a watch list is active with alerts switched on. Only new jobs alert; initial imports never do. |
| Too many "new" jobs from one company | It was still in its first import; those are marked as initial import once a complete run finishes. |

## Architecture

```
main.py               command-line interface
config/settings.py    every setting, from environment / .env
core/
  http_client.py      robots.txt checks, per-host pacing, timeouts, retry + backoff, block detection
  robots.py           RFC 9309 robots.txt parser
companies/            one module per company, auto-discovered by registry.py
  base_scraper.py     RawJob, BaseScraper, outcomes, integration statuses
  adapters/           Workday, SuccessFactors, Oracle Recruiting, Phenom, Avature, parsing helpers
engine/
  pipeline.py         scrape -> normalize -> classify -> India filter -> dedupe -> save, per company
  job_normalizer.py   canonical cities/states, unique ID, content hash
  india_filter.py, job_classifier.py, enrichment.py   India rules, experience level, category, skills
  change_detector.py, duplicate_detector.py           what changed; probable duplicates
  preferences.py      watch lists and matching
  skills.py, resume.py, resume_match.py   skill vocabulary; reading a resume; ranking jobs against it
database/
  models.py           companies, jobs, job_history, scrape_logs, user_preferences, notification_logs
  migrations/         versioned, idempotent schema upgrades (m0001-m0006)
  repository.py       saving, history, closing, scrape logs
  queries.py, search.py   reports; dashboard/export search
scheduler/            cycle runner (lock, status file, parallel companies, after-cycle hooks); APScheduler service
notifications/        Telegram and SMTP channels; alert planning, dedup and retries
dashboard/            Streamlit app (app.py) and its data layer (data.py)
exports/exporter.py   Excel and CSV
tests/                offline tests and recorded fixtures
```

### How a scrape works

1. `BaseScraper.run(known_jobs=...)` calls the company's `fetch_jobs()`, which yields `RawJob` records exactly
   as the source publishes them. Missing fields stay `None`; nothing is guessed. Jobs that are
   already stored and unchanged are not downloaded again, but their IDs are still reported in
   `listed_job_ids`. `listing_complete` says whether the whole listing was seen, which is
   required before any job can later be marked closed.
2. Every request goes through `HttpClient`:
   - it checks robots.txt first;
   - it waits at least `MIN_REQUEST_INTERVAL` seconds per host, or the site's Crawl-delay if that's longer;
   - it retries timeouts, 5xx and plain 429 responses with exponential backoff, and honours `Retry-After`.
3. An access block (401/403, Cloudflare or Akamai challenge, JavaScript interstitial) is never retried.
   That host is skipped for the rest of the run, and the result is recorded as `blocked`.
4. Every failure becomes a `ScrapeResult` outcome (`success`, `partial`, `blocked`, `failed`, `skipped`),
   so one company failing never stops the others.

### What gets stored

- **Identity:** `job_uid` is `<company>:<job ID>`. When a source has no ID, it's a hash of
  company, normalized title, location and URL.
- **Dates kept apart:** `date_posted` (what the company publishes), `first_discovered_at`,
  `last_checked_at` (last run that saw it listed) and `last_modified_at` (last real change).
- **Description:** the original `description_raw` and a plain-text `description_text`.
- **`job_history`** records changes per field:
  - `created`;
  - `updated` (a published value changed, which bumps `last_modified_at`);
  - `filled` (a value we didn't have arrived, e.g. details downloaded later);
  - `reopened`.
- **Listing-only records:** data that came only from a listing (a detail download was blocked)
  never erases details already stored.
- **Re-downloads:** jobs are not downloaded again while unchanged. The scraper receives the known
  IDs, and those jobs still refresh `last_checked_at`.
- **`scrape_logs`:** one row per company per run, holding the outcome, counts, requests and message.
  Each company row also keeps `last_outcome` and `consecutive_failures` for health tracking.

### Dashboard and exports (`dashboard/`, `exports/exporter.py`, `database/search.py`, `engine/preferences.py`)

`python main.py dashboard` opens http://localhost:8501. It listens on this computer only; pass
`--address 0.0.0.0` to share it on your network. Times are shown in IST.

| Page | What it does |
|---|---|
| Overview | Active, new (24 h), changed and closed counts; source health; charts by company, experience, city and category; last and next scrape cycle. |
| Search | Text search (every word must appear in the title, skills or description) plus filters: company, category, experience, city, posted within, status. Click a row for the full description, skills and change history. Downloads the results as Excel/CSV. |
| Jobs for my resume | Upload a resume (PDF, Word or text) to rank open jobs by match. See below. |
| New jobs | Jobs first seen in the last 6 h to 30 days. Initial imports and probable duplicates are excluded by default. |
| Changes & closed | Real changes to published values, filterable by kind (location, experience, …), and closed listings. |
| My watch lists | Saved keywords, skills, categories, cities, companies and experience levels, with the jobs that match, alert switches, channel status and the recent alert log. |
| Companies | All 25 companies with integration status and the reason when unavailable. Enable or disable scraping per company, and see recent scrape runs. |
| Export | Pick filters, then download Excel or CSV. |

**Jobs for my resume** (`engine/resume.py`, `engine/resume_match.py`, `engine/skills.py`):
- **Privacy:** the resume is read in memory on this computer. It is never saved, logged or sent
  anywhere, and is forgotten when the tab closes.
- **What it reads:**
  - skills, from a vocabulary of about 200 technologies and business skills shared with job matching;
  - years of experience: a stated total ("6+ years of experience"), otherwise the dates in the
    experience section, with education dates skipped and overlapping jobs counted once;
  - past job titles and cities.
- **Check and correct:** everything found is shown so you can fix it before matching. Experience
  left blank is ignored, never assumed.
- **Match score** = 60% skills + 25% experience fit + 15% similarity to your past titles.
  - At least 3 shared skills are needed for full skill marks.
  - Broad skills such as "Communication" count a third.
  - A company's own platform (AWS at Amazon, Azure at Microsoft) counts only when the job title names
    it, because it appears in all of that company's descriptions.
  - Jobs that share only broad skills aren't shown.
- **Alerts:** "Get alerts for jobs like these" saves a watch list from your key skills and experience
  range.
- **Limits:** scanned resumes (image-only PDFs) can't be read. Matching is by skills and keywords, not
  meaning. Jobs without a published description (Tech Mahindra; IBM has only a snippet) match on title
  alone.

**Watch-list matching:**
- Each criterion that is set must match. Keywords and skills are pooled: any one is enough.
- Terms match as whole words or phrases, case-insensitive. "Java" doesn't match "JavaScript", and
  "C++" works.
- The city "Remote" matches remote jobs that are open to candidates in India.

**Exports:**
- **Excel:** a "Jobs" sheet with a bold frozen header, filters and clickable apply links. An "Export
  info" sheet records the filters and export time.
- **CSV:** UTF-8 with a BOM, so Excel opens it correctly.
- **Missing values:** empty cells mean the company didn't publish that value; nothing is filled in.
- **Times:** stored and exported in UTC (the column headers say so).

### Notifications (`notifications/`)

Alerts are sent after every scrape cycle (`run-once` and `schedule`) for new jobs matching a watch
list whose Telegram or email switch is on. Set watch lists up on the dashboard's "My watch lists" page.

**What gets sent:**
- Only genuinely new jobs. Jobs from a company's initial import and probable duplicates never alert.
- Each job is sent once per channel. A job that matches several watch lists appears once, naming all
  of them and the matching terms.
- One digest per channel per cycle, with up to 100 jobs; any extra jobs go out after the next cycle.
  Telegram digests are split into messages under its 4,096-character limit.
- Missing values are stated, for example "Experience Not Specified" or "Posting date not published".

**Delivery and retries:**
- A failed delivery is recorded with its error and retried on later cycles, up to
  `NOTIFY_MAX_ATTEMPTS` (3), for jobs first seen within `NOTIFY_RETRY_HOURS` (72).
- Telegram flood-control replies (429) are waited out.
- A channel without credentials is skipped and nothing is recorded, so its jobs still go out if you
  configure it within the retry window.

**Credentials:** read only from environment variables (`.env`). They never appear in logs, stored
errors or printed settings.

| Channel | Variables |
|---|---|
| Telegram | `TELEGRAM_BOT_TOKEN` (from @BotFather), `TELEGRAM_CHAT_ID` (your chat with the bot) |
| Email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` (`starttls`, `ssl` or `none`), `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`, `EMAIL_TO` (comma-separated) |

For Gmail, use `smtp.gmail.com`, port 587, `starttls` and an app password (not your account password).

**Commands:**
- `python main.py notify --test telegram` (or `email`) sends a test message.
- `python main.py notify --dry-run` shows what would be sent.
- `python main.py notify` sends pending alerts now.

The dashboard's watch-list page shows which channels are configured and the recent alert log.

### Scheduling (`scheduler/runner.py`, `scheduler/service.py`)

- **`run-once`** runs one full cycle: every enabled company with an active integration.
- **`schedule`** keeps running and starts a cycle every `SCRAPE_INTERVAL_HOURS` (6). The first cycle runs
  immediately unless you pass `--no-initial-run`. Ctrl+C stops it after the running cycle.
- **Parallel companies:** `SCRAPE_WORKERS` (4) companies run at once, each with its own HTTP client.
  Companies are on different sites, so per-site pacing (2 s, 6 s for Microsoft, 8 s for Workday) is
  unchanged. Run sequentially, the first imports of the big sites would take longer than 6 hours.
- **Never overlapping:**
  - Inside the scheduler, a cycle never starts while one is running (`max_instances=1`).
  - Across processes, `data/scrape.lock` stops a second cycle (e.g. `run-once` while the scheduler
    is busy).
  - A lock left by a crashed process is taken over once that process is gone, or after 12 hours.
- **After sleep:** if the computer slept through due runs, one catch-up cycle runs, not one per missed
  slot.
- **Status:** `data/scheduler_status.json` holds the last cycle's results and the next planned run.
  `scheduler-status` shows them, including whether the scheduler process is still alive.
- **One failure doesn't stop the rest:** every outcome is in `scrape_logs`.
- **Hooks:** callbacks registered after a cycle receive its summary. The notifier is registered here, so
  alerts go out after every cycle.

**Running it on Windows, two options:**
1. Keep `python main.py schedule` running in a terminal.
2. Let Windows Task Scheduler start `run-once` every 6 hours, even after a restart. Register it once
   from the project folder:

```powershell
$action = New-ScheduledTaskAction -Execute "$PWD\.venv\Scripts\python.exe" -Argument "main.py run-once" -WorkingDirectory "$PWD"; $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 6); Register-ScheduledTask -TaskName "MNC Job Tracker" -Action $action -Trigger $trigger -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew)
```

Live check (2026-12-16):
- A cycle of Cognizant, Capgemini, DXC, Google and Amazon ran in parallel in 1.4 minutes, all successful.
- 19 new jobs; DXC, Google and Amazon were first imports, so their jobs are marked initial import.
- Amazon posts many openings with identical text. 286 of them were flagged as probable duplicates.
  They are kept but don't count as separate new jobs.

### New-job detection and change tracking (`engine/change_detector.py`, `engine/duplicate_detector.py`, `database/queries.py`)

- **New jobs:** a job ID we have never stored.
  - Jobs found during a company's *initial import* get `baseline = true`, so a first run, or a large
    site spread over several runs, doesn't count as thousands of "new" postings.
  - The import counts as finished after the first fully successful run that saw the complete listing.
  - `queries.new_jobs()` leaves out baseline jobs and probable duplicates.
- **Recently posted:** `date_posted` (as published by the company) within N days. Some sources
  (Capgemini) publish no posting date.
- **Changes:** every changed field is written to `job_history`.
  - `updated` means the company changed a published value. It bumps `last_modified_at`.
  - `filled` means a value we lacked arrived.
  - Changes are grouped into kinds: description, location, experience, title, deadline, other.
    `queries.changed_jobs(since, kinds=[...])` filters by kind.
- **Closed listings, only where we can verify them:**
  - Only runs that saw the source's *complete* listing count.
  - A job missing from `CLOSE_AFTER_MISSED_RUNS` (default 2) consecutive complete listings is closed.
  - If one run would close more than `MAX_CLOSE_FRACTION` (50%) of a company's jobs, nothing is closed
    and the run log says why (source glitch guard).
  - A closed job that shows up again is reopened.
- **Duplicates:**
  - The same job twice in one run is stored once, keeping the most complete copy.
  - A different job ID with the same title, place and identical description is flagged with
    `duplicate_of_id` (repost) but kept.
  - Same title and city with different text (bulk hiring) is not a duplicate.
- **Dates:** `date_posted` (company), `first_discovered_at`, `last_checked_at`, `last_modified_at`,
  `closed_at`.

### India filter and classification (`engine/india_filter.py`, `engine/job_classifier.py`)

**India filter.** Each decision is stored in `jobs.india_reason`.
- **Include:** the location or country says India.
- **Exclude:** the source states another country, even if a city name matches
  (e.g. "Hyderabad, Pakistan").
- **No country given:** an Indian city or state in the location is enough.
- **Remote roles:** kept only when the description explicitly says candidates in India are eligible.

**Experience levels:** Fresher / Entry Level, 0-2, 2-4, 4-6, 6-10, 10+ Years, Experience Not Specified.
- **Order of sources:** the company's structured min/max years first. Then years in the title
  ("6 to 9yrs"). Then experience phrases in the description ("3-5 years of experience",
  "Experience : 5+ to 13 Years", a line reading just "6–9 Years").
- **Ignored:** figures about the company itself ("60 years of heritage").
- **Fresher / Entry Level:** needs explicit wording (fresher, graduate trainee, intern, entry-level, new grad)
  or a structured source flag. An unstated requirement is "Experience Not Specified", never fresher.
  "0-2 years" is the 0-2 band, not fresher.
- **Bands** go by the minimum years required.
- **Stored years:** years read from text are kept in min/max with `experience_source = "description"`.

**Categories:** keyword rules on the title (falling back to skills) for the 21 categories in the spec.
- `job_category` is the primary match and `job_categories` lists all matches.
- Non-IT roles (finance, operations) are left uncategorized.
- Add categories in `CATEGORY_RULES`.

**After a rule change:** run `python main.py reclassify`. It re-applies everything to stored jobs and deletes any
that turn out not to be in India.

Live result on 1,282 stored India jobs:
- **Experience:** 641 had a stated requirement; 641 are "Not Specified", mostly Capgemini and
  Cognizant postings with no years in the text.
- **Categories:** 601 matched a category; the other 681 are mostly non-IT roles.

### Adding a company

Create `companies/<name>.py` with a `BaseScraper` subclass that sets `key`, `name`, `category`,
`careers_url`, `platform`, `source_url` and implements `fetch_jobs()`. The registry picks it up
automatically. Companies without a working source subclass `StatusOnlyScraper` and set
`status` and `status_reason`.
