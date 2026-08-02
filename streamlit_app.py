from __future__ import annotations

import hashlib
import os
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from job_digest.cloud_data import GitHubJsonStore, LocalJsonStore  # noqa: E402
from job_digest.streamlit_state import (  # noqa: E402
    create_manual_job,
    filter_jobs,
    job_matches_view,
    load_dashboard_data,
    update_review,
)


VIEWS = {
    "Matches": "matches",
    "Saved": "saved",
    "Applied": "applied",
    "Hidden": "hidden",
}


def _secret(name: str, default: str = "") -> str:
    environment_value = os.environ.get(name)
    if environment_value:
        return environment_value
    try:
        value = st.secrets.get(name.lower())
    except FileNotFoundError:
        return default
    return str(value) if value is not None else default


def _data_store():
    token = _secret("JOB_DIGEST_GITHUB_TOKEN") or _secret("GITHUB_TOKEN")
    repository = _secret(
        "JOB_DIGEST_DATA_REPO",
        "josh956/job-digest-data",
    )
    branch = _secret("JOB_DIGEST_DATA_BRANCH", "main")
    if token:
        return GitHubJsonStore(
            repository=repository,
            token=token,
            branch=branch,
        )
    return LocalJsonStore(ROOT / "data" / "streamlit")


def _reload_data() -> None:
    jobs, generated_at = load_dashboard_data(_data_store())
    st.session_state.dashboard_jobs = jobs
    st.session_state.dashboard_generated_at = generated_at


def _ensure_data() -> None:
    if "dashboard_jobs" not in st.session_state:
        _reload_data()


def _format_date(value: object) -> str:
    if not value:
        return "Date not provided"
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime(
            "%b %-d, %Y"
        )
    except ValueError:
        return str(value)


def _format_timestamp(value: object) -> str:
    if not value:
        return "Not yet synced"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%b %-d at %-I:%M %p")
    except ValueError:
        return str(value)


def _key(job: dict[str, object], suffix: str) -> str:
    raw = f"{job.get('source')}::{job.get('external_id')}::{suffix}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _set_status(
    job: dict[str, object],
    status: str,
    *,
    note: str | None = None,
) -> None:
    update_review(
        _data_store(),
        source=str(job["source"]),
        external_id=str(job["external_id"]),
        status=status,
        note=str(job.get("review_note") or "") if note is None else note,
    )
    _reload_data()
    st.rerun()


def _render_action_buttons(job: dict[str, object], view: str) -> None:
    actions: list[tuple[str, str, str]] = []
    if view == "matches":
        actions = [
            ("Save", "interested", "primary"),
            ("Applied", "applied", "secondary"),
            ("Hide", "dismissed", "secondary"),
        ]
    elif view == "saved":
        actions = [
            ("Applied", "applied", "primary"),
            ("Return to matches", "new", "secondary"),
            ("Hide", "dismissed", "secondary"),
        ]
    elif view == "applied":
        actions = [
            ("Move to saved", "interested", "primary"),
            ("Return to matches", "new", "secondary"),
            ("Hide", "dismissed", "secondary"),
        ]
    else:
        actions = [
            ("Return to matches", "new", "primary"),
            ("Save", "interested", "secondary"),
        ]

    columns = st.columns(len(actions))
    for column, (label, status, button_type) in zip(columns, actions):
        with column:
            if st.button(
                label,
                key=_key(job, status),
                type=button_type,
                use_container_width=True,
            ):
                _set_status(job, status)


def _render_job(job: dict[str, object], view: str) -> None:
    company = str(job.get("company") or job.get("source") or "Unknown")
    location = str(job.get("location") or "Location not provided")
    remote = "Remote" if job.get("remote") else "On-site / hybrid"
    active = "Active" if job.get("active") else "No longer listed"

    with st.container(border=True):
        title_column, date_column = st.columns([5, 1.2])
        with title_column:
            st.caption(company.upper())
            st.markdown(f"### {job.get('title')}")
        with date_column:
            st.caption("POSTED")
            st.markdown(f"**{_format_date(job.get('published_date'))}**")

        st.markdown(
            " · ".join(
                value
                for value in (
                    location,
                    remote,
                    active,
                    str(job.get("job_level") or ""),
                )
                if value
            )
        )
        duplicate_count = int(job.get("duplicate_count") or 1)
        if duplicate_count > 1:
            st.caption(f"CONSOLIDATED FROM {duplicate_count} LOCATION LISTINGS")

        salary = str(job.get("salary_range") or "").strip()
        if salary:
            st.caption(f"PAY RANGE  {salary}")

        summary = str(job.get("summary") or "").strip()
        if summary:
            with st.expander("Job description"):
                st.write(summary)

        link_columns = st.columns([1, 1, 3])
        with link_columns[0]:
            if job.get("url"):
                st.link_button(
                    "Open posting",
                    str(job["url"]),
                    use_container_width=True,
                )
        with link_columns[1]:
            apply_url = job.get("apply_url") or job.get("url")
            if apply_url:
                st.link_button(
                    "Apply",
                    str(apply_url),
                    type="primary",
                    use_container_width=True,
                )

        _render_action_buttons(job, view)

        with st.expander("Notes"):
            note_key = _key(job, "note")
            note = st.text_area(
                "Private note",
                value=str(job.get("review_note") or ""),
                key=note_key,
                label_visibility="collapsed",
                placeholder="Add interview details, contacts, or follow-up reminders.",
            )
            if st.button(
                "Save note",
                key=_key(job, "save-note"),
                use_container_width=False,
            ):
                current_status = str(job.get("review_status") or "new")
                _set_status(job, current_status, note=note)


def _render_manual_job_form() -> None:
    with st.expander("Add a job manually"):
        with st.form("manual-job-form", clear_on_submit=True):
            title = st.text_input("Job title")
            company = st.text_input("Company")
            location = st.text_input("Location")
            url = st.text_input("Posting URL")
            note = st.text_area("Note")
            submitted = st.form_submit_button(
                "Add to saved jobs",
                type="primary",
                use_container_width=True,
            )
        if submitted:
            if not title.strip():
                st.error("Job title is required.")
            else:
                create_manual_job(
                    _data_store(),
                    title=title,
                    company=company,
                    location=location,
                    url=url,
                    note=note,
                )
                _reload_data()
                st.rerun()


st.set_page_config(
    page_title="Valentina's Job Board",
    page_icon="V",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=Manrope:wght@400;500;600;700&display=swap');
    :root {
      --ink: #17332f;
      --paper: #f5f0e7;
      --accent: #d3603f;
      --line: #d8cdbd;
    }
    html, body, [class*="css"] { font-family: "Manrope", sans-serif; }
    .stApp {
      background:
        radial-gradient(circle at 92% 5%, rgba(211, 96, 63, .12), transparent 24rem),
        linear-gradient(180deg, #fbf8f2 0%, var(--paper) 100%);
      color: var(--ink);
    }
    h1, h2, h3 { font-family: "DM Serif Display", serif !important; color: var(--ink); }
    h1 { font-size: clamp(2.7rem, 6vw, 5.4rem) !important; line-height: .92 !important; }
    [data-testid="stSidebar"] { background: #17332f; }
    [data-testid="stSidebar"] * { color: #f9f3e8; }
    [data-testid="stSidebar"] input, [data-testid="stSidebar"] textarea {
      color: #17332f !important;
    }
    [data-testid="stMetric"] {
      background: rgba(255,255,255,.68);
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 1rem 1.15rem;
    }
    [data-testid="stVerticalBlockBorderWrapper"] {
      background: rgba(255,255,255,.72);
      border-color: var(--line) !important;
      box-shadow: 0 12px 34px rgba(23, 51, 47, .05);
    }
    .hero-kicker {
      letter-spacing: .18em;
      text-transform: uppercase;
      color: var(--accent);
      font-weight: 700;
      font-size: .78rem;
    }
    .hero-copy { max-width: 54rem; color: #52635f; font-size: 1.08rem; }
    .stButton > button[kind="primary"], .stLinkButton > a[kind="primary"] {
      background: var(--accent);
      border-color: var(--accent);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

try:
    _ensure_data()
except Exception as exc:
    st.error(f"Unable to load dashboard data: {exc}")
    st.stop()

jobs = st.session_state.dashboard_jobs
generated_at = st.session_state.dashboard_generated_at

with st.sidebar:
    st.markdown("## Job board")
    st.caption("Personal search workspace")
    if st.button("Refresh data", use_container_width=True):
        _reload_data()
        st.rerun()
    st.caption(f"Last job sync: {_format_timestamp(generated_at)}")
    st.divider()
    _render_manual_job_form()
    st.divider()
    st.caption("Job discovery and email delivery continue on the scheduled crawler.")

st.markdown('<p class="hero-kicker">Daily opportunity tracker</p>', unsafe_allow_html=True)
st.title("Valentina's Job Board")
st.markdown(
    '<p class="hero-copy">Review new matches, save promising roles, track applications, '
    "and keep private notes from any computer.</p>",
    unsafe_allow_html=True,
)

exclude_big_four_enabled = bool(
    st.session_state.get("exclude_big_four", True)
)
counts = {
    label: len(
        filter_jobs(
            jobs,
            view=view,
            exclude_big_four=exclude_big_four_enabled,
        )
    )
    for label, view in VIEWS.items()
}
metric_columns = st.columns(4)
for column, (label, count) in zip(metric_columns, counts.items()):
    with column:
        st.metric(label, count)

st.divider()
view_label = st.radio(
    "Board view",
    list(VIEWS),
    horizontal=True,
    label_visibility="collapsed",
)
view = VIEWS[view_label]

view_jobs = [job for job in jobs if job_matches_view(job, view)]
available_sources = sorted({str(job.get("source")) for job in view_jobs})
filter_columns = st.columns([2, 4, 1.5, 1.2])
with filter_columns[0]:
    source_filter = st.selectbox(
        "Firm",
        ["All firms", *available_sources],
    )
with filter_columns[1]:
    query = st.text_input(
        "Search",
        placeholder="Search titles, firms, locations, or descriptions",
    )
with filter_columns[2]:
    exclude_big_four = st.checkbox(
        "Exclude Big Four",
        value=True,
        key="exclude_big_four",
        help="Hide Deloitte and KPMG jobs from this view.",
    )
with filter_columns[3]:
    page_size = st.selectbox("Jobs per page", [20, 40, 80], index=2)

filtered_jobs = filter_jobs(
    jobs,
    view=view,
    source=source_filter,
    query=query,
    exclude_big_four=exclude_big_four,
)
page_count = max(1, (len(filtered_jobs) + page_size - 1) // page_size)
page = 1
if page_count > 1:
    page = int(
        st.number_input(
            "Page",
            min_value=1,
            max_value=page_count,
            value=1,
            step=1,
        )
    )

start = (page - 1) * page_size
visible_jobs = filtered_jobs[start : start + page_size]
st.caption(
    f"Showing {start + 1 if visible_jobs else 0}-{start + len(visible_jobs)} "
    f"of {len(filtered_jobs)} jobs"
)

if not visible_jobs:
    st.info("No jobs match this view and filter combination.")
else:
    for job in visible_jobs:
        _render_job(job, view)
