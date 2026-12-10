-- Step 23: private case notifications and pending-termination expiry.
-- Notifications are per-recipient projections of case events; recipient rows never
-- leak the other party's private context. Expiry never accepts work or moves money.
BEGIN;
CREATE OR REPLACE FUNCTION community.help_notifications_page(session_hash bytea,before_at timestamptz,before_id bigint)
RETURNS TABLE(id bigint,case_id uuid,kind text,reason text,new_version integer,title text,case_state text,visibility text,read_at timestamptz,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 RETURN QUERY
 SELECT n.id,c.id,e.kind,e.reason,e.new_version,
  CASE WHEN h.visibility='public' THEN h.title ELSE '不公开的协作' END,
  c.state,h.visibility,n.read_at,n.created_at
 FROM community.help_notifications n
 JOIN community.help_case_events e ON e.id=n.event_id
 JOIN community.help_cases c ON c.id=e.case_id
 JOIN community.help_requests h ON h.id=c.request_id
 WHERE n.recipient_id=actor
 AND (before_at IS NULL OR (n.created_at,n.id)<(before_at,before_id))
 ORDER BY n.created_at DESC,n.id DESC LIMIT 21;
END $$;

CREATE OR REPLACE FUNCTION community.help_notifications_unread(session_hash bytea) RETURNS integer
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 RETURN (SELECT count(*)::integer FROM community.help_notifications n WHERE n.recipient_id=actor AND n.read_at IS NULL);
END $$;

-- Marking read is idempotent per request key; a replay after the first write must
-- return the stored result rather than a new timestamp.
CREATE OR REPLACE FUNCTION community.help_notification_read(session_hash bytea,target bigint,req uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;fingerprint text;previous community.help_operations%ROWTYPE;read_stamp timestamptz;result jsonb;
BEGIN
 actor:=community.help_actor(session_hash);
 IF target IS NULL OR target<1 OR req IS NULL THEN RAISE EXCEPTION 'invalid notification read' USING ERRCODE='22023'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||req::text,0));
 fingerprint:=encode(sha256(convert_to(jsonb_build_array('notification:read',target)::text,'UTF8')),'hex');
 SELECT o.* INTO previous FROM community.help_operations o WHERE o.actor_id=actor AND o.request_key=req;
 IF previous.actor_id IS NOT NULL THEN
  IF previous.fingerprint<>fingerprint THEN RAISE EXCEPTION 'operation key conflict' USING ERRCODE='23505'; END IF;
  RETURN previous.result||jsonb_build_object('replayed',true);
 END IF;
 UPDATE community.help_notifications SET read_at=coalesce(read_at,clock_timestamp())
 WHERE id=target AND recipient_id=actor RETURNING read_at INTO read_stamp;
 IF read_stamp IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 result:=jsonb_build_object('id',target,'read_at',read_stamp,'replayed',false);
 INSERT INTO community.help_operations(actor_id,request_key,fingerprint,result) VALUES(actor,req,fingerprint,result);
 RETURN result;
END $$;

-- A pending termination that reached its deadline must stop blocking delivery or
-- revision; it is marked expired, never auto-confirmed. Single statement so no
-- request/case lock is held while another party confirms.
CREATE OR REPLACE FUNCTION community.help_expire_case(target uuid) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE changed integer;
BEGIN
 IF target IS NULL THEN RETURN 0; END IF;
 UPDATE community.help_terminations SET state='expired'
 WHERE case_id=target AND state='pending' AND expires_at<=clock_timestamp();
 GET DIAGNOSTICS changed=ROW_COUNT;
 RETURN changed;
END $$;

-- Bounded maintenance sweep for cases nobody opened; no case row is locked, so a
-- concurrent confirmation still wins by updating the same termination row first.
CREATE OR REPLACE FUNCTION community.help_expire_terminations(max_rows integer)
RETURNS TABLE(termination_id uuid,case_id uuid,expired_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE candidate record;changed integer;stamp timestamptz;
BEGIN
 IF max_rows IS NULL OR max_rows NOT BETWEEN 1 AND 500 THEN RAISE EXCEPTION 'invalid sweep size' USING ERRCODE='22023'; END IF;
 FOR candidate IN
  SELECT t.id,t.case_id FROM community.help_terminations t
  WHERE t.state='pending' AND t.expires_at<=clock_timestamp()
  ORDER BY t.expires_at,t.id LIMIT max_rows
 LOOP
  UPDATE community.help_terminations SET state='expired'
  WHERE id=candidate.id AND state='pending' AND expires_at<=clock_timestamp();
  GET DIAGNOSTICS changed=ROW_COUNT;
  IF changed=1 THEN
   stamp:=clock_timestamp();
   termination_id:=candidate.id;case_id:=candidate.case_id;expired_at:=stamp;
   RETURN NEXT;
  END IF;
 END LOOP;
END $$;

REVOKE ALL ON community.help_notifications,community.help_terminations FROM PUBLIC,shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_notifications_page(bytea,timestamptz,bigint),community.help_notifications_unread(bytea),
 community.help_notification_read(bytea,bigint,uuid),community.help_expire_case(uuid),community.help_expire_terminations(integer) FROM PUBLIC,shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.help_notifications_page(bytea,timestamptz,bigint),community.help_notifications_unread(bytea),
 community.help_notification_read(bytea,bigint,uuid),community.help_expire_case(uuid),community.help_expire_terminations(integer) TO shilie_pvapp;
COMMIT;
