"""Atomic local policy snapshots for community content admission.

No user-supplied path, no network lookups, and no fail-open fallback on bad config.
"""
import json
import threading
import time
from pathlib import Path

from rag_tech_retriever.domains.community_policy import ContentPolicy, PolicyError


class PolicyUnavailable(RuntimeError):
    """Policy cannot currently be verified; caller should return a safe retry error."""


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result={}
    for key,value in pairs:
        if key in result:raise PolicyError("duplicate policy key")
        result[key]=value
    return result


class PolicyProvider:
    """Thread-safe bounded file reload. Invalid updates reject admission until repaired."""

    def __init__(self, path: Path, *, refresh_seconds: float = 5.0) -> None:
        if isinstance(refresh_seconds,bool) or not 0 <= refresh_seconds <= 60:
            raise ValueError("policy refresh must be between zero and 60 seconds")
        self._path=Path(path)
        self._refresh=refresh_seconds
        self._lock=threading.Lock()
        self._checked=float("-inf")
        self._policy: ContentPolicy | None=None
        self._error=True

    def get(self) -> ContentPolicy:
        """Return the immutable validated snapshot, or fail closed without config details."""
        with self._lock:
            now=time.monotonic()
            if now-self._checked < self._refresh:
                if self._error:raise PolicyUnavailable("content policy temporarily unavailable")
                assert self._policy is not None
                return self._policy
            try:
                with self._path.open("rb") as stream:
                    data=stream.read(262145)
                if len(data)>262144:raise PolicyError("policy file exceeds limit")
                value=json.loads(data.decode("utf-8"),object_pairs_hook=_unique_keys)
                candidate=ContentPolicy.from_mapping(value)
                if self._policy and candidate.version==self._policy.version and candidate.digest!=self._policy.digest:
                    raise PolicyError("policy changes require a new version")
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                self._error=True
                self._checked=now
                raise PolicyUnavailable("content policy temporarily unavailable") from exc
            self._policy=candidate
            self._error=False
            self._checked=now
            return candidate
