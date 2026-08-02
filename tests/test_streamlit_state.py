from pathlib import Path
import tempfile
import unittest

from job_digest.cloud_data import LocalJsonStore, job_key
from job_digest.streamlit_state import (
    create_manual_job,
    filter_jobs,
    load_dashboard_data,
    update_review,
)


class StreamlitStateTests(unittest.TestCase):
    def test_can_exclude_deloitte_and_kpmg(self) -> None:
        jobs = [
            {
                "source": source,
                "external_id": str(index),
                "title": "Advisory Associate",
                "company": source,
                "active": True,
                "matches_filters": True,
                "hidden_by_title": False,
                "review_status": "new",
            }
            for index, source in enumerate(("Deloitte", "KPMG", "RSM"), start=1)
        ]

        filtered = filter_jobs(
            jobs,
            view="matches",
            exclude_big_four=True,
        )

        self.assertEqual([job["source"] for job in filtered], ["RSM"])

    def test_merges_snapshot_and_review_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = LocalJsonStore(Path(temp_dir))
            store.replace_document(
                "dashboard_snapshot.json",
                {
                    "version": 1,
                    "generated_at": "2026-07-26T12:00:00+00:00",
                    "jobs": [
                        {
                            "source": "RSM",
                            "external_id": "JR1",
                            "title": "Billing Specialist",
                            "company": "RSM",
                            "location": "Remote",
                            "active": True,
                            "matches_filters": True,
                            "hidden_by_title": False,
                        }
                    ],
                },
                "fixture",
            )
            store.replace_document(
                "reviews.json",
                {
                    "version": 1,
                    "reviews": {
                        job_key("RSM", "JR1"): {
                            "status": "interested",
                            "note": "Strong fit",
                        }
                    },
                },
                "fixture",
            )

            jobs, generated_at = load_dashboard_data(store)

            self.assertEqual(generated_at, "2026-07-26T12:00:00+00:00")
            self.assertEqual(jobs[0]["review_status"], "interested")
            self.assertEqual(jobs[0]["review_note"], "Strong fit")
            self.assertEqual(
                len(filter_jobs(jobs, view="saved")),
                1,
            )

    def test_deduplicates_same_company_and_title_across_locations(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = LocalJsonStore(Path(temp_dir))
            store.replace_document(
                "dashboard_snapshot.json",
                {
                    "version": 1,
                    "jobs": [
                        {
                            "source": "CohnReznick LLP",
                            "external_id": "chicago",
                            "title": "Transaction Advisory - Senior Associate",
                            "company": "CohnReznick LLP",
                            "location": "Chicago, Illinois",
                            "remote": True,
                            "active": True,
                            "matches_filters": True,
                        },
                        {
                            "source": "CohnReznick LLP",
                            "external_id": "los-angeles",
                            "title": "Transaction Advisory - Senior Associate",
                            "company": "CohnReznick LLP",
                            "location": "Los Angeles, California",
                            "remote": True,
                            "active": True,
                            "matches_filters": True,
                        },
                    ],
                },
                "fixture",
            )

            jobs, _ = load_dashboard_data(store)

            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["duplicate_count"], 2)
            self.assertEqual(jobs[0]["location"], "Remote")

    def test_deduplication_preserves_reviewed_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = LocalJsonStore(Path(temp_dir))
            store.replace_document(
                "dashboard_snapshot.json",
                {
                    "version": 1,
                    "jobs": [
                        {
                            "source": "Example",
                            "external_id": "new-location",
                            "title": "Advisory Associate",
                            "company": "Example",
                            "location": "Remote",
                            "remote": True,
                            "active": True,
                            "matches_filters": True,
                        },
                        {
                            "source": "Example",
                            "external_id": "saved-location",
                            "title": "Advisory Associate",
                            "company": "Example",
                            "location": "San Diego, California",
                            "remote": False,
                            "active": True,
                            "matches_filters": True,
                        },
                    ],
                },
                "fixture",
            )
            store.replace_document(
                "reviews.json",
                {
                    "version": 1,
                    "reviews": {
                        job_key("Example", "saved-location"): {
                            "status": "interested",
                            "note": "Review this role",
                        }
                    },
                },
                "fixture",
            )

            jobs, _ = load_dashboard_data(store)

            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["external_id"], "saved-location")
            self.assertEqual(len(filter_jobs(jobs, view="saved")), 1)

    def test_updates_review_and_creates_manual_job(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = LocalJsonStore(Path(temp_dir))
            update_review(
                store,
                source="RSM",
                external_id="JR2",
                status="applied",
                note="Applied July 26",
            )
            review_document = store.read_document("reviews.json")
            review = review_document["reviews"][job_key("RSM", "JR2")]
            self.assertEqual(review["status"], "applied")

            created = create_manual_job(
                store,
                title="Client Associate",
                company="Example Co",
                location="Remote",
                url="https://example.com/job",
                note="Recruiter referral",
            )
            jobs, _ = load_dashboard_data(store)
            manual = next(
                job
                for job in jobs
                if job["external_id"] == created["external_id"]
            )
            self.assertEqual(manual["review_status"], "interested")
            self.assertEqual(manual["review_note"], "Recruiter referral")


if __name__ == "__main__":
    unittest.main()
