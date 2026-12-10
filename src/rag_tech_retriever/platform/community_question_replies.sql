BEGIN;
CREATE TABLE IF NOT EXISTS community.question_replies (
 id uuid PRIMARY KEY,question_id uuid NOT NULL REFERENCES community.questions(id),
 author_id uuid NOT NULL REFERENCES community.members(id),request_id uuid NOT NULL,
 body text NOT NULL CHECK(length(btrim(body)) BETWEEN 1 AND 8000),
 visibility text NOT NULL DEFAULT 'pending' CHECK(visibility IN ('pending','public','hidden')),
 version integer NOT NULL DEFAULT 1 CHECK(version>0),submission_hash text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(author_id,request_id),UNIQUE(question_id,id)
);
CREATE INDEX IF NOT EXISTS question_replies_thread ON community.question_replies(question_id,created_at,id);
CREATE INDEX IF NOT EXISTS question_replies_pending ON community.question_replies(created_at,id) WHERE visibility='pending';
CREATE TABLE IF NOT EXISTS community.question_reply_versions (
 question_id uuid NOT NULL,reply_id uuid NOT NULL,version integer NOT NULL CHECK(version>0),body text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(reply_id,version),UNIQUE(question_id,reply_id,version),
 FOREIGN KEY(question_id,reply_id) REFERENCES community.question_replies(question_id,id)
);
CREATE TABLE IF NOT EXISTS community.question_reply_admissions (
 reply_id uuid NOT NULL REFERENCES community.question_replies(id),reply_version integer NOT NULL,
 policy_version text NOT NULL,policy_digest text NOT NULL CHECK(policy_digest ~ '^[a-f0-9]{64}$'),
 rule_ids text[] NOT NULL,PRIMARY KEY(reply_id,reply_version)
);
ALTER TABLE community.questions ADD COLUMN IF NOT EXISTS accepted_reply_id uuid;
ALTER TABLE community.questions ADD COLUMN IF NOT EXISTS accepted_reply_version integer;
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.questions'::regclass AND conname='questions_accepted_reply_fk') THEN
  ALTER TABLE community.questions ADD CONSTRAINT questions_accepted_reply_fk
  FOREIGN KEY(id,accepted_reply_id,accepted_reply_version)
  REFERENCES community.question_reply_versions(question_id,reply_id,version);
 END IF;
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.questions'::regclass AND conname='questions_resolution_shape') THEN
  ALTER TABLE community.questions ADD CONSTRAINT questions_resolution_shape CHECK(
   (state='open' AND accepted_reply_id IS NULL AND accepted_reply_version IS NULL)
   OR (state='resolved' AND accepted_reply_id IS NOT NULL AND accepted_reply_version IS NOT NULL));
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS community.question_resolution_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,question_id uuid NOT NULL REFERENCES community.questions(id),
 actor_id uuid NOT NULL REFERENCES community.members(id),request_id uuid NOT NULL,
 expected_version integer NOT NULL,reply_id uuid,reply_version integer,reason text NOT NULL,
 event_type text NOT NULL CHECK(event_type IN ('resolve','reopen','reply_invalidated')),
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(actor_id,request_id)
);
CREATE TABLE IF NOT EXISTS community.question_reply_reviews (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,reply_id uuid NOT NULL REFERENCES community.question_replies(id),
 reviewer_id uuid NOT NULL REFERENCES community.members(id),request_id uuid NOT NULL,
 expected_version integer NOT NULL,publish boolean NOT NULL,reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(reviewer_id,request_id)
);
CREATE OR REPLACE FUNCTION community.submit_question_reply(
 session_hash bytea,target uuid,req uuid,content text,rules_version text,rules_digest text,matched_rules text[]
) RETURNS TABLE(reply_id uuid,reply_version integer,reply_visibility text,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; q community.questions%ROWTYPE; stored community.question_replies%ROWTYPE; fingerprint text;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF req IS NULL OR target IS NULL OR content IS NULL OR length(btrim(content)) NOT BETWEEN 1 AND 8000
 OR rules_version IS NULL OR length(rules_version) NOT BETWEEN 1 AND 64
 OR rules_digest IS NULL OR rules_digest !~ '^[a-f0-9]{64}$' OR matched_rules IS NULL OR cardinality(matched_rules)>512 THEN
  RAISE EXCEPTION 'invalid reply' USING ERRCODE='22023';
 END IF;
 SELECT p.* INTO q FROM community.questions p WHERE p.id=target FOR UPDATE;
 IF q.id IS NULL OR q.visibility<>'public' THEN RAISE EXCEPTION 'question unavailable' USING ERRCODE='P0002'; END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(target,content)::text,'UTF8')),'hex');
 INSERT INTO community.question_replies AS r(id,question_id,author_id,request_id,body,submission_hash)
 VALUES(gen_random_uuid(),target,actor,req,content,fingerprint)
 ON CONFLICT(author_id,request_id) DO NOTHING RETURNING r.* INTO stored;
 IF stored.id IS NULL THEN
  SELECT r.* INTO STRICT stored FROM community.question_replies r WHERE r.author_id=actor AND r.request_id=req;
  IF stored.submission_hash<>fingerprint THEN RAISE EXCEPTION 'reply request conflict' USING ERRCODE='23505'; END IF;
  replayed:=true;
 ELSE
  INSERT INTO community.question_reply_versions(question_id,reply_id,version,body) VALUES(target,stored.id,stored.version,stored.body);
  INSERT INTO community.question_reply_admissions VALUES(stored.id,stored.version,rules_version,rules_digest,matched_rules);
  replayed:=false;
 END IF;
 reply_id:=stored.id;reply_version:=stored.version;reply_visibility:=stored.visibility;RETURN NEXT;
END $$;
CREATE OR REPLACE FUNCTION community.visible_question_replies(session_hash bytea,target uuid,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,body text,visibility text,version integer,created_at timestamptz,author_name text,can_edit boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp();
 IF NOT EXISTS(SELECT FROM community.questions q WHERE q.id=target AND q.visibility='public') THEN
  RAISE EXCEPTION 'question unavailable' USING ERRCODE='P0002';
 END IF;
 RETURN QUERY SELECT r.id,r.body,r.visibility,r.version,r.created_at,m.display_name,coalesce(r.author_id=actor,false)
 FROM community.question_replies r JOIN community.members m ON m.id=r.author_id
 WHERE r.question_id=target AND (r.visibility='public' OR r.author_id=actor)
 AND (before_at IS NULL OR (r.created_at,r.id)>(before_at,before_id))
 ORDER BY r.created_at,r.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.question_reply_review_queue(session_hash bytea,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,question_id uuid,body text,visibility text,version integer,created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;actor_role text;
BEGIN
 SELECT s.member_id,m.role INTO actor,actor_role FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF actor_role<>'moderator' THEN RAISE EXCEPTION 'review forbidden' USING ERRCODE='42501'; END IF;
 RETURN QUERY SELECT r.id,r.question_id,r.body,r.visibility,r.version,r.created_at FROM community.question_replies r
 JOIN community.questions q ON q.id=r.question_id AND q.visibility='public'
 WHERE r.visibility='pending' AND r.author_id<>actor
 AND (before_at IS NULL OR (r.created_at,r.id)>(before_at,before_id))
 ORDER BY r.created_at,r.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.review_question_reply(session_hash bytea,target uuid,expected integer,approve boolean,rationale text,req uuid)
RETURNS TABLE(reply_id uuid,reply_version integer,reply_visibility text,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;actor_role text;parent uuid;q community.questions%ROWTYPE;r community.question_replies%ROWTYPE;previous community.question_reply_reviews%ROWTYPE;
BEGIN
 SELECT s.member_id,m.role INTO actor,actor_role FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF actor_role<>'moderator' THEN RAISE EXCEPTION 'review forbidden' USING ERRCODE='42501'; END IF;
 IF req IS NULL OR expected IS NULL OR expected<1 OR approve IS NULL OR rationale IS NULL OR length(btrim(rationale)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'invalid review' USING ERRCODE='22023';
 END IF;
 SELECT p.question_id INTO parent FROM community.question_replies p WHERE p.id=target;
 SELECT p.* INTO q FROM community.questions p WHERE p.id=parent FOR UPDATE;
 IF q.id IS NULL OR q.visibility<>'public' THEN RAISE EXCEPTION 'question unavailable' USING ERRCODE='P0002'; END IF;
 SELECT p.* INTO r FROM community.question_replies p WHERE p.id=target FOR UPDATE;
 IF r.author_id=actor THEN RAISE EXCEPTION 'self review forbidden' USING ERRCODE='42501'; END IF;
 SELECT e.* INTO previous FROM community.question_reply_reviews e WHERE e.reviewer_id=actor AND e.request_id=req;
 IF previous.id IS NOT NULL THEN
  IF previous.reply_id<>target OR previous.expected_version<>expected OR previous.publish<>approve OR previous.reason<>rationale THEN
   RAISE EXCEPTION 'review key conflict' USING ERRCODE='23505';
  END IF;replayed:=true;
 ELSE
  IF r.version<>expected OR r.visibility='hidden' OR (approve AND r.visibility<>'pending') THEN
   RAISE EXCEPTION 'reply changed' USING ERRCODE='40001';
  END IF;
  INSERT INTO community.question_reply_reviews(reply_id,reviewer_id,request_id,expected_version,publish,reason) VALUES(target,actor,req,expected,approve,rationale);
  UPDATE community.question_replies p SET visibility=CASE WHEN approve THEN 'public' ELSE 'hidden' END,
   version=p.version+1,updated_at=now() WHERE p.id=target RETURNING p.* INTO r;
  INSERT INTO community.question_reply_versions(question_id,reply_id,version,body) VALUES(parent,target,r.version,r.body);
  IF q.accepted_reply_id=target THEN
   INSERT INTO community.question_resolution_events(question_id,actor_id,request_id,expected_version,reply_id,reply_version,reason,event_type)
   VALUES(q.id,actor,gen_random_uuid(),q.version,q.accepted_reply_id,q.accepted_reply_version,'reply visibility changed','reply_invalidated');
   UPDATE community.questions p SET state='open',accepted_reply_id=NULL,accepted_reply_version=NULL,version=p.version+1,updated_at=now() WHERE p.id=q.id;
  END IF;replayed:=false;
 END IF;
 reply_id:=r.id;reply_version:=r.version;reply_visibility:=r.visibility;RETURN NEXT;
END $$;
CREATE OR REPLACE FUNCTION community.resolve_question(session_hash bytea,target uuid,expected integer,chosen uuid,chosen_version integer,rationale text,req uuid)
RETURNS TABLE(question_id uuid,question_version integer,question_state text,accepted_reply_id uuid,accepted_reply_version integer,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;q community.questions%ROWTYPE;r community.question_replies%ROWTYPE;previous community.question_resolution_events%ROWTYPE;kind text;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF req IS NULL OR expected IS NULL OR expected<1 OR rationale IS NULL OR length(rationale)>2000
 OR (chosen IS NULL)<>(chosen_version IS NULL) THEN RAISE EXCEPTION 'invalid resolution' USING ERRCODE='22023'; END IF;
 SELECT p.* INTO q FROM community.questions p WHERE p.id=target AND p.author_id=actor FOR UPDATE;
 IF q.id IS NULL OR q.visibility<>'public' THEN RAISE EXCEPTION 'question unavailable' USING ERRCODE='P0002'; END IF;
 kind:=CASE WHEN chosen IS NULL THEN 'reopen' ELSE 'resolve' END;
 SELECT e.* INTO previous FROM community.question_resolution_events e WHERE e.actor_id=actor AND e.request_id=req;
 IF previous.id IS NOT NULL THEN
  IF previous.question_id<>target OR previous.expected_version<>expected OR previous.reply_id IS DISTINCT FROM chosen
   OR previous.reply_version IS DISTINCT FROM chosen_version OR previous.reason<>rationale OR previous.event_type<>kind THEN
   RAISE EXCEPTION 'resolution key conflict' USING ERRCODE='23505';
  END IF;replayed:=true;
 ELSE
  IF q.version<>expected THEN RAISE EXCEPTION 'question changed' USING ERRCODE='40001'; END IF;
  IF chosen IS NULL THEN
   IF q.state<>'resolved' OR length(btrim(rationale))<1 THEN RAISE EXCEPTION 'invalid reopen' USING ERRCODE='22023'; END IF;
  ELSE
   SELECT p.* INTO r FROM community.question_replies p WHERE p.id=chosen AND p.question_id=target FOR UPDATE;
   IF q.state<>'open' OR r.id IS NULL OR r.visibility<>'public' OR r.version<>chosen_version THEN
    RAISE EXCEPTION 'reply version unavailable' USING ERRCODE='40001';
   END IF;
  END IF;
  INSERT INTO community.question_resolution_events(question_id,actor_id,request_id,expected_version,reply_id,reply_version,reason,event_type)
  VALUES(target,actor,req,expected,chosen,chosen_version,rationale,kind);
  UPDATE community.questions p SET state=CASE WHEN chosen IS NULL THEN 'open' ELSE 'resolved' END,
   accepted_reply_id=chosen,accepted_reply_version=chosen_version,version=p.version+1,updated_at=now()
   WHERE p.id=target RETURNING p.* INTO q;replayed:=false;
 END IF;
 question_id:=q.id;question_version:=q.version;question_state:=q.state;accepted_reply_id:=q.accepted_reply_id;accepted_reply_version:=q.accepted_reply_version;RETURN NEXT;
END $$;
CREATE OR REPLACE FUNCTION community.question_resolution_info(session_hash bytea,target uuid)
RETURNS TABLE(accepted_reply_id uuid,accepted_reply_version integer,viewer_is_author boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT q.accepted_reply_id,q.accepted_reply_version,EXISTS(SELECT FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp() AND s.member_id=q.author_id)
 FROM community.questions q WHERE q.id=target AND (q.visibility='public' OR EXISTS(SELECT FROM community.sessions s WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp() AND s.member_id=q.author_id))
$$;
REVOKE ALL ON FUNCTION community.submit_question_reply(bytea,uuid,uuid,text,text,text,text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.visible_question_replies(bytea,uuid,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.question_reply_review_queue(bytea,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.review_question_reply(bytea,uuid,integer,boolean,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.resolve_question(bytea,uuid,integer,uuid,integer,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.question_resolution_info(bytea,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.submit_question_reply(bytea,uuid,uuid,text,text,text,text[]) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.visible_question_replies(bytea,uuid,timestamptz,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.question_reply_review_queue(bytea,timestamptz,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.review_question_reply(bytea,uuid,integer,boolean,text,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.resolve_question(bytea,uuid,integer,uuid,integer,text,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.question_resolution_info(bytea,uuid) TO shilie_pvapp;
COMMIT;
