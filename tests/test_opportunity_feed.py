"""External roles and cross-source data validation."""
import json

import pytest

from rag_tech_retriever.platform import opportunity_feed as feed


def test_public_board_link_scope_and_duplicates():
    job = {"id": 12, "title": "Dev", "absolute_url": "https://job-boards.greenhouse.io/gitlab/jobs/12?ref=x"}
    rows = feed.parse_board("gitlab", json.dumps({"jobs": [job, job, None,
        {**job, "absolute_url": "https://other.example/jobs/12"}]}).encode())
    assert len(rows) == 1
    assert rows[0]["url"] == job["absolute_url"].split("?")[0]
    with pytest.raises(ValueError):
        feed.parse_board("anthropic", json.dumps({"jobs": [job]}).encode())


def test_external_cache_failure_is_visible(monkeypatch):
    monkeypatch.setattr(feed, "_cache", {"gitlab": (0, [{"updated": "2026-12-01"}], False)})
    def offline(*args):
        raise OSError()
    monkeypatch.setattr(feed.urllib.request, "build_opener", offline)
    result = feed.opportunities()
    assert len(result["items"]) == 1
    assert set(result["unavailable"]) == {"Anthropic", "GitLab"}
