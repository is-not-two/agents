BEGIN;
-- Free collaboration only. No monetary amount, wallet, settlement or paid mode.
CREATE TABLE IF NOT EXISTS community.help_requests (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 requester_id uuid NOT NULL REFERENCES community.members(id),
 title text NOT NULL CHECK(length(btrim(title)) BETWEEN 1 AND 120),
 summary text NOT NULL CHECK(length(btrim(summary)) BETWEEN 1 AND 8000),
 private_context text NOT NULL DEFAULT '' CHECK(length(private_context)<=12000),
 category text NOT NULL CHECK(length(btrim(category)) BETWEEN 1 AND 40),
 service_kind text NOT NULL CHECK(service_kind IN ('diagnosis','guidance','delivery')),
 mode text NOT NULL DEFAULT 'free' CHECK(mode='free'),
 state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','open','assigned','completed','cancelled')),
 visibility text NOT NULL DEFAULT 'pending' CHECK(visibility IN ('pending','public','hidden')),
 version integer NOT NULL DEFAULT 1 CHECK(version>0),
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(id,requester_id)
);
CREATE INDEX IF NOT EXISTS help_request_feed ON community.help_requests(created_at DESC,id DESC) WHERE visibility='public';
CREATE INDEX IF NOT EXISTS help_request_owner ON community.help_requests(requester_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS help_request_review ON community.help_requests(created_at,id) WHERE state='open' AND visibility='pending';
CREATE TABLE IF NOT EXISTS community.help_applications (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),request_id uuid NOT NULL REFERENCES community.help_requests(id),
 applicant_id uuid NOT NULL REFERENCES community.members(id),
 approach text NOT NULL CHECK(length(btrim(approach)) BETWEEN 1 AND 4000),
 estimate text NOT NULL CHECK(length(btrim(estimate)) BETWEEN 1 AND 400),
 state text NOT NULL DEFAULT 'active' CHECK(state IN ('active','withdrawn','selected','not_selected')),
 version integer NOT NULL DEFAULT 1 CHECK(version>0),
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(request_id,applicant_id),UNIQUE(request_id,id),UNIQUE(request_id,id,applicant_id)
);
CREATE INDEX IF NOT EXISTS help_applications_request ON community.help_applications(request_id,created_at,id);
CREATE TABLE IF NOT EXISTS community.help_cases (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),request_id uuid NOT NULL,
 application_id uuid NOT NULL,requester_id uuid NOT NULL,helper_id uuid NOT NULL,
 agreement_id uuid NOT NULL,
 state text NOT NULL DEFAULT 'awaiting_acceptance' CHECK(state IN ('awaiting_acceptance','active','submitted','accepted','cancelled','disputed')),
 version integer NOT NULL DEFAULT 1 CHECK(version>0),
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK(requester_id<>helper_id),
 FOREIGN KEY(request_id,requester_id) REFERENCES community.help_requests(id,requester_id),
 FOREIGN KEY(request_id,application_id,helper_id) REFERENCES community.help_applications(request_id,id,applicant_id),
 UNIQUE(id,agreement_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS help_case_one_live ON community.help_cases(request_id) WHERE state<>'cancelled';
CREATE INDEX IF NOT EXISTS help_case_requester ON community.help_cases(requester_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS help_case_helper ON community.help_cases(helper_id,created_at DESC,id DESC);
CREATE TABLE IF NOT EXISTS community.help_agreements (
 id uuid PRIMARY KEY,case_id uuid NOT NULL REFERENCES community.help_cases(id),revision integer NOT NULL DEFAULT 1 CHECK(revision>0),
 deliverables text NOT NULL CHECK(length(btrim(deliverables)) BETWEEN 1 AND 4000),
 acceptance_criteria text NOT NULL CHECK(length(btrim(acceptance_criteria)) BETWEEN 1 AND 4000),
 excluded_scope text NOT NULL CHECK(length(btrim(excluded_scope)) BETWEEN 1 AND 2000),
 deadline_at timestamptz,max_revisions integer NOT NULL CHECK(max_revisions BETWEEN 0 AND 20),
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(case_id,revision),UNIQUE(case_id,id)
);
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.help_cases'::regclass AND conname='help_case_agreement_same_case') THEN
  ALTER TABLE community.help_cases ADD CONSTRAINT help_case_agreement_same_case FOREIGN KEY(id,agreement_id)
  REFERENCES community.help_agreements(case_id,id) DEFERRABLE INITIALLY DEFERRED;
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS community.help_agreement_acceptances (
 agreement_id uuid NOT NULL REFERENCES community.help_agreements(id),actor_id uuid NOT NULL REFERENCES community.members(id),
 accepted_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(agreement_id,actor_id)
);
CREATE TABLE IF NOT EXISTS community.help_case_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,case_id uuid NOT NULL REFERENCES community.help_cases(id),
 actor_id uuid NOT NULL REFERENCES community.members(id),kind text NOT NULL,
 old_version integer NOT NULL,new_version integer NOT NULL CHECK(new_version=old_version+1),
 reason text NOT NULL DEFAULT '' CHECK(length(reason)<=2000),created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(case_id,new_version)
);
CREATE TABLE IF NOT EXISTS community.help_operations (
 actor_id uuid NOT NULL REFERENCES community.members(id),request_key uuid NOT NULL,
 fingerprint text NOT NULL,result jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(actor_id,request_key)
);
CREATE TABLE IF NOT EXISTS community.help_reviews (
 request_id uuid NOT NULL REFERENCES community.help_requests(id),version integer NOT NULL,reviewer_id uuid NOT NULL REFERENCES community.members(id),
 publish boolean NOT NULL,reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),
 created_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(request_id,version)
);
CREATE TABLE IF NOT EXISTS community.help_request_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,request_id uuid NOT NULL REFERENCES community.help_requests(id),
 actor_id uuid NOT NULL REFERENCES community.members(id),kind text NOT NULL,
 old_version integer NOT NULL,new_version integer NOT NULL CHECK(new_version=old_version+1),
 reason text NOT NULL DEFAULT '' CHECK(length(reason)<=2000),created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(request_id,new_version)
);
CREATE TABLE IF NOT EXISTS community.help_notifications (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,event_id bigint NOT NULL REFERENCES community.help_case_events(id),
 recipient_id uuid NOT NULL REFERENCES community.members(id),created_at timestamptz NOT NULL DEFAULT now(),read_at timestamptz,
 UNIQUE(event_id,recipient_id)
);
CREATE INDEX IF NOT EXISTS help_notification_recipient ON community.help_notifications(recipient_id,id DESC);

CREATE OR REPLACE FUNCTION community.help_actor(session_hash bytea) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 RETURN actor;
END $$;

-- Locks: operation key -> request -> application -> case. All mutations of a
-- request's selection share its row lock; no network calls inside the transaction.
CREATE OR REPLACE FUNCTION community.help_command(session_hash bytea,command text,target uuid,expected integer,req uuid,payload jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;fingerprint text;previous community.help_operations%ROWTYPE;
 h community.help_requests%ROWTYPE;a community.help_applications%ROWTYPE;c community.help_cases%ROWTYPE;
result jsonb;new_case uuid;new_agreement uuid;event_id bigint;event_kind text;old_version integer;reason text;parent uuid;request_old_version integer:=0;
BEGIN
 actor:=community.help_actor(session_hash);
 IF req IS NULL OR payload IS NULL OR jsonb_typeof(payload)<>'object' OR octet_length(payload::text)>65536
 OR command IS NULL OR command NOT IN ('create','edit','publish','review','apply','withdraw','update_application','select','accept','decline','cancel_selection','close') THEN
  RAISE EXCEPTION 'invalid help command' USING ERRCODE='22023';
 END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(command,target,expected,payload)::text,'UTF8')),'hex');
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||req::text,0));
 SELECT o.* INTO previous FROM community.help_operations o WHERE o.actor_id=actor AND o.request_key=req;
 IF previous.actor_id IS NOT NULL THEN
  IF previous.fingerprint<>fingerprint THEN RAISE EXCEPTION 'operation key conflict' USING ERRCODE='23505'; END IF;
  RETURN previous.result||jsonb_build_object('replayed',true);
 END IF;
 IF command='create' THEN
  IF payload->>'mode' IS DISTINCT FROM 'free' THEN RAISE EXCEPTION 'only free mode' USING ERRCODE='22023'; END IF;
  INSERT INTO community.help_requests(requester_id,title,summary,private_context,category,service_kind)
  VALUES(actor,payload->>'title',payload->>'summary',coalesce(payload->>'private_context',''),payload->>'category',payload->>'service_kind') RETURNING * INTO h;
  result:=jsonb_build_object('id',h.id,'version',h.version,'state',h.state,'visibility',h.visibility);
 ELSE
  IF target IS NULL THEN RAISE EXCEPTION 'missing target' USING ERRCODE='22023'; END IF;
  IF command IN ('withdraw','update_application') THEN
   SELECT p.request_id INTO parent FROM community.help_applications p WHERE p.id=target AND p.applicant_id=actor;
  ELSIF command IN ('accept','decline','cancel_selection') THEN
   SELECT p.request_id INTO parent FROM community.help_cases p WHERE p.id=target AND actor IN(p.requester_id,p.helper_id);
  ELSE parent:=target;
  END IF;
  SELECT p.* INTO h FROM community.help_requests p WHERE p.id=parent FOR UPDATE;
  IF h.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
  request_old_version:=h.version;
  IF command IN ('edit','publish','select','close') AND h.requester_id<>actor THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
  IF command='review' AND (actor=h.requester_id OR NOT EXISTS(SELECT FROM community.members m WHERE m.id=actor AND m.role='moderator')) THEN
   RAISE EXCEPTION 'independent review required' USING ERRCODE='42501';
  END IF;
  IF command IN ('edit','publish','review','select','close') AND (expected IS NULL OR h.version<>expected) THEN RAISE EXCEPTION 'stale request' USING ERRCODE='40001'; END IF;
  IF command='edit' THEN
   IF h.state NOT IN ('draft','open') THEN RAISE EXCEPTION 'assigned scope is immutable' USING ERRCODE='40001'; END IF;
   IF payload->>'mode' IS DISTINCT FROM 'free' THEN RAISE EXCEPTION 'only free mode' USING ERRCODE='22023'; END IF;
   UPDATE community.help_requests SET title=payload->>'title',summary=payload->>'summary',private_context=coalesce(payload->>'private_context',''),
    category=payload->>'category',service_kind=payload->>'service_kind',visibility='pending',version=version+1,updated_at=now()
   WHERE id=h.id RETURNING * INTO h;
   -- An application made for the old scope cannot silently bind the new scope.
   UPDATE community.help_applications SET state='not_selected',version=version+1,updated_at=now() WHERE request_id=h.id AND state='active';
  ELSIF command='publish' THEN
   IF h.state<>'draft' THEN RAISE EXCEPTION 'not draft' USING ERRCODE='40001'; END IF;
   IF payload->>'public_confirmed' IS DISTINCT FROM 'true' THEN RAISE EXCEPTION 'public confirmation required' USING ERRCODE='22023'; END IF;
   UPDATE community.help_requests SET state='open',visibility='pending',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
  ELSIF command='review' THEN
   IF NOT EXISTS(SELECT FROM community.members m WHERE m.id=actor AND m.role='moderator') OR actor=h.requester_id THEN
    RAISE EXCEPTION 'independent review required' USING ERRCODE='42501';
   END IF;
   IF h.state='draft' OR h.visibility NOT IN ('pending','public') THEN RAISE EXCEPTION 'not reviewable' USING ERRCODE='40001'; END IF;
   reason:=payload->>'reason';
   IF payload->>'publish' NOT IN ('true','false') OR payload->>'publish' IS NULL OR length(btrim(coalesce(reason,''))) NOT BETWEEN 1 AND 2000 THEN
    RAISE EXCEPTION 'invalid review' USING ERRCODE='22023';
   END IF;
   UPDATE community.help_requests SET visibility=CASE WHEN (payload->>'publish')::boolean THEN 'public' ELSE 'hidden' END,
    version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
   INSERT INTO community.help_reviews(request_id,version,reviewer_id,publish,reason) VALUES(h.id,h.version,actor,(payload->>'publish')::boolean,reason);
  ELSIF command IN ('apply','update_application','withdraw') THEN
   IF command='apply' THEN
    IF h.visibility<>'public' THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
    IF h.requester_id=actor THEN RAISE EXCEPTION 'self application' USING ERRCODE='42501'; END IF;
    IF h.state<>'open' THEN RAISE EXCEPTION 'not recruiting' USING ERRCODE='40001'; END IF;
    INSERT INTO community.help_applications(request_id,applicant_id,approach,estimate)
    VALUES(h.id,actor,payload->>'approach',payload->>'estimate') RETURNING * INTO a;
   ELSE
    SELECT p.* INTO a FROM community.help_applications p WHERE p.id=target AND p.applicant_id=actor FOR UPDATE;
    IF a.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
    IF expected IS NULL OR a.version<>expected OR a.state='selected' OR h.state<>'open' THEN RAISE EXCEPTION 'stale application' USING ERRCODE='40001'; END IF;
    IF command='withdraw' THEN
     IF a.state<>'active' THEN RAISE EXCEPTION 'not active' USING ERRCODE='40001'; END IF;
     UPDATE community.help_applications SET state='withdrawn',version=version+1,updated_at=now() WHERE id=a.id RETURNING * INTO a;
    ELSE
     IF h.visibility<>'public' THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
     UPDATE community.help_applications SET state='active',approach=payload->>'approach',estimate=payload->>'estimate',version=version+1,updated_at=now()
     WHERE id=a.id RETURNING * INTO a;
    END IF;
   END IF;
   result:=jsonb_build_object('id',a.id,'version',a.version,'state',a.state,'request_id',h.id);
  ELSIF command='select' THEN
   IF h.state<>'open' OR h.visibility<>'public' THEN RAISE EXCEPTION 'not recruiting' USING ERRCODE='40001'; END IF;
   SELECT p.* INTO a FROM community.help_applications p WHERE p.id=(payload->>'application_id')::uuid AND p.request_id=h.id FOR UPDATE;
   IF a.id IS NULL OR a.state<>'active' THEN RAISE EXCEPTION 'invalid applicant' USING ERRCODE='40001'; END IF;
   IF payload->>'requester_confirmed' IS DISTINCT FROM 'true' OR jsonb_typeof(payload->'agreement') IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'agreement confirmation required' USING ERRCODE='22023';
   END IF;
   new_case:=gen_random_uuid();new_agreement:=gen_random_uuid();
   INSERT INTO community.help_cases(id,request_id,application_id,requester_id,helper_id,agreement_id)
   VALUES(new_case,h.id,a.id,actor,a.applicant_id,new_agreement) RETURNING * INTO c;
   INSERT INTO community.help_agreements(id,case_id,deliverables,acceptance_criteria,excluded_scope,deadline_at,max_revisions)
   VALUES(new_agreement,new_case,payload#>>'{agreement,deliverables}',payload#>>'{agreement,acceptance_criteria}',payload#>>'{agreement,excluded_scope}',
    (payload#>>'{agreement,deadline_at}')::timestamptz,(payload#>>'{agreement,max_revisions}')::integer);
   INSERT INTO community.help_agreement_acceptances(agreement_id,actor_id) VALUES(new_agreement,actor);
   UPDATE community.help_applications SET state=CASE WHEN id=a.id THEN 'selected' ELSE 'not_selected' END,version=version+1,updated_at=now()
   WHERE request_id=h.id AND state='active';
   UPDATE community.help_requests SET state='assigned',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
   event_kind:='selected';old_version:=0;
  ELSIF command IN ('accept','decline','cancel_selection') THEN
   SELECT p.* INTO c FROM community.help_cases p WHERE p.id=target AND actor IN(p.requester_id,p.helper_id) FOR UPDATE;
   IF c.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
   IF command IN ('accept','decline') AND actor<>c.helper_id OR command='cancel_selection' AND actor<>c.requester_id THEN
    RAISE EXCEPTION 'not allowed' USING ERRCODE='42501';
   END IF;
   IF expected IS NULL OR c.version<>expected OR c.state<>'awaiting_acceptance' THEN RAISE EXCEPTION 'stale case' USING ERRCODE='40001'; END IF;
   old_version:=c.version;
   IF command='accept' THEN
    IF (payload->>'agreement_id')::uuid IS DISTINCT FROM c.agreement_id THEN RAISE EXCEPTION 'wrong agreement' USING ERRCODE='40001'; END IF;
    INSERT INTO community.help_agreement_acceptances(agreement_id,actor_id) VALUES(c.agreement_id,actor);
    IF (SELECT count(*) FROM community.help_agreement_acceptances x WHERE x.agreement_id=c.agreement_id AND x.actor_id IN(c.requester_id,c.helper_id))<>2 THEN
     RAISE EXCEPTION 'missing acceptance' USING ERRCODE='40001';
    END IF;
    UPDATE community.help_cases SET state='active',version=version+1,updated_at=now() WHERE id=c.id RETURNING * INTO c;
    event_kind:='agreement_accepted';
   ELSE
    reason:=payload->>'reason';
    IF length(btrim(coalesce(reason,''))) NOT BETWEEN 1 AND 2000 THEN RAISE EXCEPTION 'reason required' USING ERRCODE='22023'; END IF;
    UPDATE community.help_cases SET state='cancelled',version=version+1,updated_at=now() WHERE id=c.id RETURNING * INTO c;
    UPDATE community.help_applications SET state='not_selected',version=version+1,updated_at=now() WHERE id=c.application_id;
    UPDATE community.help_requests SET state='open',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
    event_kind:=command;
   END IF;
  ELSIF command='close' THEN
   IF h.state NOT IN ('draft','open') THEN RAISE EXCEPTION 'cannot close assigned request' USING ERRCODE='40001'; END IF;
   IF length(btrim(coalesce(payload->>'reason',''))) NOT BETWEEN 1 AND 2000 THEN RAISE EXCEPTION 'reason required' USING ERRCODE='22023'; END IF;
   reason:=payload->>'reason';
   UPDATE community.help_requests SET state='cancelled',version=version+1,updated_at=now() WHERE id=h.id RETURNING * INTO h;
  END IF;
  IF event_kind IS NOT NULL THEN
   INSERT INTO community.help_case_events(case_id,actor_id,kind,old_version,new_version,reason)
   VALUES(c.id,actor,event_kind,old_version,c.version,coalesce(reason,'')) RETURNING id INTO event_id;
   INSERT INTO community.help_notifications(event_id,recipient_id) VALUES(event_id,CASE WHEN actor=c.requester_id THEN c.helper_id ELSE c.requester_id END);
   result:=jsonb_build_object('id',c.id,'version',c.version,'state',c.state,'agreement_id',c.agreement_id,'request_id',h.id,'request_version',h.version);
  END IF;
  IF result IS NULL THEN result:=jsonb_build_object('id',h.id,'version',h.version,'state',h.state,'visibility',h.visibility); END IF;
 END IF;
 IF h.version>request_old_version THEN
  INSERT INTO community.help_request_events(request_id,actor_id,kind,old_version,new_version,reason)
  VALUES(h.id,actor,command,request_old_version,h.version,coalesce(reason,''));
 END IF;
 result:=result||jsonb_build_object('replayed',false);
 INSERT INTO community.help_operations(actor_id,request_key,fingerprint,result) VALUES(actor,req,fingerprint,result);
 RETURN result;
END $$;

CREATE OR REPLACE FUNCTION community.help_requests_page(session_hash bytea,target uuid,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,title text,summary text,category text,service_kind text,state text,visibility text,version integer,created_at timestamptz,viewer_is_author boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT h.id,h.title,h.summary,h.category,h.service_kind,h.state,h.visibility,h.version,h.created_at,
  EXISTS(SELECT FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp() AND s.member_id=h.requester_id)
 FROM community.help_requests h WHERE (target IS NULL AND h.visibility='public' AND h.state<>'draft' OR target IS NOT NULL AND h.id=target AND
  (h.visibility='public' OR EXISTS(SELECT FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp() AND s.member_id=h.requester_id)))
 AND (before_at IS NULL OR (h.created_at,h.id)<(before_at,before_id)) ORDER BY h.created_at DESC,h.id DESC LIMIT 21;
$$;
CREATE OR REPLACE FUNCTION community.help_private_context(session_hash bytea,target uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT h.private_context FROM community.help_requests h JOIN community.sessions s ON s.member_id=h.requester_id
 WHERE h.id=target AND s.token_digest=session_hash AND s.expires_at>statement_timestamp();
$$;
CREATE OR REPLACE FUNCTION community.help_applications_page(session_hash bytea,target uuid,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,approach text,estimate text,state text,version integer,created_at timestamptz,applicant_name text,viewer_is_applicant boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;h community.help_requests%ROWTYPE;
BEGIN
 actor:=community.help_actor(session_hash);
 SELECT p.* INTO h FROM community.help_requests p WHERE p.id=target AND (p.visibility='public' OR p.requester_id=actor);
 IF h.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 RETURN QUERY SELECT a.id,a.approach,a.estimate,a.state,a.version,a.created_at,m.display_name,a.applicant_id=actor
 FROM community.help_applications a JOIN community.members m ON m.id=a.applicant_id WHERE a.request_id=target AND (h.requester_id=actor OR a.applicant_id=actor)
 AND (before_at IS NULL OR (a.created_at,a.id)>(before_at,before_id)) ORDER BY a.created_at,a.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.help_review_queue(session_hash bytea,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,title text,summary text,version integer,created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 IF NOT EXISTS(SELECT FROM community.members m WHERE m.id=actor AND m.role='moderator') THEN RAISE EXCEPTION 'moderator required' USING ERRCODE='42501'; END IF;
 RETURN QUERY SELECT h.id,h.title,h.summary,h.version,h.created_at FROM community.help_requests h
 WHERE h.visibility='pending' AND h.state='open' AND h.requester_id<>actor
 AND (before_at IS NULL OR (h.created_at,h.id)>(before_at,before_id)) ORDER BY h.created_at,h.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.help_case_view(session_hash bytea,target uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;c community.help_cases%ROWTYPE;h community.help_requests%ROWTYPE;agreement jsonb;
BEGIN
 actor:=community.help_actor(session_hash);
 SELECT p.* INTO c FROM community.help_cases p WHERE p.id=target AND actor IN(p.requester_id,p.helper_id);
 IF c.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 SELECT p.* INTO h FROM community.help_requests p WHERE p.id=c.request_id;
 SELECT jsonb_build_object('id',a.id,'deliverables',a.deliverables,'acceptance_criteria',a.acceptance_criteria,'excluded_scope',a.excluded_scope,
  'deadline_at',a.deadline_at,'max_revisions',a.max_revisions) INTO agreement FROM community.help_agreements a WHERE a.id=c.agreement_id;
 RETURN jsonb_build_object('id',c.id,'request_id',h.id,'title',h.title,'summary',h.summary,'state',c.state,'version',c.version,'agreement',agreement,
  'viewer_role',CASE WHEN actor=c.requester_id THEN 'requester' ELSE 'helper' END,
  'requester_name',(SELECT m.display_name FROM community.members m WHERE m.id=c.requester_id),
  'helper_name',(SELECT m.display_name FROM community.members m WHERE m.id=c.helper_id),
  'acceptances',(SELECT count(*) FROM community.help_agreement_acceptances a WHERE a.agreement_id=c.agreement_id))
  ||CASE WHEN actor=c.requester_id OR (SELECT count(*) FROM community.help_agreement_acceptances a WHERE a.agreement_id=c.agreement_id AND a.actor_id IN(c.requester_id,c.helper_id))=2 THEN jsonb_build_object('private_context',h.private_context) ELSE '{}'::jsonb END;
END $$;
CREATE OR REPLACE FUNCTION community.help_my_requests(session_hash bytea,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,title text,state text,visibility text,version integer,created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 RETURN QUERY SELECT h.id,h.title,h.state,h.visibility,h.version,h.created_at FROM community.help_requests h WHERE h.requester_id=actor
 AND (before_at IS NULL OR (h.created_at,h.id)<(before_at,before_id)) ORDER BY h.created_at DESC,h.id DESC LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.help_visible_case_for_request(session_hash bytea,target uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT c.id FROM community.help_cases c JOIN community.sessions s ON s.member_id IN(c.requester_id,c.helper_id)
 WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp() AND c.request_id=target AND c.state<>'cancelled'
 ORDER BY c.created_at DESC,c.id DESC LIMIT 1;
$$;
CREATE OR REPLACE FUNCTION community.help_my_cases(session_hash bytea,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,request_id uuid,title text,state text,version integer,created_at timestamptz,viewer_role text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 RETURN QUERY SELECT c.id,c.request_id,h.title,c.state,c.version,c.created_at,CASE WHEN c.requester_id=actor THEN 'requester' ELSE 'helper' END
 FROM community.help_cases c JOIN community.help_requests h ON h.id=c.request_id WHERE actor IN(c.requester_id,c.helper_id)
 AND (before_at IS NULL OR (c.created_at,c.id)<(before_at,before_id)) ORDER BY c.created_at DESC,c.id DESC LIMIT 21;
END $$;
REVOKE ALL ON community.help_requests,community.help_applications,community.help_cases,community.help_agreements,
 community.help_agreement_acceptances,community.help_case_events,community.help_operations,community.help_reviews,community.help_notifications,community.help_request_events FROM PUBLIC,shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_actor(bytea) FROM PUBLIC,shilie_pvapp;
REVOKE ALL ON FUNCTION community.help_command(bytea,text,uuid,integer,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_requests_page(bytea,uuid,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_private_context(bytea,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_applications_page(bytea,uuid,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_review_queue(bytea,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_case_view(bytea,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_my_requests(bytea,timestamptz,uuid),community.help_my_cases(bytea,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_visible_case_for_request(bytea,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_command(bytea,text,uuid,integer,uuid,jsonb),
 community.help_requests_page(bytea,uuid,timestamptz,uuid),community.help_private_context(bytea,uuid),
 community.help_applications_page(bytea,uuid,timestamptz,uuid),community.help_review_queue(bytea,timestamptz,uuid),community.help_case_view(bytea,uuid),
 community.help_my_requests(bytea,timestamptz,uuid),community.help_my_cases(bytea,timestamptz,uuid),community.help_visible_case_for_request(bytea,uuid) TO shilie_pvapp;
COMMIT;
