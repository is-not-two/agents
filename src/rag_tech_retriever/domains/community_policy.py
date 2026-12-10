"""Bounded, immutable content admission rules; no network, storage or AI decisions.

Literal keyword rules are only one admission signal, never a full safety classifier.
Unknown/malformed configuration must be rejected rather than silently permitting posts.
"""
import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass


class PolicyError(ValueError):
    """Invalid content or policy; messages intentionally omit submitted text."""


def normalize(value: str) -> str:
    """NFKC and case-fold text, removing invisible format characters for matching."""
    folded = unicodedata.normalize("NFKC", value).casefold()
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


@dataclass(frozen=True)
class ContentDecision:
    """Decision metadata safe for a restricted audit, without a copy of the post."""
    action: str
    rule_ids: tuple[str, ...]
    policy_version: str
    policy_digest: str


@dataclass(frozen=True)
class _Rule:
    id: str
    action: str
    mode: str
    terms: tuple[str, ...]
    match: str
    review_context: tuple[str, ...]

    def matches(self, text: str, words: frozenset[str]) -> bool:
        if self.mode == "word":
            # Configurable regular expressions are deliberately not supported.
            hits = [t in words for t in self.terms]
        else:
            hits = [t in text for t in self.terms]
        return all(hits) if self.match == "all" else any(hits)


@dataclass(frozen=True)
class ContentPolicy:
    """A policy snapshot. Loading/reloading must be atomic in the calling service."""
    version: str
    max_chars: int
    rules: tuple[_Rule, ...]
    digest: str
    source: str

    @classmethod
    def from_mapping(cls, value: Mapping) -> "ContentPolicy":
        """Validate and copy a versioned configuration with hard complexity bounds."""
        if not isinstance(value, Mapping) or set(value) != {"version","max_chars","rules"}:
            raise PolicyError("invalid policy fields")
        version, limit, rules = value["version"], value["max_chars"], value["rules"]
        if not isinstance(version,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",version):
            raise PolicyError("invalid policy version")
        if type(limit) is not int or not 1 <= limit <= 20000:
            raise PolicyError("invalid content limit")
        if not isinstance(rules,list) or len(rules)>512:
            raise PolicyError("invalid rule count")

        def terms(raw: object, *, optional: bool = False) -> tuple[str,...]:
            if not isinstance(raw,list) or not (0 if optional else 1) <= len(raw) <= 16:
                raise PolicyError("invalid rule terms")
            result=[]
            for term in raw:
                if not isinstance(term,str) or not 1 <= len(term) <= 128:
                    raise PolicyError("invalid term length")
                normalized=normalize(term).strip()
                if not normalized or any(unicodedata.category(c) in {"Cc","Cs"} for c in normalized):
                    raise PolicyError("invalid term characters")
                if normalized not in result:result.append(normalized)
            return tuple(result)

        parsed=[]; seen=set()
        for rule in rules:
            allowed={"id","action","mode","terms","match","review_context"}
            if not isinstance(rule,Mapping) or not {"id","action","mode","terms"} <= set(rule) or set(rule)-allowed:
                raise PolicyError("invalid rule fields")
            rid=rule["id"]
            if not isinstance(rid,str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}",rid) or rid in seen:
                raise PolicyError("invalid or duplicate rule id")
            action,mode,match=rule["action"],rule["mode"],rule.get("match","any")
            if action not in ("block","review") or mode not in ("phrase","word") or match not in ("any","all"):
                raise PolicyError("unsupported rule behavior")
            words=terms(rule["terms"])
            if mode=="word" and not all(re.fullmatch(r"[a-z0-9_]+",t) for t in words):
                raise PolicyError("word rules require ASCII tokens; use phrase for Chinese")
            parsed.append(_Rule(rid,action,mode,words,match,terms(rule.get("review_context",[]),optional=True)))
            seen.add(rid)
        # Canonical JSON digest identifies exact input settings without including post data.
        encoded=json.dumps(dict(value),sort_keys=True,separators=(",",":"),ensure_ascii=False).encode("utf8")
        return cls(version,limit,tuple(parsed),hashlib.sha256(encoded).hexdigest(),encoded.decode('utf-8'))

    def evaluate(self, body: str) -> ContentDecision:
        """Return allow/review/block; bounded invalid inputs raise without logging body."""
        if not isinstance(body,str) or not 1 <= len(body) <= self.max_chars:
            raise PolicyError("content length outside configured limit")
        if any(unicodedata.category(c)=="Cs" or (unicodedata.category(c)=="Cc" and c not in "\n\r\t") for c in body):
            raise PolicyError("content contains invalid control characters")
        text=normalize(body)
        if not text.strip():raise PolicyError("content is empty")
        words=frozenset(re.findall(r"[a-z0-9_]+",text)) if any(rule.mode=="word" for rule in self.rules) else frozenset()
        action="allow"; hits=[]
        for rule in self.rules:
            if not rule.matches(text,words):continue
            hits.append(rule.id)
            matched=rule.action
            if matched=="block" and any(term in text for term in rule.review_context):
                matched="review"
            if matched=="block" or action=="allow":action=matched
        return ContentDecision(action,tuple(sorted(hits)),self.version,self.digest)
