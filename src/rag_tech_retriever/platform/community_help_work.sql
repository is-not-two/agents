BEGIN;
CREATE TABLE IF NOT EXISTS community.help_messages (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),case_id uuid NOT NULL REFERENCES community.help_cases(id),
 author_id uuid NOT NULL REFERENCES community.members(id),body text NOT NULL CHECK(length(btrim(body)) BETWEEN 1 AND 8000),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS help_messages_case ON community.help_messages(case_id,created_at,id);
CREATE TABLE IF NOT EXISTS community.help_deliveries (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),case_id uuid NOT NULL REFERENCES community.help_cases(id),agreement_id uuid NOT NULL,
 author_id uuid NOT NULL REFERENCES community.members(id),ordinal integer NOT NULL CHECK(ordinal>0),
 body text NOT NULL CHECK(length(btrim(body)) BETWEEN 1 AND 12000),
 state text NOT NULL DEFAULT 'submitted' CHECK(state IN ('submitted','superseded','accepted')),
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(case_id,agreement_id) REFERENCES community.help_cases(id,agreement_id),UNIQUE(case_id,id),UNIQUE(case_id,ordinal)
);
CREATE UNIQUE INDEX IF NOT EXISTS help_one_accepted_delivery ON community.help_deliveries(case_id) WHERE state='accepted';
ALTER TABLE community.help_cases ADD COLUMN IF NOT EXISTS current_delivery_id uuid;
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.help_cases'::regclass AND conname='help_current_delivery_same_case') THEN
  ALTER TABLE community.help_cases ADD CONSTRAINT help_current_delivery_same_case FOREIGN KEY(id,current_delivery_id) REFERENCES community.help_deliveries(case_id,id);
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS community.help_revision_requests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),case_id uuid NOT NULL REFERENCES community.help_cases(id),delivery_id uuid NOT NULL,
 author_id uuid NOT NULL REFERENCES community.members(id),ordinal integer NOT NULL CHECK(ordinal>0),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),within_scope_confirmed boolean NOT NULL CHECK(within_scope_confirmed),
 created_at timestamptz NOT NULL DEFAULT now(),FOREIGN KEY(case_id,delivery_id) REFERENCES community.help_deliveries(case_id,id),
 UNIQUE(case_id,delivery_id),UNIQUE(case_id,ordinal)
);
CREATE TABLE IF NOT EXISTS community.help_terminations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),case_id uuid NOT NULL REFERENCES community.help_cases(id),
 author_id uuid NOT NULL REFERENCES community.members(id),reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','confirmed','rejected','withdrawn','expired','superseded')),
 response_actor_id uuid REFERENCES community.members(id),response_reason text NOT NULL DEFAULT '' CHECK(length(response_reason)<=2000),
 expires_at timestamptz NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),CHECK(expires_at>created_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS help_termination_one_pending ON community.help_terminations(case_id) WHERE state='pending';
CREATE TABLE IF NOT EXISTS community.help_disputes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),case_id uuid NOT NULL REFERENCES community.help_cases(id),
 author_id uuid NOT NULL REFERENCES community.members(id),reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),
 state text NOT NULL DEFAULT 'open' CHECK(state IN ('open','resumed','cancelled')),
 resolution_actor_id uuid REFERENCES community.members(id),resolution_reason text CHECK(length(btrim(resolution_reason)) BETWEEN 1 AND 2000),
 created_at timestamptz NOT NULL DEFAULT now(),resolved_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS help_dispute_one_open ON community.help_disputes(case_id) WHERE state='open';

-- A moderator is not automatically support. A second independent moderator must
-- grant a narrow, time-limited case permission. No raw table grants to the app.
CREATE TABLE IF NOT EXISTS community.help_support_requests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),case_id uuid NOT NULL REFERENCES community.help_cases(id),
 support_id uuid NOT NULL REFERENCES community.members(id),reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','approved','rejected')),
 decided_by uuid REFERENCES community.members(id),decision_reason text CHECK(length(btrim(decision_reason)) BETWEEN 1 AND 2000),decided_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS help_support_one_request ON community.help_support_requests(case_id,support_id) WHERE state='pending';
CREATE TABLE IF NOT EXISTS community.help_support_grants (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),access_request_id uuid NOT NULL UNIQUE REFERENCES community.help_support_requests(id),
 case_id uuid NOT NULL REFERENCES community.help_cases(id),support_id uuid NOT NULL REFERENCES community.members(id),
 granted_by uuid NOT NULL REFERENCES community.members(id),can_read boolean NOT NULL,can_resolve boolean NOT NULL,
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),expires_at timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),CHECK(support_id<>granted_by),CHECK(expires_at>created_at),CHECK(can_read OR can_resolve)
);
CREATE INDEX IF NOT EXISTS help_support_grants_actor ON community.help_support_grants(support_id,case_id,expires_at);

CREATE OR REPLACE FUNCTION community.help_case_read_actor(session_hash bytea,target uuid) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 IF NOT EXISTS(SELECT FROM community.help_cases c WHERE c.id=target AND (actor IN(c.requester_id,c.helper_id) OR EXISTS(
  SELECT FROM community.help_support_grants g JOIN community.members m ON m.id=g.support_id
  WHERE g.case_id=c.id AND g.support_id=actor AND g.can_read AND g.expires_at>statement_timestamp() AND m.role='moderator'))) THEN
  RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002';
 END IF;
 RETURN actor;
END $$;

CREATE OR REPLACE FUNCTION community.help_case_command(session_hash bytea,command text,target uuid,expected integer,req uuid,payload jsonb,termination_hours integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;parent uuid;h community.help_requests%ROWTYPE;c community.help_cases%ROWTYPE;
 fingerprint text;previous community.help_operations%ROWTYPE;old_version integer;request_old_version integer;
 event_id bigint;message_id uuid;new_delivery uuid;d community.help_deliveries%ROWTYPE;t community.help_terminations%ROWTYPE;
 v_reason text:='';count_revisions integer;max_revisions integer;ordinal integer;kind text;result jsonb;
BEGIN
 actor:=community.help_actor(session_hash);
 IF req IS NULL OR target IS NULL OR expected IS NULL OR expected<1 OR jsonb_typeof(payload) IS DISTINCT FROM 'object' OR octet_length(payload::text)>65536
 OR termination_hours IS NULL OR termination_hours NOT BETWEEN 1 AND 168
 OR command IS NULL OR command NOT IN ('message','deliver','revise','accept_delivery','dispute','termination_request','termination_confirm','termination_reject','termination_withdraw','resolve') THEN
  RAISE EXCEPTION 'invalid case command' USING ERRCODE='22023';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||req::text,0));
 SELECT p.request_id INTO parent FROM community.help_cases p WHERE p.id=target AND (actor IN(p.requester_id,p.helper_id) OR command='resolve' AND EXISTS(
  SELECT FROM community.help_support_grants g JOIN community.members m ON m.id=g.support_id
  WHERE g.case_id=p.id AND g.support_id=actor AND g.can_resolve AND g.expires_at>clock_timestamp() AND m.role='moderator'));
 IF parent IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 SELECT p.* INTO h FROM community.help_requests p WHERE p.id=parent FOR UPDATE;
 SELECT p.* INTO c FROM community.help_cases p WHERE p.id=target FOR UPDATE;
 IF command='resolve' AND NOT EXISTS(SELECT FROM community.help_support_grants g JOIN community.members m ON m.id=g.support_id
  WHERE g.case_id=c.id AND g.support_id=actor AND g.can_resolve AND g.expires_at>clock_timestamp() AND m.role='moderator') THEN
  RAISE EXCEPTION 'resolution grant expired' USING ERRCODE='P0002';
 END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array('case:'||command,target,expected,payload)::text,'UTF8')),'hex');
 SELECT o.* INTO previous FROM community.help_operations o WHERE o.actor_id=actor AND o.request_key=req;
 IF previous.actor_id IS NOT NULL THEN
  IF previous.fingerprint<>fingerprint THEN RAISE EXCEPTION 'operation key conflict' USING ERRCODE='23505'; END IF;
  RETURN previous.result||jsonb_build_object('replayed',true);
 END IF;
 IF c.version<>expected THEN RAISE EXCEPTION 'stale case' USING ERRCODE='40001'; END IF;
 old_version:=c.version;request_old_version:=h.version;
 SELECT p.* INTO t FROM community.help_terminations p WHERE p.case_id=c.id AND p.state='pending' FOR UPDATE;
 IF command IN ('deliver','revise','accept_delivery') AND t.id IS NOT NULL THEN RAISE EXCEPTION 'termination pending' USING ERRCODE='40001'; END IF;
 IF command IN ('message','deliver','dispute','termination_request') AND c.state NOT IN ('active','submitted','disputed') THEN
  RAISE EXCEPTION 'work not active' USING ERRCODE='40001';
 END IF;
 IF command='message' THEN
  INSERT INTO community.help_messages(case_id,author_id,body) VALUES(c.id,actor,payload->>'body') RETURNING id INTO message_id;
  kind:='message_sent';
 ELSIF command='deliver' THEN
  IF c.helper_id<>actor THEN RAISE EXCEPTION 'helper only' USING ERRCODE='42501'; END IF;
  IF c.state<>'active' OR (payload->>'agreement_id')::uuid IS DISTINCT FROM c.agreement_id THEN RAISE EXCEPTION 'delivery not allowed' USING ERRCODE='40001'; END IF;
  -- The next file migration replaces this fail-closed gate. No unchecked file ID
  -- is accepted in a delivery while private scanning/authorization is unfinished.
  IF jsonb_typeof(payload->'file_ids') IS DISTINCT FROM 'array' OR jsonb_array_length(payload->'file_ids')<>0 THEN
   RAISE EXCEPTION 'file delivery not enabled' USING ERRCODE='40001';
  END IF;
  SELECT coalesce(max(p.ordinal),0)+1 INTO ordinal FROM community.help_deliveries p WHERE p.case_id=c.id;
  UPDATE community.help_deliveries SET state='superseded' WHERE id=c.current_delivery_id AND state='submitted';
  INSERT INTO community.help_deliveries(case_id,agreement_id,author_id,ordinal,body) VALUES(c.id,c.agreement_id,actor,ordinal,payload->>'body') RETURNING id INTO new_delivery;
  UPDATE community.help_cases SET state='submitted',current_delivery_id=new_delivery WHERE id=c.id;
  kind:='delivery_submitted';
 ELSIF command IN ('revise','accept_delivery') THEN
  IF actor<>c.requester_id THEN RAISE EXCEPTION 'requester only' USING ERRCODE='42501'; END IF;
  SELECT p.* INTO d FROM community.help_deliveries p WHERE p.case_id=c.id AND p.id=(payload->>'delivery_id')::uuid FOR UPDATE;
  IF c.state<>'submitted' OR d.id IS NULL OR d.id IS DISTINCT FROM c.current_delivery_id OR d.state<>'submitted' THEN
   RAISE EXCEPTION 'not current delivery' USING ERRCODE='40001';
  END IF;
  IF command='revise' THEN
   v_reason:=payload->>'reason';
   IF payload->>'within_scope_confirmed' IS DISTINCT FROM 'true' THEN RAISE EXCEPTION 'scope confirmation required' USING ERRCODE='22023'; END IF;
   SELECT count(*) INTO count_revisions FROM community.help_revision_requests r WHERE r.case_id=c.id;
   SELECT a.max_revisions INTO max_revisions FROM community.help_agreements a WHERE a.id=c.agreement_id;
   IF count_revisions>=max_revisions THEN RAISE EXCEPTION 'revision limit' USING ERRCODE='40001'; END IF;
   INSERT INTO community.help_revision_requests(case_id,delivery_id,author_id,ordinal,reason,within_scope_confirmed)
   VALUES(c.id,d.id,actor,count_revisions+1,v_reason,true);
   UPDATE community.help_deliveries SET state='superseded' WHERE id=d.id;
   UPDATE community.help_cases SET state='active' WHERE id=c.id;
   kind:='revision_requested';
  ELSE
   IF (payload->>'agreement_id')::uuid IS DISTINCT FROM c.agreement_id OR payload->>'verified' IS DISTINCT FROM 'true' THEN
    RAISE EXCEPTION 'acceptance confirmation required' USING ERRCODE='22023';
   END IF;
   UPDATE community.help_deliveries SET state='accepted' WHERE id=d.id;
   UPDATE community.help_cases SET state='accepted' WHERE id=c.id;
   UPDATE community.help_requests SET state='completed',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
   kind:='delivery_accepted';
  END IF;
 ELSIF command='termination_request' THEN
  IF c.state NOT IN ('active','submitted') OR t.id IS NOT NULL THEN RAISE EXCEPTION 'cannot request termination' USING ERRCODE='40001'; END IF;
  v_reason:=payload->>'reason';
  INSERT INTO community.help_terminations(case_id,author_id,reason,expires_at) VALUES(c.id,actor,v_reason,now()+make_interval(hours=>termination_hours));
  kind:='termination_requested';
 ELSIF command IN ('termination_confirm','termination_reject','termination_withdraw') THEN
  v_reason:=coalesce(payload->>'reason','');
  IF c.state NOT IN ('active','submitted') OR t.id IS NULL OR t.id IS DISTINCT FROM (payload->>'termination_request_id')::uuid OR t.expires_at<=clock_timestamp() THEN
   RAISE EXCEPTION 'termination request not pending' USING ERRCODE='40001';
  END IF;
  IF command='termination_withdraw' AND t.author_id<>actor OR command<>'termination_withdraw' AND t.author_id=actor THEN
   RAISE EXCEPTION 'different party required' USING ERRCODE='42501';
  END IF;
  IF command='termination_reject' AND length(btrim(v_reason)) NOT BETWEEN 1 AND 2000 THEN RAISE EXCEPTION 'reason required' USING ERRCODE='22023'; END IF;
  UPDATE community.help_terminations SET state=CASE command WHEN 'termination_confirm' THEN 'confirmed' WHEN 'termination_reject' THEN 'rejected' ELSE 'withdrawn' END,
   response_actor_id=actor,response_reason=v_reason WHERE id=t.id;
  IF command='termination_confirm' THEN
   UPDATE community.help_cases SET state='cancelled' WHERE id=c.id;
   UPDATE community.help_requests SET state='cancelled',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
  END IF;
  kind:=command;
 ELSIF command='dispute' THEN
  IF c.state NOT IN ('active','submitted') THEN RAISE EXCEPTION 'cannot dispute' USING ERRCODE='40001'; END IF;
  v_reason:=payload->>'reason';
  UPDATE community.help_terminations SET state='superseded',response_actor_id=actor,response_reason='Dispute opened' WHERE id=t.id;
  INSERT INTO community.help_disputes(case_id,author_id,reason) VALUES(c.id,actor,v_reason);
  UPDATE community.help_cases SET state='disputed' WHERE id=c.id;
  kind:='dispute_opened';
 ELSIF command='resolve' THEN
  IF NOT EXISTS(SELECT FROM community.help_support_grants g JOIN community.members m ON m.id=g.support_id
   WHERE g.case_id=c.id AND g.support_id=actor AND g.can_resolve AND g.expires_at>clock_timestamp() AND m.role='moderator') THEN
   RAISE EXCEPTION 'resolution grant required' USING ERRCODE='42501';
  END IF;
  v_reason:=payload->>'reason';
  IF c.state<>'disputed' OR payload->>'outcome' NOT IN ('resume','cancel') OR payload->>'outcome' IS NULL OR length(btrim(coalesce(v_reason,''))) NOT BETWEEN 1 AND 2000 THEN
   RAISE EXCEPTION 'invalid resolution' USING ERRCODE='40001';
  END IF;
  UPDATE community.help_disputes SET state=CASE WHEN payload->>'outcome'='resume' THEN 'resumed' ELSE 'cancelled' END,
   resolution_actor_id=actor,resolution_reason=v_reason,resolved_at=now() WHERE case_id=c.id AND state='open';
  IF NOT FOUND THEN RAISE EXCEPTION 'missing dispute' USING ERRCODE='40001'; END IF;
  UPDATE community.help_deliveries SET state='superseded' WHERE id=c.current_delivery_id AND state='submitted';
  UPDATE community.help_cases SET state=CASE WHEN payload->>'outcome'='resume' THEN 'active' ELSE 'cancelled' END,current_delivery_id=NULL WHERE id=c.id;
  IF payload->>'outcome'='cancel' THEN
   UPDATE community.help_requests SET state='cancelled',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
  END IF;
  kind:='dispute_'||(payload->>'outcome');
 END IF;
 UPDATE community.help_cases SET version=version+1,updated_at=now() WHERE id=c.id RETURNING * INTO c;
 INSERT INTO community.help_case_events(case_id,actor_id,kind,old_version,new_version,reason) VALUES(c.id,actor,kind,old_version,c.version,coalesce(v_reason,'')) RETURNING id INTO event_id;
 INSERT INTO community.help_notifications(event_id,recipient_id) SELECT event_id,recipient FROM (VALUES(c.requester_id),(c.helper_id)) AS parties(recipient) WHERE recipient<>actor;
 IF h.version>request_old_version THEN
  INSERT INTO community.help_request_events(request_id,actor_id,kind,old_version,new_version,reason) VALUES(h.id,actor,kind,request_old_version,h.version,coalesce(v_reason,''));
 END IF;
 result:=jsonb_build_object('id',c.id,'version',c.version,'state',c.state,'delivery_id',c.current_delivery_id,'message_id',message_id,'replayed',false);
 INSERT INTO community.help_operations(actor_id,request_key,fingerprint,result) VALUES(actor,req,fingerprint,result);
 RETURN result;
END $$;

CREATE OR REPLACE FUNCTION community.help_case_work_view(session_hash bytea,target uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;c community.help_cases%ROWTYPE;base jsonb;agreement jsonb;
BEGIN
 actor:=community.help_case_read_actor(session_hash,target);
 SELECT p.* INTO c FROM community.help_cases p WHERE p.id=target;
 IF actor IN(c.requester_id,c.helper_id) THEN base:=community.help_case_view(session_hash,target);
 ELSE
  SELECT jsonb_build_object('id',a.id,'deliverables',a.deliverables,'acceptance_criteria',a.acceptance_criteria,'excluded_scope',a.excluded_scope,'deadline_at',a.deadline_at,'max_revisions',a.max_revisions)
  INTO agreement FROM community.help_agreements a WHERE a.id=c.agreement_id;
  SELECT jsonb_build_object('id',c.id,'request_id',h.id,'title',h.title,'summary',h.summary,'private_context',h.private_context,'state',c.state,'version',c.version,'agreement',agreement,
   'viewer_role','support','requester_name',(SELECT m.display_name FROM community.members m WHERE m.id=c.requester_id),'helper_name',(SELECT m.display_name FROM community.members m WHERE m.id=c.helper_id),
   'acceptances',(SELECT count(*) FROM community.help_agreement_acceptances a WHERE a.agreement_id=c.agreement_id)) INTO base FROM community.help_requests h WHERE h.id=c.request_id;
 END IF;
 RETURN base||jsonb_build_object('request_visibility',(SELECT h.visibility FROM community.help_requests h WHERE h.id=c.request_id),
  'revision_count',(SELECT count(*) FROM community.help_revision_requests r WHERE r.case_id=c.id),
  'current_delivery',(SELECT jsonb_build_object('id',d.id,'body',d.body,'ordinal',d.ordinal,'state',d.state,'created_at',d.created_at,'agreement_id',d.agreement_id) FROM community.help_deliveries d WHERE d.id=c.current_delivery_id),
  'pending_termination',(SELECT jsonb_build_object('id',t.id,'reason',t.reason,'viewer_is_author',t.author_id=actor,'expires_at',t.expires_at) FROM community.help_terminations t WHERE t.case_id=c.id AND t.state='pending'),
  'dispute',(SELECT jsonb_build_object('id',d.id,'reason',d.reason,'created_at',d.created_at) FROM community.help_disputes d WHERE d.case_id=c.id AND d.state='open'),
  'can_resolve',EXISTS(SELECT FROM community.help_support_grants g WHERE g.case_id=c.id AND g.support_id=actor AND g.can_resolve AND g.expires_at>statement_timestamp()));
END $$;
CREATE OR REPLACE FUNCTION community.help_messages_page(session_hash bytea,target uuid,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,body text,author_name text,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM community.help_case_read_actor(session_hash,target);
 RETURN QUERY SELECT m.id,m.body,a.display_name,m.created_at FROM community.help_messages m JOIN community.members a ON a.id=m.author_id
 WHERE m.case_id=target AND (before_at IS NULL OR (m.created_at,m.id)>(before_at,before_id)) ORDER BY m.created_at,m.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.help_deliveries_page(session_hash bytea,target uuid,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,body text,ordinal integer,state text,agreement_id uuid,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM community.help_case_read_actor(session_hash,target);
 RETURN QUERY SELECT d.id,d.body,d.ordinal,d.state,d.agreement_id,d.created_at FROM community.help_deliveries d
 WHERE d.case_id=target AND (before_at IS NULL OR (d.created_at,d.id)<(before_at,before_id)) ORDER BY d.created_at DESC,d.id DESC LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.help_work_events(session_hash bytea,target uuid,before_at timestamptz,before_id bigint)
RETURNS TABLE(id bigint,kind text,reason text,new_version integer,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM community.help_case_read_actor(session_hash,target);
 RETURN QUERY SELECT e.id,e.kind,e.reason,e.new_version,e.created_at FROM community.help_case_events e
 WHERE e.case_id=target AND (before_at IS NULL OR (e.created_at,e.id)>(before_at,before_id)) ORDER BY e.created_at,e.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.help_support_command(session_hash bytea,command text,target uuid,expected integer,req uuid,payload jsonb,grant_hours integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;parent uuid;c community.help_cases%ROWTYPE;a community.help_support_requests%ROWTYPE;
 previous community.help_operations%ROWTYPE;fingerprint text;result jsonb;grant_id uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 IF NOT EXISTS(SELECT FROM community.members m WHERE m.id=actor AND m.role='moderator') THEN RAISE EXCEPTION 'moderator required' USING ERRCODE='42501'; END IF;
 IF command IS NULL OR command NOT IN ('request','decide') OR target IS NULL OR req IS NULL OR expected IS NULL OR expected<1
 OR jsonb_typeof(payload) IS DISTINCT FROM 'object' OR octet_length(payload::text)>10000 OR grant_hours IS NULL OR grant_hours NOT BETWEEN 1 AND 24 THEN
  RAISE EXCEPTION 'invalid support command' USING ERRCODE='22023';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||req::text,0));
 IF command='request' THEN parent:=target; ELSE SELECT r.case_id INTO parent FROM community.help_support_requests r WHERE r.id=target; END IF;
 SELECT p.* INTO c FROM community.help_cases p WHERE p.id=parent;
 IF c.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 PERFORM 1 FROM community.help_requests h WHERE h.id=c.request_id FOR UPDATE;
 SELECT p.* INTO c FROM community.help_cases p WHERE p.id=parent FOR UPDATE;
 IF actor IN(c.requester_id,c.helper_id) THEN RAISE EXCEPTION 'independent support required' USING ERRCODE='42501'; END IF;
 IF command='decide' THEN
  SELECT r.* INTO a FROM community.help_support_requests r WHERE r.id=target FOR UPDATE;
  IF a.support_id=actor THEN RAISE EXCEPTION 'no self approval' USING ERRCODE='42501'; END IF;
 END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array('support:'||command,target,expected,payload)::text,'UTF8')),'hex');
 SELECT o.* INTO previous FROM community.help_operations o WHERE o.actor_id=actor AND o.request_key=req;
 IF previous.actor_id IS NOT NULL THEN
  IF previous.fingerprint<>fingerprint THEN RAISE EXCEPTION 'operation key conflict' USING ERRCODE='23505'; END IF;
  RETURN previous.result||jsonb_build_object('replayed',true);
 END IF;
 IF c.version<>expected OR c.state<>'disputed' THEN RAISE EXCEPTION 'stale dispute' USING ERRCODE='40001'; END IF;
 IF length(btrim(coalesce(payload->>'reason',''))) NOT BETWEEN 1 AND 2000 THEN RAISE EXCEPTION 'reason required' USING ERRCODE='22023'; END IF;
 IF command='request' THEN
  INSERT INTO community.help_support_requests(case_id,support_id,reason) VALUES(c.id,actor,payload->>'reason') RETURNING * INTO a;
 ELSE
  IF a.state<>'pending' OR payload->>'approve' IS NULL OR payload->>'approve' NOT IN ('true','false') OR payload->>'permission' IS NULL OR payload->>'permission' NOT IN ('read','resolve') THEN
   RAISE EXCEPTION 'invalid decision' USING ERRCODE='40001';
  END IF;
  IF (payload->>'approve')::boolean THEN
   INSERT INTO community.help_support_grants(access_request_id,case_id,support_id,granted_by,can_read,can_resolve,reason,expires_at)
   VALUES(a.id,c.id,a.support_id,actor,true,payload->>'permission'='resolve',payload->>'reason',now()+make_interval(hours=>grant_hours)) RETURNING id INTO grant_id;
  END IF;
  UPDATE community.help_support_requests SET state=CASE WHEN (payload->>'approve')::boolean THEN 'approved' ELSE 'rejected' END,
   decided_by=actor,decision_reason=payload->>'reason',decided_at=now() WHERE id=a.id RETURNING * INTO a;
 END IF;
 result:=jsonb_build_object('id',a.id,'case_id',c.id,'state',a.state,'version',c.version,'grant_id',grant_id,'replayed',false);
 INSERT INTO community.help_operations(actor_id,request_key,fingerprint,result) VALUES(actor,req,fingerprint,result);
 RETURN result;
END $$;
CREATE OR REPLACE FUNCTION community.help_support_queue(session_hash bytea,kind text,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,case_id uuid,title text,case_version integer,state text,reason text,viewer_is_requester boolean,expires_at timestamptz,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 IF NOT EXISTS(SELECT FROM community.members m WHERE m.id=actor AND m.role='moderator') THEN RAISE EXCEPTION 'moderator required' USING ERRCODE='42501'; END IF;
 IF kind='disputes' THEN
  RETURN QUERY SELECT d.id,c.id,CASE WHEN h.visibility='public' THEN h.title ELSE '不公开的协作' END,c.version,d.state,NULL::text,false,NULL::timestamptz,d.created_at
  FROM community.help_disputes d JOIN community.help_cases c ON c.id=d.case_id JOIN community.help_requests h ON h.id=c.request_id
  WHERE d.state='open' AND actor NOT IN(c.requester_id,c.helper_id) AND (before_at IS NULL OR (d.created_at,d.id)<(before_at,before_id))
  ORDER BY d.created_at DESC,d.id DESC LIMIT 21;
 ELSIF kind='requests' THEN
  RETURN QUERY SELECT a.id,c.id,CASE WHEN h.visibility='public' THEN h.title ELSE '不公开的协作' END,c.version,a.state,a.reason,a.support_id=actor,NULL::timestamptz,a.created_at
  FROM community.help_support_requests a JOIN community.help_cases c ON c.id=a.case_id JOIN community.help_requests h ON h.id=c.request_id
  WHERE a.state='pending' AND actor NOT IN(c.requester_id,c.helper_id) AND (before_at IS NULL OR (a.created_at,a.id)<(before_at,before_id))
  ORDER BY a.created_at DESC,a.id DESC LIMIT 21;
 ELSIF kind='grants' THEN
  RETURN QUERY SELECT g.id,c.id,h.title,c.version,CASE WHEN g.can_resolve THEN 'resolve' ELSE 'read' END,NULL::text,true,g.expires_at,g.created_at
  FROM community.help_support_grants g JOIN community.help_cases c ON c.id=g.case_id JOIN community.help_requests h ON h.id=c.request_id
  WHERE g.support_id=actor AND g.can_read AND g.expires_at>statement_timestamp() AND (before_at IS NULL OR (g.created_at,g.id)<(before_at,before_id))
  ORDER BY g.created_at DESC,g.id DESC LIMIT 21;
 ELSE RAISE EXCEPTION 'invalid queue' USING ERRCODE='22023';
 END IF;
END $$;
-- An acknowledged operation remains confirmable if the content policy changes
-- between commit and retry. Check actor/object scope and the exact payload first;
-- a new request must still pass the current policy before any write.
CREATE OR REPLACE FUNCTION community.help_operation_probe(session_hash bytea,command text,target uuid,expected integer,req uuid,payload jsonb)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;stored community.help_operations%ROWTYPE;fingerprint text;
BEGIN
 actor:=community.help_actor(session_hash);
 IF command IS NULL OR command NOT IN ('create','edit','apply','update_application','case:message','case:deliver') OR req IS NULL THEN
  RAISE EXCEPTION 'invalid probe' USING ERRCODE='22023';
 END IF;
 IF command='edit' AND NOT EXISTS(SELECT FROM community.help_requests h WHERE h.id=target AND h.requester_id=actor)
 OR command='update_application' AND NOT EXISTS(SELECT FROM community.help_applications a WHERE a.id=target AND a.applicant_id=actor)
 OR command IN ('case:message','case:deliver') AND NOT EXISTS(SELECT FROM community.help_cases c WHERE c.id=target AND actor IN(c.requester_id,c.helper_id)) THEN
  RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002';
 END IF;
 IF command='apply' THEN
  IF NOT EXISTS(SELECT FROM community.help_requests h WHERE h.id=target AND h.visibility='public') THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
  IF EXISTS(SELECT FROM community.help_requests h WHERE h.id=target AND h.requester_id=actor) THEN RAISE EXCEPTION 'self application' USING ERRCODE='42501'; END IF;
 END IF;
 SELECT o.* INTO stored FROM community.help_operations o WHERE o.actor_id=actor AND o.request_key=req;
 IF stored.actor_id IS NULL THEN RETURN NULL; END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(command,target,expected,payload)::text,'UTF8')),'hex');
 IF fingerprint<>stored.fingerprint THEN RAISE EXCEPTION 'operation key conflict' USING ERRCODE='23505'; END IF;
 RETURN stored.result||jsonb_build_object('replayed',true);
END $$;
CREATE OR REPLACE FUNCTION community.question_submission_probe(session_hash bytea,req uuid,heading text,content text)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;q community.questions%ROWTYPE;fingerprint text;
BEGIN
 actor:=community.help_actor(session_hash);
 SELECT p.* INTO q FROM community.questions p WHERE p.author_id=actor AND p.request_id=req;
 IF q.id IS NULL THEN RETURN NULL; END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(heading,content)::text,'UTF8')),'hex');
 IF fingerprint<>q.submission_hash THEN RAISE EXCEPTION 'request conflict' USING ERRCODE='23505'; END IF;
 RETURN jsonb_build_object('id',q.id,'version',q.version,'visibility',q.visibility,'replayed',true,'code',CASE WHEN q.visibility='pending' THEN 'content_review_required' ELSE 'submitted' END);
END $$;
CREATE OR REPLACE FUNCTION community.question_reply_probe(session_hash bytea,target uuid,req uuid,content text)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;r community.question_replies%ROWTYPE;fingerprint text;
BEGIN
 actor:=community.help_actor(session_hash);
 IF NOT EXISTS(SELECT FROM community.questions q WHERE q.id=target AND q.visibility='public') THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 SELECT p.* INTO r FROM community.question_replies p WHERE p.author_id=actor AND p.request_id=req;
 IF r.id IS NULL THEN RETURN NULL; END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(target,content)::text,'UTF8')),'hex');
 IF fingerprint<>r.submission_hash THEN RAISE EXCEPTION 'request conflict' USING ERRCODE='23505'; END IF;
 RETURN jsonb_build_object('id',r.id,'version',r.version,'visibility',r.visibility,'replayed',true,'code','reply_review_required');
END $$;
REVOKE ALL ON community.help_messages,community.help_deliveries,community.help_revision_requests,community.help_terminations,community.help_disputes,
 community.help_support_requests,community.help_support_grants FROM PUBLIC,shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_case_read_actor(bytea,uuid) FROM PUBLIC,shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_operation_probe(bytea,text,uuid,integer,uuid,jsonb),community.question_submission_probe(bytea,uuid,text,text),community.question_reply_probe(bytea,uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_operation_probe(bytea,text,uuid,integer,uuid,jsonb),community.question_submission_probe(bytea,uuid,text,text),community.question_reply_probe(bytea,uuid,uuid,text) TO shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_support_command(bytea,text,uuid,integer,uuid,jsonb,integer),community.help_support_queue(bytea,text,timestamptz,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_support_command(bytea,text,uuid,integer,uuid,jsonb,integer),community.help_support_queue(bytea,text,timestamptz,uuid) TO shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_case_command(bytea,text,uuid,integer,uuid,jsonb,integer),community.help_case_work_view(bytea,uuid),
 community.help_messages_page(bytea,uuid,timestamptz,uuid),community.help_deliveries_page(bytea,uuid,timestamptz,uuid),community.help_work_events(bytea,uuid,timestamptz,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_case_command(bytea,text,uuid,integer,uuid,jsonb,integer),community.help_case_work_view(bytea,uuid),
 community.help_messages_page(bytea,uuid,timestamptz,uuid),community.help_deliveries_page(bytea,uuid,timestamptz,uuid),community.help_work_events(bytea,uuid,timestamptz,bigint) TO shilie_pvapp;
COMMIT;
