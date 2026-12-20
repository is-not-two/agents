"""Packaged preview-only community schema plan; never executes DDL at startup."""
import argparse
import re
from importlib.resources import files

MIGRATIONS = (
    "community_schema.sql",
    "community_identity.sql",
    "community_invitations.sql",
    "community_preview_grants.sql",
    "community_attachment_storage.sql",
    "community_scan_permissions.sql",
    "community_search.sql",
    "community_search_rank.sql",
    "community_feed_order.sql",
    "community_review_evidence.sql",
    "community_workspace_owner.sql",
    "community_revision.sql",
    "community_public_epoch.sql",
    "community_issue_invite.sql",
    "community_return_invite.sql",
    "community_invite_idempotency.sql",
    "community_attachment_admission.sql",
    "community_attachment_reservation.sql",
    "community_questions.sql",
    "community_question_replies.sql",
    "community_help_requests.sql",
    "community_help_work.sql",
    "community_help_notices.sql",
    "community_help_files.sql",
    "community_help_request_notices.sql",
    "community_member_admin.sql",
    "community_help_file_guard.sql",
    "community_attachment_shared_budget.sql",
    "community_help_file_access.sql",
    "community_content_policy.sql",
    "community_support_queue_metadata.sql",
    "community_admin_console.sql",
    "community_help_history.sql",
    "community_reputation.sql",
    "community_explore.sql",
    "community_member_items.sql",
)


def psql_script(*, test_database: str | None = None, target: str = "legacy") -> str:
    """Return a psql script guarded against accidental production application."""
    if target not in ("legacy", "tencent"):
        raise ValueError("unknown preview target")
    if target != "legacy" and test_database is not None:
        raise ValueError("CI database override only belongs to the legacy test profile")
    database = "shilie_full_20261125" if target == "tencent" else "shilie_preview_20261104"
    port = "5433" if target == "tencent" else "55433"
    role = "shilie_app" if target == "tencent" else "shilie_pvapp"
    if test_database is not None:
        if not re.fullmatch(r"shilie_ci_[a-f0-9]{12}", test_database):
            raise ValueError("only generated shilie_ci_<12 hex> test databases are allowed")
        database = test_database
    guard = """
DO $guard$
BEGIN
 IF current_database() <> '__EXPECTED_DATABASE__' OR current_setting('port') <> '__EXPECTED_PORT__' THEN
  RAISE EXCEPTION 'Community preview migration refuses this database/port';
 END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='__APPLICATION_ROLE__') THEN
  RAISE EXCEPTION 'Preview application role must be provisioned first';
 END IF;
END $guard$;
""".replace("__EXPECTED_DATABASE__", database).replace("__EXPECTED_PORT__", port).replace("__APPLICATION_ROLE__", role)
    chunks = [chr(92)+"set ON_ERROR_STOP on", guard]
    root = files("rag_tech_retriever.platform")
    for name in MIGRATIONS:
        source = root.joinpath(name).read_text(encoding="utf-8-sig")
        if target == "tencent":
            source = source.replace("shilie_pvapp", "shilie_app").replace("shilie_pv_attachment_scanner", "shilie_attachment_scanner")
        chunks.extend(["-- "+name, source])
    return chr(10).join(chunks)


def main() -> None:
    """List by default; --emit prints SQL without connecting to any database."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit",action="store_true",help="Print guarded SQL for psql; does not execute it.")
    parser.add_argument("--test-database", help="Explicit generated CI database; cannot name production")
    parser.add_argument("--target", choices=("legacy", "tencent"), default="legacy", help="Exact preview deployment profile; never executes SQL")
    args = parser.parse_args()
    if args.test_database and not args.emit:
        parser.error("--test-database requires --emit; this command never connects")
    if args.test_database and args.target != "legacy":
        parser.error("--test-database cannot override the Tencent preview target")
    print(psql_script(test_database=args.test_database, target=args.target) if args.emit else chr(10).join(MIGRATIONS))


if __name__ == "__main__":
    main()
