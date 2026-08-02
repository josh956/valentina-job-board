import base64
import unittest

from job_digest.cloud_data import GitHubJsonStore


class LargeFileGitHubStore(GitHubJsonStore):
    def __init__(self) -> None:
        super().__init__(repository="example/private-data", token="test-token")
        self.requested_urls: list[str] = []

    def _request(self, url: str, **kwargs: object) -> object:
        del kwargs
        self.requested_urls.append(url)
        if "/contents/" in url:
            return {
                "sha": "large-file-sha",
                "size": 1_200_000,
                "encoding": "none",
                "content": "",
            }
        return {
            "encoding": "base64",
            "content": base64.b64encode(
                b'{"version":1,"generated_at":"2026-08-02T20:00:00Z","jobs":[{"external_id":"1"}]}'
            ).decode("ascii"),
        }


class GitHubJsonStoreTests(unittest.TestCase):
    def test_reads_large_contents_api_file_through_blob_endpoint(self) -> None:
        store = LargeFileGitHubStore()

        document = store.read_document("dashboard_snapshot.json")

        self.assertEqual(document["version"], 1)
        self.assertEqual(len(document["jobs"]), 1)
        self.assertEqual(len(store.requested_urls), 2)
        self.assertTrue(
            store.requested_urls[1].endswith("/git/blobs/large-file-sha")
        )


if __name__ == "__main__":
    unittest.main()
