"""Public job boards only. No account, query or preference data leaves the workspace."""
import json
import re
import threading
import time
import urllib.request
from http.client import HTTPException

from rag_tech_retriever.common.provider import _NoRedirect

BOARDS = {"anthropic": "Anthropic", "gitlab": "GitLab"}
TTL = 300
MAX_BYTES = 4_194_304
_cache: dict[str, tuple[float, list, bool]] = {}
_lock = threading.Lock()


def parse_board(board: str, raw: bytes) -> list[dict]:
    """Keep only the board's own HTTPS job links."""
    if len(raw) > MAX_BYTES:
        raise ValueError("oversize")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise TypeError("invalid feed")
    rows = {}
    for row in data["jobs"][:3000]:
        if not isinstance(row, dict) or type(row.get("id")) is not int:
            continue
        url = row.get("absolute_url")
        if not isinstance(url, str) or not re.fullmatch(
            rf"https://(?:job-)?boards[.]greenhouse[.]io/{board}/jobs/{row['id']}/?(?:[?][^ ]*)?", url
        ):
            continue
        location = row.get("location")
        key = f"greenhouse:{board}:{row['id']}"
        rows[key] = {"id": key, "title": BOARDS[board] + " · " + str(row.get("title") or "")[:180],
                     "body": str(location.get("name", ""))[:160] if isinstance(location, dict) else "",
                     "url": url.split("?")[0], "updated": str(row.get("updated_at", ""))[:10]}
    if data["jobs"] and not rows:
        raise ValueError("no valid records")
    return list(rows.values())


def opportunities() -> dict:
    """Share public results for five minutes; identify stale sources explicitly."""
    results, unavailable = [], []
    with _lock:
        for board, name in BOARDS.items():
            now = time.monotonic()
            expires, rows, stale = _cache.get(board, (0, [], False))
            if expires <= now:
                try:
                    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
                    with urllib.request.build_opener(_NoRedirect()).open(url, timeout=6) as response:
                        rows = parse_board(board, response.read(MAX_BYTES + 1))
                    stale = False
                except (OSError, TypeError, ValueError, HTTPException):
                    stale = True
                _cache[board] = (now + (60 if stale else TTL), rows, stale)
            if stale:
                unavailable.append(name)
            results.extend(rows)
    return {"items": sorted(results, key=lambda x: x["updated"], reverse=True), "unavailable": unavailable}
