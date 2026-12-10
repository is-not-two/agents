"""Validated database policy snapshots, retaining the configured file until first publication."""
import json
from collections.abc import Callable

from rag_tech_retriever.domains.community_policy import ContentPolicy, PolicyError
from rag_tech_retriever.platform.community_policy_loader import PolicyUnavailable


def document(policy: ContentPolicy) -> dict:
    """Return a copy of the exact source, not reconstructed normalized rules."""
    return json.loads(policy.source)


def canonical(value: dict) -> str:
    """Bound and validate before serializing; digest is over exactly these stored bytes."""
    ContentPolicy.from_mapping(value)
    result = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    if len(result.encode('utf-8')) > 262144:
        raise PolicyError('policy file exceeds limit')
    return result


class PolicyManager:
    """Database publication is opt-in; reads never seed or mutate configuration."""

    def __init__(self, transaction: Callable, fallback: Callable) -> None:
        self.transaction = transaction
        self.fallback = fallback

    def current(self) -> ContentPolicy:
        """Validate each stored snapshot; database outages must never silently use stale file rules."""
        try:
            with self.transaction() as cur:
                cur.execute('SELECT * FROM community.content_policy_current()')
                row = cur.fetchone()
            if row is None:
                return self.fallback()
            value = json.loads(row['document'])
            policy = ContentPolicy.from_mapping(value)
            if policy.digest != row['digest']:
                raise PolicyError('policy digest mismatch')
            return policy
        except PolicyUnavailable:
            raise
        except Exception as exc:
            raise PolicyUnavailable('content policy temporarily unavailable') from exc

    def configured_document(self) -> dict:
        """Preserve the original file digest, including optional fields and original terms."""
        return document(self.fallback())
