BEGIN;
-- Only the requester can see counts from their own past collaborations.
CREATE OR REPLACE FUNCTION community.help_pair_history(session_hash bytea, target uuid)
RETURNS TABLE(accepted_cases bigint, distinct_requests bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT count(DISTINCT c.request_id) FILTER (WHERE c.state='accepted'), count(DISTINCT c.request_id)
 FROM community.help_applications a
 JOIN community.help_requests h ON h.id=a.request_id
 LEFT JOIN community.help_cases c ON c.helper_id=a.applicant_id
  AND c.requester_id=h.requester_id AND c.request_id<>h.id AND c.state IN ('accepted','cancelled')
 WHERE a.id=target AND h.requester_id=community.help_actor(session_hash)
 GROUP BY a.id
$$;
REVOKE ALL ON FUNCTION community.help_pair_history(bytea,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_pair_history(bytea,uuid) TO shilie_pvapp;
COMMIT;
