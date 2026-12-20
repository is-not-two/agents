"""Bounded attachment scan job. Run periodically on a trusted clamd host."""
import argparse
import os
import sys
from contextlib import contextmanager


def main() -> int:
    """Return 0 when drained/budget reached, 75 when infrastructure needs retry."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")
    dsn = os.getenv("COMMUNITY_SCANNER_DSN")
    socket_path = os.getenv("COMMUNITY_CLAMD_SOCKET")
    if not dsn or not socket_path:
        print("Scanner DSN and clamd socket must be configured.", file=sys.stderr)
        return 78
    role = os.getenv("COMMUNITY_SCANNER_ROLE", "shilie_pv_attachment_scanner")
    if role not in {"shilie_pv_attachment_scanner", "shilie_attachment_scanner"}:
        return 78
    import psycopg2
    from psycopg2 import sql
    from psycopg2.extras import RealDictCursor

    from rag_tech_retriever.platform.community_scanner import scan_one

    try:
        conn = psycopg2.connect(dsn, connect_timeout=5)
        try:
            @contextmanager
            def transaction():
                with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                    cursor.execute("SET LOCAL statement_timeout = '8s'")
                    cursor.execute("SET LOCAL idle_in_transaction_session_timeout = '12s'")
                    yield cursor

            for _ in range(args.limit):
                state = scan_one(transaction, socket_path)
                print(state, flush=True)
                if state == "idle":
                    break
                if state == "pending":
                    return 75
        finally:
            conn.close()
    except (psycopg2.Error, RuntimeError):
        print("Scanner database job unsuccessful; retry later.", file=sys.stderr)
        return 75
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
