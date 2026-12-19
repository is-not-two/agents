BEGIN;
-- Count distinct verified counterparties. Never disclose names, texts or private case IDs.
CREATE OR REPLACE FUNCTION community.helper_reputation(session_hash bytea, target uuid)
RETURNS TABLE(reputation integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH proof AS (
 SELECT count(DISTINCT c.requester_id) AS n
 FROM community.help_applications a
 JOIN community.help_requests h ON h.id=a.request_id
 JOIN community.help_cases c ON c.helper_id=a.applicant_id AND c.state='accepted'
 JOIN community.members m ON m.id=c.requester_id AND m.status='active'
 WHERE a.id=target AND h.requester_id=community.help_actor(session_hash)
 AND c.requester_id<>h.requester_id AND c.requester_id<>a.applicant_id
 )
 SELECT CASE WHEN n>=3 THEN least(100,60+5*(n-3))::integer END FROM proof
$$;
REVOKE ALL ON FUNCTION community.helper_reputation(bytea,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.helper_reputation(bytea,uuid) TO shilie_pvapp;
COMMIT;
