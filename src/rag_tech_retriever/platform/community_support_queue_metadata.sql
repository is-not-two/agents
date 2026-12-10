BEGIN;
-- The approver must know who receives access. This adds only queue metadata;
-- it does not grant private case reads or change support command authorization.
CREATE OR REPLACE FUNCTION community.help_support_queue_metadata(session_hash bytea,kind text,target uuid)
RETURNS TABLE(support_id uuid,support_name text,support_role text,support_status text,case_state text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 IF NOT EXISTS(SELECT FROM community.members m WHERE m.id=actor AND m.role='moderator') THEN
  RAISE EXCEPTION 'moderator required' USING ERRCODE='42501';
 END IF;
 IF kind='disputes' THEN
  RETURN QUERY SELECT NULL::uuid,NULL::text,NULL::text,NULL::text,c.state
  FROM community.help_disputes d JOIN community.help_cases c ON c.id=d.case_id
  WHERE d.id=target AND d.state='open' AND actor NOT IN(c.requester_id,c.helper_id);
 ELSIF kind='requests' THEN
  RETURN QUERY SELECT s.id,s.display_name,s.role,s.status,c.state
  FROM community.help_support_requests a JOIN community.help_cases c ON c.id=a.case_id
  JOIN community.members s ON s.id=a.support_id
  WHERE a.id=target AND a.state='pending' AND actor NOT IN(c.requester_id,c.helper_id);
 ELSIF kind='grants' THEN
  RETURN QUERY SELECT s.id,s.display_name,s.role,s.status,c.state
  FROM community.help_support_grants g JOIN community.help_cases c ON c.id=g.case_id
  JOIN community.members s ON s.id=g.support_id
  WHERE g.id=target AND g.support_id=actor AND g.can_read AND g.expires_at>statement_timestamp();
 ELSE
  RAISE EXCEPTION 'invalid queue' USING ERRCODE='22023';
 END IF;
END $$;
REVOKE ALL ON FUNCTION community.help_support_queue_metadata(bytea,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_support_queue_metadata(bytea,text,uuid) TO shilie_pvapp;
COMMIT;
