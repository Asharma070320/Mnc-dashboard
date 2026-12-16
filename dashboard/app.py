"""Streamlit dashboard. Start it with:  python main.py dashboard   (or: streamlit run dashboard/app.py)

Pages: Overview · Search · New jobs · Changes & closed · My watch lists · Companies · Export.
Times are shown in IST. The dashboard only reads and edits the database; scraping runs in the
scheduler (`python main.py schedule`) or on demand (`python main.py run-once`).
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from dashboard import data  # noqa: E402
from database.search import SORTS, JobFilters, JobRow  # noqa: E402
from engine.change_detector import CHANGE_KINDS  # noqa: E402
from engine.preferences import (  # noqa: E402
    Preference, delete_preference, list_preferences, matches, matching_terms, save_preference,
)
from engine.job_classifier import EXPERIENCE_LEVELS  # noqa: E402
from engine.skills import GENERIC_SKILLS  # noqa: E402
from exports.exporter import to_csv_bytes, to_excel_bytes  # noqa: E402

MAX_TABLE_ROWS = 2000

st.set_page_config(page_title="MNC Job Tracker – India", page_icon="💼", layout="wide")


@st.cache_resource
def get_db():
    return data.open_db()


DB = get_db()


# --- shared widgets -----------------------------------------------------------------


def jobs_table(rows: list[JobRow], key: str, height: int = 520) -> JobRow | None:
    """Show jobs as a table; returns the row the user selected (if any)."""
    if not rows:
        st.info("No jobs match.")
        return None
    shown = rows[:MAX_TABLE_ROWS]
    if len(rows) > MAX_TABLE_ROWS:
        st.caption(f"Showing the first {MAX_TABLE_ROWS:,} of {len(rows):,} jobs. Narrow the filters or export them all.")
    frame = pd.DataFrame([{
        "Company": r.company,
        "Job Title": r.title,
        "City": r.city or (r.location or "")[:40],
        "Experience": r.experience_level,
        "Years": r.experience_required,
        "Category": r.job_category or "",
        "Posted": r.date_posted,
        "Found": r.first_discovered_at.astimezone(data.IST).date() if r.first_discovered_at else None,
        "Status": r.status + (" · initial import" if r.baseline else "") + (" · duplicate?" if r.duplicate_of_id else ""),
        "Apply": r.apply_url,
    } for r in shown])
    event = st.dataframe(
        frame, hide_index=True, use_container_width=True, height=height, key=key,
        on_select="rerun", selection_mode="single-row",
        column_config={
            "Apply": st.column_config.LinkColumn("Apply", display_text="open ↗"),
            "Posted": st.column_config.DateColumn("Posted", format="DD MMM YYYY"),
            "Found": st.column_config.DateColumn("Found", format="DD MMM YYYY"),
        },
    )
    selected = getattr(getattr(event, "selection", None), "rows", None) or []
    return shown[selected[0]] if selected else None


def job_details(row: JobRow | None) -> None:
    if row is None:
        st.caption("Select a row to see the job's details and change history.")
        return
    st.subheader(row.title)
    st.markdown(f"**{row.company}** · {row.location or '—'} · job ID `{row.source_job_id or '—'}`")
    cols = st.columns(4)
    cols[0].metric("Experience", row.experience_level or "—", row.experience_required or None, delta_color="off")
    cols[1].metric("Category", row.job_category or "—")
    cols[2].metric("Posted", row.date_posted.strftime("%d %b %Y") if row.date_posted else "not published")
    cols[3].metric("First found", data.ist(row.first_discovered_at, "%d %b %Y"))
    if row.apply_url:
        st.link_button("Open the job on the company site ↗", row.apply_url)
    if row.required_skills or row.preferred_skills:
        st.markdown("**Skills:** " + ", ".join(row.required_skills + row.preferred_skills))
    facts = {"Education": row.education, "Employment type": row.employment_type,
             "Application deadline": row.application_deadline, "Remote": {True: "yes"}.get(row.is_remote),
             "Other categories": ", ".join(c for c in row.job_categories if c != row.job_category)}
    st.markdown("  \n".join(f"**{k}:** {v}" for k, v in facts.items() if v))
    if not row.detail_complete:
        st.warning("Only listing data so far: the full job page is downloaded on a later run.")
    with st.expander("Description", expanded=False):
        st.text(row.description_text or "The company's listing has no description for this job.")
    with st.expander("Change history"):
        history = data.job_history(DB, row.id)
        st.dataframe(pd.DataFrame(history), hide_index=True, use_container_width=True)


def filter_form(prefix: str, defaults: JobFilters | None = None) -> JobFilters:
    opts = data.options(DB)
    names = opts["company_names"]
    d = defaults or JobFilters()
    text = st.text_input("Search title, skills and description", d.text, key=f"{prefix}_text",
                         placeholder="e.g. python django   (all words must appear)")
    c1, c2, c3 = st.columns(3)
    companies = c1.multiselect("Companies", opts["companies"], default=list(d.companies),
                               format_func=lambda k: names.get(k, k), key=f"{prefix}_co")
    categories = c2.multiselect("Categories", opts["categories"], default=list(d.categories), key=f"{prefix}_cat")
    levels = c3.multiselect("Experience", opts["experience_levels"], default=list(d.experience_levels),
                            key=f"{prefix}_exp")
    c4, c5, c6, c7 = st.columns(4)
    cities = c4.multiselect("Cities", opts["cities"], default=list(d.cities), key=f"{prefix}_city")
    posted_days = c5.selectbox("Posted within", ["any time", 1, 3, 7, 14, 30, 90], key=f"{prefix}_posted",
                               format_func=lambda v: v if isinstance(v, str) else f"{v} days",
                               help="Uses the posting date the company publishes; jobs without one are hidden when set.")
    status = c6.selectbox("Status", ["active", "closed", "all"], key=f"{prefix}_status")
    sort = c7.selectbox("Sort by", list(SORTS), key=f"{prefix}_sort")
    hide_dupes = st.checkbox("Hide probable duplicates (same title, place and description)", value=True,
                             key=f"{prefix}_dupes")
    return JobFilters(
        text=text, companies=companies, categories=categories, experience_levels=levels, cities=cities,
        status=status, sort=sort, include_duplicates=not hide_dupes,
        posted_from=None if isinstance(posted_days, str) else date.today() - timedelta(days=posted_days),
    )


def download_buttons(rows: list[JobRow], filters: JobFilters | None, stem: str) -> None:
    stamp = datetime.now(data.IST).strftime("%Y%m%d_%H%M")
    c1, c2, _ = st.columns([1, 1, 4])
    c1.download_button("⬇ Excel", to_excel_bytes(rows, filters), f"{stem}_{stamp}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       disabled=not rows, key=f"{stem}_xlsx")
    c2.download_button("⬇ CSV", to_csv_bytes(rows), f"{stem}_{stamp}.csv", "text/csv",
                       disabled=not rows, key=f"{stem}_csv")


def bars(counts: dict, keep_order: bool = False) -> None:
    frame = pd.DataFrame({"label": list(counts), "jobs": list(counts.values())})
    st.bar_chart(frame, x="label", y="jobs", horizontal=True, x_label="jobs", y_label="",
                 sort=False if keep_order else "-jobs", height=max(220, 26 * len(frame)))


# --- pages --------------------------------------------------------------------------


def page_overview() -> None:
    st.title("India job openings at 25 MNCs")
    status = data.scheduler_status()
    last = status.get("last_cycle") or {}
    stats = data.overview(DB)
    cols = st.columns(5)
    cols[0].metric("Active jobs", f"{stats['total']:,}")
    cols[1].metric("New in 24 h", stats["new_24h"], help="First seen in the last 24 hours, excluding initial imports and probable duplicates.")
    cols[2].metric("Changed in 24 h", stats["changed_24h"])
    cols[3].metric("Closed in 7 days", stats["closed_7d"])
    cols[4].metric("Sources healthy", f"{stats['healthy']} / {stats['active_integrations']}",
                   help="Active integrations whose last run succeeded.")
    st.caption(
        f"Last scrape cycle: {data.ist_iso(last.get('finished_at'))} · "
        f"next: {data.ist_iso(status.get('next_run_at')) if status.get('running') else 'scheduler not running (start it with: python main.py schedule)'}"
    )

    left, right = st.columns(2)
    with left:
        st.subheader("Jobs by company")
        bars(stats["by_company"])
        st.subheader("Top cities")
        bars(stats["by_city"])
    with right:
        st.subheader("Experience levels")
        order = ["Fresher / Entry Level", "0-2 Years", "2-4 Years", "4-6 Years", "6-10 Years", "10+ Years",
                 "Experience Not Specified"]
        levels = stats["by_level"]
        ordered = [l for l in order if l in levels] + [l for l in levels if l not in order]
        bars({l: levels[l] for l in ordered}, keep_order=True)
        st.subheader("Top categories")
        bars(stats["by_category"])

    st.subheader("Source health")
    st.dataframe(pd.DataFrame(stats["companies"]), hide_index=True, use_container_width=True)


def page_search() -> None:
    st.title("Search jobs")
    filters = filter_form("search")
    rows = data.find_jobs(DB, filters)
    st.markdown(f"**{len(rows):,} jobs**")
    download_buttons(rows, filters, "jobs")
    job_details(jobs_table(rows, "search_table"))


def page_new() -> None:
    st.title("New jobs")
    c1, c2 = st.columns([1, 3])
    window = c1.selectbox("First found in the last", [6, 12, 24, 72, 168, 720], index=2,
                          format_func=lambda h: f"{h} hours" if h < 72 else f"{h // 24} days")
    include_baseline = c2.checkbox("Include jobs from initial imports",
                                   help="A company's first full scrape stores all its current openings; they are not new postings.")
    filters = JobFilters(discovered_since=datetime.now(timezone.utc) - timedelta(hours=window),
                         exclude_baseline=not include_baseline, include_duplicates=False)
    rows = data.find_jobs(DB, filters)
    by_company = pd.Series([r.company for r in rows]).value_counts()
    st.markdown(f"**{len(rows):,} new jobs**" + (" · " + ", ".join(f"{k} {v}" for k, v in by_company.items()) if len(rows) else ""))
    download_buttons(rows, filters, "new_jobs")
    job_details(jobs_table(rows, "new_table"))


def page_changes() -> None:
    st.title("Changes and closed listings")
    c1, c2 = st.columns([1, 3])
    days = c1.selectbox("In the last", [1, 3, 7, 30], index=2, format_func=lambda d: f"{d} days")
    kinds = c2.multiselect("Kinds of change", list(CHANGE_KINDS),
                           help="Only real changes to published values are listed (not details downloaded later).")
    since = datetime.now(timezone.utc) - timedelta(days=days)
    changed = data.changes(DB, since, kinds)
    st.subheader(f"Changed ({len(changed)})")
    if changed:
        st.dataframe(pd.DataFrame(changed).drop(columns=["id"]), hide_index=True, use_container_width=True,
                     column_config={"Apply": st.column_config.LinkColumn("Apply", display_text="open ↗")})
    else:
        st.info("No changes in this period.")
    gone = data.closed(DB, since)
    st.subheader(f"Closed ({len(gone)})")
    st.caption("A job is closed after it is missing from two complete listings in a row.")
    if gone:
        st.dataframe(pd.DataFrame(gone), hide_index=True, use_container_width=True,
                     column_config={"Link": st.column_config.LinkColumn("Link", display_text="open ↗")})


def page_watchlists() -> None:
    st.title("My watch lists")
    st.caption("Keywords and filters for the jobs you care about. Matching jobs are listed here. New "
               "matches are sent as Telegram/email alerts after each scrape for lists with alerts switched on.")
    with DB.session() as s:
        prefs = list_preferences(s)
    opts = data.options(DB)
    names = opts["company_names"]

    choice = st.selectbox("Watch list", ["➕ New watch list"] + [p.name for p in prefs])
    current = next((p for p in prefs if p.name == choice), None) or Preference(name="")
    with st.form("pref_form"):
        name = st.text_input("Name", current.name)
        c1, c2 = st.columns(2)
        keywords = c1.text_area("Keywords (one per line or comma-separated)", "\n".join(current.keywords),
                                help='Whole words or phrases, e.g. "data engineer", "kafka". Any one is enough.')
        skills = c2.text_area("Skills", "\n".join(current.skills), help="Matched like keywords, also against listed skills.")
        c3, c4 = st.columns(2)
        categories = c3.multiselect("Categories", sorted(set(opts["categories"]) | set(current.categories)),
                                    current.categories)
        cities = c4.multiselect("Cities", sorted(set(opts["cities"]) | set(current.cities) | {"Remote"}), current.cities)
        c5, c6 = st.columns(2)
        companies = c5.multiselect("Companies (empty = all)", opts["companies"], current.companies,
                                   format_func=lambda k: names.get(k, k))
        levels = c6.multiselect("Experience levels (empty = all)", opts["experience_levels"], current.experience_levels)
        c7, c8, c9, c10 = st.columns(4)
        include_freshers = c7.checkbox("Include fresher roles", current.include_freshers)
        active = c8.checkbox("Active", current.active)
        notify_telegram = c9.checkbox("Telegram alerts", current.notify_telegram)
        notify_email = c10.checkbox("Email alerts", current.notify_email)
        saved = st.form_submit_button("Save watch list", type="primary")
    if saved:
        split = lambda text: [t.strip() for t in text.replace(",", "\n").splitlines() if t.strip()]  # noqa: E731
        pref = Preference(id=current.id, name=name, keywords=split(keywords), skills=split(skills),
                          categories=categories, cities=cities, companies=companies, experience_levels=levels,
                          include_freshers=include_freshers, active=active,
                          notify_telegram=notify_telegram, notify_email=notify_email)
        try:
            with DB.session() as s:
                save_preference(s, pref)
            st.success(f"Saved “{pref.name}”.")
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
    if current.id and st.button("Delete this watch list"):
        with DB.session() as s:
            delete_preference(s, current.id)
        st.rerun()

    with st.expander("Alert channels and recent alerts"):
        from notifications.channels import available_channels
        from notifications.notifier import recent_alerts

        for channel_name, channel in available_channels(data.get_settings()).items():
            st.markdown(f"**{channel_name.title()}:** " + ("configured ✅" if channel.configured() else
                        "not configured: set its variables in `.env` (see `.env.example`)"))
        st.caption("Alerts go out after each scrape cycle for new jobs (not initial imports or duplicates), "
                   "once per job and channel. Test a channel with `python main.py notify --test telegram`.")
        alerts = recent_alerts(DB)
        if alerts:
            for row in alerts:
                row["When"] = data.ist(row["When"])
            st.dataframe(pd.DataFrame(alerts), hide_index=True, use_container_width=True)
        else:
            st.caption("No alerts sent yet.")

    if current.id:
        rows = [r for r in data.find_jobs(DB, JobFilters(include_duplicates=False)) if matches(r, current)]
        st.subheader(f"{len(rows):,} active jobs match “{current.name}”")
        if rows and (current.keywords or current.skills):
            st.caption("Matched terms in the first job: " + ", ".join(matching_terms(rows[0], current)))
        download_buttons(rows, None, "watchlist")
        job_details(jobs_table(rows, "pref_table"))


def page_companies() -> None:
    st.title("Companies")
    st.caption("Untick “Enabled” to stop scraping a company (its stored jobs are kept). Companies marked "
               "unavailable block automated access or publish no usable listing; see “Why / notes”.")
    rows = data.companies(DB)
    frame = pd.DataFrame(rows)
    edited = st.data_editor(
        frame.drop(columns=["key"]), hide_index=True, use_container_width=True, key="companies_editor",
        height=36 * (len(frame) + 1) + 4,
        disabled=[c for c in frame.columns if c not in ("Enabled",)],
        column_config={"Careers page": st.column_config.LinkColumn("Careers page", display_text="open ↗"),
                       "Why / notes": st.column_config.TextColumn("Why / notes", width="large")},
    )
    changed = {rows[i]["key"]: bool(edited.iloc[i]["Enabled"]) for i in range(len(rows))
               if bool(edited.iloc[i]["Enabled"]) != rows[i]["Enabled"]}
    if changed and st.button(f"Save {len(changed)} change(s)", type="primary"):
        data.set_enabled(DB, changed)
        st.success("Saved. The next scrape cycle uses the new settings.")
        st.rerun()
    st.subheader("Recent scrape runs")
    st.dataframe(pd.DataFrame(data.recent_runs(DB)), hide_index=True, use_container_width=True)


def page_export() -> None:
    st.title("Export")
    st.caption("Choose filters, then download Excel or CSV. The Excel file has a second sheet recording "
               "the filters and export time. Empty cells mean the company did not publish that value.")
    filters = filter_form("export")
    new_only = st.checkbox("Only jobs first found in the last N days (excluding initial imports)")
    if new_only:
        days = st.number_input("Days", 1, 90, 7)
        filters.discovered_since = datetime.now(timezone.utc) - timedelta(days=int(days))
        filters.exclude_baseline = True
    rows = data.find_jobs(DB, filters)
    st.markdown(f"**{len(rows):,} jobs** will be exported.")
    download_buttons(rows, filters, "mnc_jobs")


def experience_bands(years: float | None) -> list[str]:
    """The candidate's experience band and the ones either side of it."""
    from engine.job_classifier import EXPERIENCE_LEVELS, FRESHER, band

    if years is None:
        return []
    own = FRESHER if years < 1 else band(years)
    ladder = EXPERIENCE_LEVELS[:-1]  # without "Not Specified"
    i = ladder.index(own)
    return ladder[max(0, i - 1): i + 2]


@st.cache_data(show_spinner="Reading job descriptions for skills…", max_entries=2)
def resume_index(version: tuple) -> tuple[list[JobRow], dict[int, list[str]]]:
    return data.resume_candidates(DB)


def page_resume() -> None:
    from engine.resume import ResumeError, parse_resume
    from engine.resume_match import Candidate, rank_jobs
    from engine.skills import ALL_SKILLS

    st.title("Jobs for my resume")
    st.caption("Upload your resume to see the jobs that fit it best. The file is read on this computer and is "
               "not saved or sent anywhere; it is forgotten when you close the tab.")
    upload = st.file_uploader("Resume (PDF, Word .docx or .txt, up to 5 MB)", type=["pdf", "docx", "txt"],
                              key="resume_file")
    if upload is None:
        st.session_state.pop("resume_profile", None)
        st.info("Scanned resumes (photos or image-only PDFs) can't be read: export it from Word or Google Docs instead.")
        return
    file_key = (upload.name, upload.size)
    if st.session_state.get("resume_profile_key") != file_key:
        try:
            profile = parse_resume(upload.name, upload.getvalue())
        except ResumeError as exc:
            st.error(f"Couldn't read this file: {exc}.")
            return
        st.session_state["resume_profile"] = profile
        st.session_state["resume_profile_key"] = file_key
        st.session_state["resume_skills"] = profile.skills
        st.session_state["resume_years"] = profile.years
        st.session_state["resume_titles"] = "\n".join(profile.titles)
        st.session_state["resume_cities"] = []
    profile = st.session_state["resume_profile"]

    st.subheader("What we found: check and correct it")
    left, right = st.columns([3, 2])
    with left:
        skills = st.multiselect("Your skills", ALL_SKILLS, key="resume_skills",
                                help="Found in your resume. Add or remove skills; matching uses this list.")
    with right:
        basis = {"stated": "stated in your resume", "dates": "added up from the dates in your experience section"}
        years = st.number_input("Years of experience", min_value=0.0, max_value=45.0, step=0.5, key="resume_years",
                                help="Leave empty to ignore experience when matching.")
        st.caption(f"Found: {profile.years:g} years, {basis[profile.years_basis]}." if profile.years is not None
                   else "No experience found in the resume: enter it if you want it to count.")
        titles = st.text_area("Your job titles (one per line)", key="resume_titles", height=100)
    if not skills:
        st.warning("No skills found. Add your skills above to see matching jobs.")
        return

    opts = data.options(DB)
    c1, c2, c3, c4 = st.columns([3, 3, 2, 2])
    city_choices = sorted(set(opts["cities"]) | set(profile.cities))
    cities = c1.multiselect("Only these cities (optional)", city_choices, key="resume_cities",
                            help=f"Cities in your resume: {', '.join(profile.cities) or 'none'}")
    companies = c2.multiselect("Only these companies (optional)", opts["companies"],
                               format_func=lambda k: opts["company_names"].get(k, k), key="resume_companies")
    min_score = c3.slider("Minimum match", 0, 100, 45, step=5, key="resume_min", format="%d%%")
    order = c4.selectbox("Sort by", ["best match", "newest posted", "newest found"], key="resume_sort",
                         help="Some companies (Capgemini, Google) don't publish a posting date; with "
                              "\"newest posted\" those jobs come after the dated ones.")

    jobs, skills_by_job = resume_index(data.data_version(DB))
    if cities:
        wanted = {c.lower() for c in cities}
        jobs = [j for j in jobs if (j.city or "").lower() in wanted
                or ("remote" in wanted and j.is_remote)]
    if companies:
        jobs = [j for j in jobs if j.company_key in companies]
    candidate = Candidate(skills=skills, years=years,
                          titles=[t.strip() for t in titles.splitlines() if t.strip()])
    matches = rank_jobs(candidate, jobs, skills_by_job, min_score=min_score)
    if order != "best match":
        def when(m):
            found = m.job.first_discovered_at.astimezone(data.IST).date() if m.job.first_discovered_at else date.min
            if order == "newest posted":  # jobs without a published date go after the dated ones
                return (m.job.date_posted is not None, m.job.date_posted or found, m.score)
            return (True, found, m.score)
        matches.sort(key=when, reverse=True)

    st.markdown(f"**{len(matches):,} matching jobs** out of {len(jobs):,} open jobs")
    if not matches:
        st.info("No jobs reach this match level. Lower the minimum match or add skills.")
        return
    shown = matches[:MAX_TABLE_ROWS]
    frame = pd.DataFrame([{
        "Match": m.score,
        "Company": m.job.company,
        "Job Title": m.job.title,
        "City": m.job.city or (m.job.location or "")[:40],
        "Experience": m.job.experience_level,
        "Posted": m.job.date_posted,
        "First found": m.job.first_discovered_at.astimezone(data.IST).date() if m.job.first_discovered_at else None,
        "Your matching skills": ", ".join(m.matched[:8]),
        "Skills you don't list": ", ".join(m.missing[:6]),
        "Apply": m.job.apply_url,
    } for m in shown])
    for column in ("Posted", "First found"):  # missing dates show as empty cells, not "None"
        frame[column] = pd.to_datetime(frame[column])
    event = st.dataframe(
        frame, hide_index=True, use_container_width=True, height=520, key="resume_table",
        on_select="rerun", selection_mode="single-row",
        column_config={
            "Match": st.column_config.ProgressColumn("Match", min_value=0, max_value=100, format="%d%%"),
            "Posted": st.column_config.DateColumn("Posted", format="DD MMM YYYY",
                                                  help="Date the company posted it; empty when not published"),
            "First found": st.column_config.DateColumn("First found", format="DD MMM YYYY",
                                                       help="When this tracker first saw the job"),
            "Apply": st.column_config.LinkColumn("Apply", display_text="open ↗"),
        },
    )
    st.caption("Posted is empty when the company doesn't publish a posting date (Capgemini, Google); "
               "First found is when this tracker first saw the job. "
               "Match = 60% skills + 25% experience fit + 15% similarity to your past job titles. Jobs whose "
               "company publishes no description (e.g. Tech Mahindra) can only match on title.")
    download_buttons([m.job for m in matches], None, "resume_matches")
    selected = getattr(getattr(event, "selection", None), "rows", None) or []
    if selected:
        match = shown[selected[0]]
        exp = "unknown" if match.experience_score is None else f"{match.experience_score:.0%}"
        st.caption(f"Score parts: skills {match.skills_score:.0%} · experience {exp} · title {match.title_score:.0%}")
        job_details(match.job)
    else:
        st.caption("Select a row to see the job's details.")

    with st.expander("Get alerts for jobs like these"):
        st.caption("Saves a watch list with your key skills and experience range. New matching jobs are then "
                   "sent by Telegram/email (if switched on) after each scrape.")
        with st.form("resume_watchlist"):
            name = st.text_input("Watch list name", value="My resume")
            key_skills = st.multiselect("Key skills (a job needs at least one)", skills,
                                        default=[s for s in skills if s not in GENERIC_SKILLS][:5])
            levels = st.multiselect("Experience levels", EXPERIENCE_LEVELS, default=experience_bands(years))
            a1, a2 = st.columns(2)
            telegram = a1.checkbox("Telegram alerts")
            email = a2.checkbox("Email alerts")
            if st.form_submit_button("Save watch list", type="primary"):
                try:
                    with DB.session() as s:
                        save_preference(s, Preference(name=name, skills=key_skills, cities=cities,
                                                      companies=companies, experience_levels=levels,
                                                      notify_telegram=telegram, notify_email=email))
                    st.success(f"Saved \"{name}\". Edit it any time on the My watch lists page.")
                except ValueError as exc:
                    st.error(str(exc))


PAGES = [
    (page_overview, "Overview", "📊", "overview"),
    (page_search, "Search", "🔎", "search"),
    (page_resume, "Jobs for my resume", "📄", "resume"),
    (page_new, "New jobs", "🆕", "new"),
    (page_changes, "Changes & closed", "🔁", "changes"),
    (page_watchlists, "My watch lists", "⭐", "watchlists"),
    (page_companies, "Companies", "🏢", "companies"),
    (page_export, "Export", "⬇", "export"),
]
# Tests (Streamlit AppTest) choose the opening page through session state.
start_page = st.session_state.get("start_page", "overview")
st.navigation([
    st.Page(fn, title=title, icon=icon, url_path=path, default=(path == start_page))
    for fn, title, icon, path in PAGES
]).run()
