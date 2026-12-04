from __future__ import annotations

import pytest

from job_agent import notifier


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_public_repository_is_blocked_before_digest_is_published(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/job-search-agent")
    calls = []

    def fake_request(method, url, token, **kwargs):
        calls.append((method, url))
        return _Response({"private": False})

    monkeypatch.setattr(notifier, "_github_request", fake_request)

    with pytest.raises(RuntimeError, match="public GitHub repository"):
        notifier.publish_digest([], dry_run=False)

    assert calls == [("GET", "https://api.github.com/repos/example/job-search-agent")]


def test_private_repository_passes_visibility_guard(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/private-job-search")
    calls = []

    def fake_request(method, url, token, **kwargs):
        calls.append((method, url))
        if url.endswith("/repos/example/private-job-search"):
            return _Response({"private": True})
        if url.endswith("/issues?state=open&per_page=100&sort=created&direction=asc"):
            return _Response([])
        if url.endswith("/issues"):
            return _Response({"html_url": "https://github.com/example/private-job-search/issues/1"})
        raise AssertionError(f"Unexpected request: {method} {url}")

    monkeypatch.setattr(notifier, "_github_request", fake_request)

    # An empty digest still exercises the privacy preflight and mocked issue creation.
    url = notifier.publish_digest([], dry_run=False)

    assert url == "https://github.com/example/private-job-search/issues/1"
    assert calls[0] == ("GET", "https://api.github.com/repos/example/private-job-search")
