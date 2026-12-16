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


PAGES = [
    (page_overview, "Overview", "📊", "overview"),
    (page_search, "Search", "🔎", "search"),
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
