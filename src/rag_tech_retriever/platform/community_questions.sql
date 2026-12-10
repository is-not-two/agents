BEGIN;
CREATE TABLE IF NOT EXISTS community.questions (
 id uuid PRIMARY KEY,
 author_id uuid NOT NULL REFERENCES community.members(id),
 request_id uuid NOT NULL,
 title text NOT NULL DEFAULT '' CHECK(length(title)<=120),
 body text NOT NULL CHECK(length(btrim(body)) BETWEEN 1 AND 20000),
 visibility text NOT NULL CHECK(visibility IN ('public','pending','hidden')),
 state text NOT NULL DEFAULT 'open' CHECK(state IN ('open','resolved')),
 version integer NOT NULL DEFAULT 1 CHECK(version>0),
 submission_hash text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(author_id,request_id)
);
CREATE INDEX IF NOT EXISTS questions_public_feed ON community.questions(created_at DESC,id DESC) WHERE visibility='public';
CREATE INDEX IF NOT EXISTS questions_owner_feed ON community.questions(author_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS questions_pending_review ON community.questions(created_at,id) WHERE visibility='pending';
CREATE TABLE IF NOT EXISTS community.question_admission_events (
 question_id uuid NOT NULL REFERENCES community.questions(id),
 question_version integer NOT NULL CHECK(question_version>0),
 policy_version text NOT NULL CHECK(length(policy_version) BETWEEN 1 AND 64),
 policy_digest text NOT NULL CHECK(policy_digest ~ '^[a-f0-9]{64}$'),
 rule_ids text[] NOT NULL,
 decision text NOT NULL CHECK(decision IN ('allow','review')),
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(question_id,question_version)
);
CREATE OR REPLACE FUNCTION community.submit_question(
 session_hash bytea, req uuid, heading text, content text,
 admission text, rules_version text, rules_digest text, matched_rules text[]
) RETURNS TABLE(question_id uuid,question_version integer,question_visibility text,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; stored community.questions%ROWTYPE; new_id uuid; fingerprint text;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s
 JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF req IS NULL OR content IS NULL OR length(btrim(content)) NOT BETWEEN 1 AND 20000
 OR heading IS NULL OR length(heading)>120 OR admission IS NULL OR admission NOT IN ('allow','review')
 OR rules_version IS NULL OR length(rules_version) NOT BETWEEN 1 AND 64
 OR rules_digest IS NULL OR rules_digest !~ '^[a-f0-9]{64}$'
 OR matched_rules IS NULL OR cardinality(matched_rules)>512 THEN
  RAISE EXCEPTION 'invalid submission' USING ERRCODE='22023';
 END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(heading,content)::text,'UTF8')),'hex');
 new_id:=gen_random_uuid();
 INSERT INTO community.questions AS q(id,author_id,request_id,title,body,visibility,submission_hash)
 VALUES(new_id,actor,req,heading,content,CASE WHEN admission='allow' THEN 'public' ELSE 'pending' END,fingerprint)
 ON CONFLICT(author_id,request_id) DO NOTHING RETURNING q.* INTO stored;
 IF stored.id IS NULL THEN
  SELECT q.* INTO STRICT stored FROM community.questions q WHERE q.author_id=actor AND q.request_id=req;
  IF stored.submission_hash<>fingerprint THEN
   RAISE EXCEPTION 'request content conflict' USING ERRCODE='23505';
  END IF;
  replayed:=true;
 ELSE
  INSERT INTO community.question_admission_events(question_id,question_version,policy_version,policy_digest,rule_ids,decision)
  VALUES(stored.id,stored.version,rules_version,rules_digest,matched_rules,admission);
  replayed:=false;
 END IF;
 question_id:=stored.id;question_version:=stored.version;question_visibility:=stored.visibility;RETURN NEXT;
END $$;
CREATE OR REPLACE FUNCTION community.visible_questions(session_hash bytea,target uuid,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,title text,body text,state text,visibility text,version integer,created_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT q.id,q.title,q.body,q.state,q.visibility,q.version,q.created_at
 FROM community.questions q WHERE (target IS NULL OR q.id=target)
 AND (before_at IS NULL OR (q.created_at,q.id)<(before_at,before_id))
 AND (q.visibility='public' OR (target IS NOT NULL AND EXISTS (
  SELECT 1 FROM community.sessions s WHERE s.token_digest=session_hash
  AND s.expires_at>statement_timestamp() AND s.member_id=q.author_id
 ))) ORDER BY q.created_at DESC,q.id DESC LIMIT CASE WHEN target IS NULL THEN 21 ELSE 1 END
$$;
REVOKE ALL ON FUNCTION community.submit_question(bytea,uuid,text,text,text,text,text,text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.visible_questions(bytea,uuid,timestamptz,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.submit_question(bytea,uuid,text,text,text,text,text,text[]) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.visible_questions(bytea,uuid,timestamptz,uuid) TO shilie_pvapp;
-- No SELECT on raw questions or policy audit data for the application role.
CREATE TABLE IF NOT EXISTS community.question_review_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 question_id uuid NOT NULL REFERENCES community.questions(id),
 reviewer_id uuid NOT NULL REFERENCES community.members(id),
 request_id uuid NOT NULL,
 expected_version integer NOT NULL,
 publish boolean NOT NULL,
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 2000),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(reviewer_id,request_id)
);
CREATE OR REPLACE FUNCTION community.question_review_queue(session_hash bytea,before_at timestamptz,before_id uuid)
RETURNS TABLE(id uuid,title text,body text,visibility text,version integer,created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; actor_role text;
BEGIN
 SELECT s.member_id,m.role INTO actor,actor_role FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF actor_role<>'moderator' THEN RAISE EXCEPTION 'review forbidden' USING ERRCODE='42501'; END IF;
 RETURN QUERY SELECT q.id,q.title,q.body,q.visibility,q.version,q.created_at FROM community.questions q
 WHERE q.visibility='pending' AND q.author_id<>actor
 AND (before_at IS NULL OR (q.created_at,q.id)>(before_at,before_id))
 ORDER BY q.created_at,q.id LIMIT 21;
END $$;
CREATE OR REPLACE FUNCTION community.review_question(session_hash bytea,target uuid,expected integer,
 approve boolean,rationale text,req uuid)
RETURNS TABLE(question_id uuid,question_version integer,question_visibility text,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; actor_role text; previous community.question_review_events%ROWTYPE; current_q community.questions%ROWTYPE;
BEGIN
 SELECT s.member_id,m.role INTO actor,actor_role FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF actor_role<>'moderator' THEN RAISE EXCEPTION 'review forbidden' USING ERRCODE='42501'; END IF;
 IF target IS NULL OR expected IS NULL OR expected<1 OR approve IS NULL OR req IS NULL
 OR rationale IS NULL OR length(btrim(rationale)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'invalid review' USING ERRCODE='22023';
 END IF;
 SELECT q.* INTO current_q FROM community.questions q WHERE q.id=target FOR UPDATE;
 IF current_q.id IS NULL THEN RAISE EXCEPTION 'question missing' USING ERRCODE='P0002'; END IF;
 IF current_q.author_id=actor THEN RAISE EXCEPTION 'self review forbidden' USING ERRCODE='42501'; END IF;
 SELECT e.* INTO previous FROM community.question_review_events e WHERE e.reviewer_id=actor AND e.request_id=req;
 IF previous.id IS NOT NULL THEN
  IF previous.question_id<>target OR previous.expected_version<>expected OR previous.publish<>approve OR previous.reason<>rationale THEN
   RAISE EXCEPTION 'review key conflict' USING ERRCODE='23505';
  END IF;
  replayed:=true;
 ELSE
  IF current_q.version<>expected OR current_q.visibility='hidden' OR (approve AND current_q.visibility<>'pending') THEN
   RAISE EXCEPTION 'review version conflict' USING ERRCODE='40001';
  END IF;
  INSERT INTO community.question_review_events(question_id,reviewer_id,request_id,expected_version,publish,reason)
  VALUES(target,actor,req,expected,approve,rationale);
  UPDATE community.questions q SET visibility=CASE WHEN approve THEN 'public' ELSE 'hidden' END,
  version=q.version+1,updated_at=now() WHERE q.id=target RETURNING q.* INTO current_q;
  replayed:=false;
 END IF;
 question_id:=current_q.id;question_version:=current_q.version;question_visibility:=current_q.visibility;RETURN NEXT;
END $$;
REVOKE ALL ON FUNCTION community.question_review_queue(bytea,timestamptz,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.review_question(bytea,uuid,integer,boolean,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.question_review_queue(bytea,timestamptz,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.review_question(bytea,uuid,integer,boolean,text,uuid) TO shilie_pvapp;
COMMIT;
