from __future__ import annotations

import base64
import copy
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

import certifi


JsonDocument = dict[str, object]
DocumentMutator = Callable[[JsonDocument], JsonDocument]


def job_key(source: str, external_id: str) -> str:
    return f"{source}\x1f{external_id}"


class LocalJsonStore:
    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def read_document(
        self,
        path: str,
        default: JsonDocument | None = None,
    ) -> JsonDocument:
        target = self.directory / path
        if not target.exists():
            return copy.deepcopy(default or {})
        payload = json.loads(target.read_text())
        return payload if isinstance(payload, dict) else copy.deepcopy(default or {})

    def replace_document(
        self,
        path: str,
        document: JsonDocument,
        message: str,
    ) -> None:
        del message
        target = self.directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
        )

    def update_document(
        self,
        path: str,
        default: JsonDocument,
        mutator: DocumentMutator,
        message: str,
    ) -> JsonDocument:
        document = self.read_document(path, default)
        updated = mutator(copy.deepcopy(document))
        self.replace_document(path, updated, message)
        return updated


class GitHubJsonStore:
    def __init__(
        self,
        *,
        repository: str,
        token: str,
        branch: str = "main",
        api_base: str = "https://api.github.com",
    ) -> None:
        self.repository = repository
        self.token = token
        self.branch = branch
        self.api_base = api_base.rstrip("/")

    def _contents_url(self, path: str) -> str:
        encoded_path = urllib.parse.quote(path.strip("/"), safe="/")
        return f"{self.api_base}/repos/{self.repository}/contents/{encoded_path}"

    def _blob_url(self, sha: str) -> str:
        encoded_sha = urllib.parse.quote(sha, safe="")
        return f"{self.api_base}/repos/{self.repository}/git/blobs/{encoded_sha}"

    def _request(
        self,
        url: str,
        *,
        method: str = "GET",
        payload: object | None = None,
    ) -> object:
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "job-digest-streamlit/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            url,
            data=data,
            headers=headers,
            method=method,
        )
        tls_context = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(
            request,
            timeout=30,
            context=tls_context,
        ) as response:
            return json.loads(response.read().decode("utf-8"))

    def _read_with_sha(
        self,
        path: str,
        default: JsonDocument | None = None,
    ) -> tuple[JsonDocument, str | None]:
        url = f"{self._contents_url(path)}?{urllib.parse.urlencode({'ref': self.branch})}"
        try:
            response = self._request(url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return copy.deepcopy(default or {}), None
            raise
        if not isinstance(response, dict):
            raise RuntimeError(f"Unexpected GitHub response for {path}")
        sha = str(response.get("sha") or "") or None
        encoded = str(response.get("content") or "").replace("\n", "")
        if not encoded and sha and int(response.get("size") or 0) > 0:
            # GitHub's Contents API omits inline content for files larger than
            # 1 MB and reports ``encoding: none``.  The Git Blobs endpoint
            # continues to return those files as base64 (up to 100 MB).
            blob_response = self._request(self._blob_url(sha))
            if not isinstance(blob_response, dict):
                raise RuntimeError(f"Unexpected GitHub blob response for {path}")
            encoded = str(blob_response.get("content") or "").replace("\n", "")
            if not encoded:
                raise RuntimeError(f"GitHub blob {sha} contained no data for {path}")
        content = base64.b64decode(encoded).decode("utf-8") if encoded else "{}"
        document = json.loads(content)
        if not isinstance(document, dict):
            raise RuntimeError(f"GitHub document {path} must contain a JSON object")
        return document, sha

    def read_document(
        self,
        path: str,
        default: JsonDocument | None = None,
    ) -> JsonDocument:
        document, _ = self._read_with_sha(path, default)
        return document

    def _put_document(
        self,
        path: str,
        document: JsonDocument,
        message: str,
        sha: str | None,
    ) -> None:
        encoded = base64.b64encode(
            (
                json.dumps(
                    document,
                    separators=(",", ":"),
                    sort_keys=True,
                    ensure_ascii=True,
                )
                + "\n"
            ).encode("utf-8")
        ).decode("ascii")
        payload: dict[str, object] = {
            "message": message,
            "content": encoded,
            "branch": self.branch,
        }
        if sha:
            payload["sha"] = sha
        self._request(
            self._contents_url(path),
            method="PUT",
            payload=payload,
        )

    def replace_document(
        self,
        path: str,
        document: JsonDocument,
        message: str,
    ) -> None:
        _, sha = self._read_with_sha(path)
        self._put_document(path, document, message, sha)

    def update_document(
        self,
        path: str,
        default: JsonDocument,
        mutator: DocumentMutator,
        message: str,
    ) -> JsonDocument:
        last_error: Exception | None = None
        for attempt in range(4):
            current, sha = self._read_with_sha(path, default)
            updated = mutator(copy.deepcopy(current))
            try:
                self._put_document(path, updated, message, sha)
                return updated
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code not in {409, 422}:
                    raise
                time.sleep(0.25 * (attempt + 1))
        if last_error:
            raise last_error
        raise RuntimeError(f"Unable to update GitHub document {path}")
