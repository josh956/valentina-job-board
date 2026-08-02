from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Protocol
from uuid import uuid4

from job_digest.cloud_data import JsonDocument, job_key
from job_digest.models import REVIEW_STATUSES


BIG_FOUR_SOURCES = frozenset({"deloitte", "kpmg"})


class JsonStore(Protocol):
    def read_document(
        self,
        path: str,
        default: JsonDocument | None = None,
    ) -> JsonDocument:
        ...

    def update_document(
        self,
        path: str,
        default: JsonDocument,
        mutator,
        message: str,
    ) -> JsonDocument:
        ...


def _normalized_group_value(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def _deduplicate_jobs(
    jobs: list[dict[str, object]],
) -> list[dict[str, object]]:
    groups: dict[tuple[str, str], list[dict[str, object]]] = {}
    for job in jobs:
        if job.get("manual"):
            group_key = (
                _normalized_group_value(job.get("source")),
                str(job.get("external_id") or ""),
            )
        else:
            group_key = (
                _normalized_group_value(
                    job.get("company") or job.get("source")
                ),
                _normalized_group_value(job.get("title")),
            )
        groups.setdefault(group_key, []).append(job)

    status_priority = {
        "new": 0,
        "dismissed": 1,
        "interested": 2,
        "applied": 3,
    }
    deduplicated: list[dict[str, object]] = []
    for group in groups.values():
        def rank(job: dict[str, object]) -> tuple[object, ...]:
            location = str(job.get("location") or "").casefold()
            location_priority = (
                2 if "san diego" in location else 1 if job.get("remote") else 0
            )
            return (
                status_priority.get(
                    str(job.get("review_status") or "new"),
                    0,
                ),
                bool(job.get("active")),
                bool(job.get("matches_filters")),
                location_priority,
                str(job.get("published_date") or ""),
                str(job.get("last_seen_at") or ""),
                bool(job.get("summary")),
                str(job.get("external_id") or ""),
            )

        representative = dict(max(group, key=rank))
        locations = sorted(
            {
                str(job.get("location") or "").strip()
                for job in group
                if str(job.get("location") or "").strip()
            }
        )
        representative["duplicate_count"] = len(group)
        representative["duplicate_locations"] = locations
        representative_location = str(
            representative.get("location") or ""
        ).casefold()
        if (
            representative.get("remote")
            and "san diego" not in representative_location
        ):
            representative["location"] = "Remote"
        deduplicated.append(representative)

    return deduplicated


def load_dashboard_data(
    store: JsonStore,
) -> tuple[list[dict[str, object]], str | None]:
    snapshot = store.read_document(
        "dashboard_snapshot.json",
        {"version": 1, "jobs": []},
    )
    reviews_document = store.read_document(
        "reviews.json",
        {"version": 1, "reviews": {}},
    )
    manual_document = store.read_document(
        "manual_jobs.json",
        {"version": 1, "jobs": []},
    )

    snapshot_jobs = snapshot.get("jobs")
    manual_jobs = manual_document.get("jobs")
    reviews = reviews_document.get("reviews")
    reviews = reviews if isinstance(reviews, dict) else {}

    combined: dict[str, dict[str, object]] = {}
    for collection in (snapshot_jobs, manual_jobs):
        if not isinstance(collection, list):
            continue
        for raw_job in collection:
            if not isinstance(raw_job, dict):
                continue
            source = str(raw_job.get("source") or "")
            external_id = str(raw_job.get("external_id") or "")
            if not source or not external_id:
                continue
            combined[job_key(source, external_id)] = dict(raw_job)

    jobs: list[dict[str, object]] = []
    for key, job in combined.items():
        review = reviews.get(key)
        review = review if isinstance(review, dict) else {}
        job["review_status"] = str(review.get("status") or "new")
        job["review_note"] = str(review.get("note") or "")
        job["review_updated_at"] = review.get("updated_at")
        jobs.append(job)

    generated_at = snapshot.get("generated_at")
    return _deduplicate_jobs(jobs), str(generated_at) if generated_at else None


def update_review(
    store: JsonStore,
    *,
    source: str,
    external_id: str,
    status: str,
    note: str,
) -> None:
    if status not in REVIEW_STATUSES:
        raise ValueError(f"Unsupported review status: {status}")
    key = job_key(source, external_id)
    now = datetime.now(timezone.utc).isoformat()

    def mutate(document: JsonDocument) -> JsonDocument:
        reviews = document.get("reviews")
        if not isinstance(reviews, dict):
            reviews = {}
            document["reviews"] = reviews
        reviews[key] = {
            "source": source,
            "external_id": external_id,
            "status": status,
            "note": note.strip(),
            "updated_at": now,
        }
        document["version"] = 1
        document["updated_at"] = now
        return document

    update_label = status.replace("interested", "saved")
    store.update_document(
        "reviews.json",
        {"version": 1, "reviews": {}},
        mutate,
        f"Mark {source} job {external_id} as {update_label}",
    )


def create_manual_job(
    store: JsonStore,
    *,
    title: str,
    company: str,
    location: str,
    url: str,
    note: str,
) -> dict[str, object]:
    source = company.strip() or "Manual"
    external_id = f"manual-{uuid4().hex}"
    now = datetime.now(timezone.utc).isoformat()
    job: dict[str, object] = {
        "source": source,
        "external_id": external_id,
        "title": title.strip(),
        "company": source,
        "url": url.strip(),
        "apply_url": url.strip() or None,
        "location": location.strip() or "Unspecified",
        "country": None,
        "remote": "remote" in location.casefold(),
        "published_date": date.today().isoformat(),
        "category": None,
        "job_level": None,
        "summary": "",
        "salary_range": None,
        "active": True,
        "manual": True,
        "first_seen_at": now,
        "last_seen_at": now,
        "matches_filters": True,
        "matches_digest_filters": False,
        "hidden_by_title": False,
    }

    def mutate(document: JsonDocument) -> JsonDocument:
        jobs = document.get("jobs")
        if not isinstance(jobs, list):
            jobs = []
            document["jobs"] = jobs
        jobs.append(job)
        document["version"] = 1
        document["updated_at"] = now
        return document

    store.update_document(
        "manual_jobs.json",
        {"version": 1, "jobs": []},
        mutate,
        f"Add manual job from {source}",
    )
    update_review(
        store,
        source=source,
        external_id=external_id,
        status="interested",
        note=note,
    )
    return job


def job_matches_view(job: dict[str, object], view: str) -> bool:
    status = str(job.get("review_status") or "new")
    if view == "matches":
        return (
            bool(job.get("active"))
            and bool(job.get("matches_filters"))
            and not bool(job.get("hidden_by_title"))
            and status == "new"
        )
    if view == "saved":
        return status == "interested"
    if view == "applied":
        return status == "applied"
    return (
        status == "dismissed"
        or not bool(job.get("active"))
        or bool(job.get("hidden_by_title"))
    )


def filter_jobs(
    jobs: list[dict[str, object]],
    *,
    view: str,
    source: str = "All firms",
    query: str = "",
    exclude_big_four: bool = False,
) -> list[dict[str, object]]:
    normalized_query = query.casefold().strip()
    filtered: list[dict[str, object]] = []
    for job in jobs:
        if not job_matches_view(job, view):
            continue
        if source != "All firms" and str(job.get("source")) != source:
            continue
        company = str(job.get("company") or job.get("source") or "").casefold()
        source_name = str(job.get("source") or "").casefold()
        if exclude_big_four and (
            company in BIG_FOUR_SOURCES or source_name in BIG_FOUR_SOURCES
        ):
            continue
        if normalized_query:
            haystack = " ".join(
                str(job.get(field) or "")
                for field in (
                    "company",
                    "source",
                    "title",
                    "location",
                    "summary",
                )
            ).casefold()
            if normalized_query not in haystack:
                continue
        filtered.append(job)

    return sorted(
        filtered,
        key=lambda item: (
            str(item.get("active") or ""),
            str(item.get("published_date") or ""),
            str(item.get("last_seen_at") or ""),
            str(item.get("title") or "").casefold(),
        ),
        reverse=True,
    )
