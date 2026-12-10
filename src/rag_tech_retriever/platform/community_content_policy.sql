BEGIN;
-- Immutable rule snapshots. No table access is granted to the application role.
CREATE TABLE IF NOT EXISTS community.content_policy_versions (
 revision bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 version text NOT NULL UNIQUE CHECK(version ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'),
 document text NOT NULL CHECK(octet_length(document) BETWEEN 1 AND 262144),
 digest text NOT NULL CHECK(digest ~ '^[a-f0-9]{64}$'),
 created_by uuid NOT NULL REFERENCES community.members(id),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(jsonb_typeof(document::jsonb)='object'),
 CHECK(document::jsonb->>'version'=version),
 CHECK(encode(sha256(convert_to(document,'UTF8')),'hex')=digest)
);
CREATE TABLE IF NOT EXISTS community.content_policy_head (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 revision bigint REFERENCES community.content_policy_versions(revision)
);
INSERT INTO community.content_policy_head(singleton) VALUES(true) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS community.content_policy_operations (
 actor_id uuid NOT NULL REFERENCES community.members(id),
 request_id uuid NOT NULL,
 fingerprint text NOT NULL,
 revision bigint NOT NULL REFERENCES community.content_policy_versions(revision),
 PRIMARY KEY(actor_id,request_id)
);

CREATE OR REPLACE FUNCTION community.content_policy_actor(session_hash bytea) RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; actor_role text;
BEGIN
 SELECT m.id,m.role INTO actor,actor_role FROM community.members m JOIN community.sessions s ON s.member_id=m.id
 WHERE s.token_digest=session_hash AND s.expires_at>statement_timestamp() AND m.status='active';
 IF actor IS NULL THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='28000'; END IF;
 IF actor_role<>'moderator' THEN RAISE EXCEPTION 'policy management forbidden' USING ERRCODE='42501'; END IF;
 RETURN actor;
END $$;

CREATE OR REPLACE FUNCTION community.content_policy_current()
RETURNS TABLE(revision bigint,document text,digest text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT v.revision,v.document,v.digest FROM community.content_policy_head h
 JOIN community.content_policy_versions v ON v.revision=h.revision WHERE h.singleton
$$;

CREATE OR REPLACE FUNCTION community.content_policy_read(session_hash bytea,target bigint DEFAULT NULL)
RETURNS TABLE(revision bigint,document text,digest text,created_at timestamptz,reason text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM community.content_policy_actor(session_hash);
 IF target IS NOT NULL AND NOT EXISTS(SELECT 1 FROM community.content_policy_versions v WHERE v.revision=target) THEN
  RAISE EXCEPTION 'policy revision not found' USING ERRCODE='P0002';
 END IF;
 RETURN QUERY SELECT v.revision,v.document,v.digest,v.created_at,v.reason
 FROM community.content_policy_versions v WHERE v.revision=COALESCE(target,
 (SELECT h.revision FROM community.content_policy_head h WHERE h.singleton));
END $$;

CREATE OR REPLACE FUNCTION community.content_policy_history(session_hash bytea,before_revision bigint DEFAULT NULL)
RETURNS TABLE(revision bigint,version text,digest text,created_at timestamptz,reason text,actor_name text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM community.content_policy_actor(session_hash);
 RETURN QUERY SELECT v.revision,v.version,v.digest,v.created_at,v.reason,m.display_name
 FROM community.content_policy_versions v JOIN community.members m ON m.id=v.created_by
 WHERE before_revision IS NULL OR v.revision<before_revision ORDER BY v.revision DESC LIMIT 21;
END $$;

CREATE OR REPLACE FUNCTION community.content_policy_publish(
 session_hash bytea,req uuid,expected bigint,expected_digest text,candidate text,explanation text,baseline text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; head bigint; old community.content_policy_versions%ROWTYPE;
 op community.content_policy_operations%ROWTYPE; fingerprint text; new_revision bigint; candidate_value jsonb;
BEGIN
 actor:=community.content_policy_actor(session_hash);
 IF req IS NULL OR expected IS NULL OR expected<0 OR expected_digest IS NULL
 OR expected_digest !~ '^[a-f0-9]{64}$' OR candidate IS NULL OR octet_length(candidate) NOT BETWEEN 1 AND 262144
 OR explanation IS NULL OR length(btrim(explanation)) NOT BETWEEN 1 AND 500 THEN
  RAISE EXCEPTION 'invalid policy command' USING ERRCODE='22023';
 END IF;
 candidate_value:=candidate::jsonb;
 IF jsonb_typeof(candidate_value)<>'object' OR candidate_value->>'version' IS NULL
 OR candidate_value->>'version' !~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$' THEN
  RAISE EXCEPTION 'invalid policy document' USING ERRCODE='22023';
 END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(expected,expected_digest,candidate,explanation)::text,'UTF8')),'hex');
 -- One lock guards first import, CAS, same-key retry and competing administrators.
 SELECT h.revision INTO head FROM community.content_policy_head h WHERE h.singleton FOR UPDATE;
 actor:=community.content_policy_actor(session_hash);
 SELECT * INTO op FROM community.content_policy_operations p WHERE p.actor_id=actor AND p.request_id=req;
 IF FOUND THEN
  IF op.fingerprint<>fingerprint THEN RAISE EXCEPTION 'request conflict' USING ERRCODE='23505'; END IF;
  RETURN jsonb_build_object('revision',op.revision,'current_revision',COALESCE(head,0),'replayed',true);
 END IF;
 IF COALESCE(head,0)<>expected THEN RAISE EXCEPTION 'policy version conflict' USING ERRCODE='40001'; END IF;
 IF head IS NULL THEN
  IF baseline IS NULL OR octet_length(baseline) NOT BETWEEN 1 AND 262144
  OR encode(sha256(convert_to(baseline,'UTF8')),'hex')<>expected_digest THEN
   RAISE EXCEPTION 'file baseline changed' USING ERRCODE='40001';
  END IF;
  INSERT INTO community.content_policy_versions(version,document,digest,created_by,reason)
  VALUES(baseline::jsonb->>'version',baseline,expected_digest,actor,'Initial import of configured file policy')
  RETURNING * INTO old;
 ELSE
  SELECT * INTO STRICT old FROM community.content_policy_versions v WHERE v.revision=head;
  IF old.digest<>expected_digest THEN RAISE EXCEPTION 'policy digest conflict' USING ERRCODE='40001'; END IF;
 END IF;
 IF candidate_value->>'version'=old.version THEN
  RAISE EXCEPTION 'publish requires a fresh policy version' USING ERRCODE='22023';
 END IF;
 INSERT INTO community.content_policy_versions(version,document,digest,created_by,reason)
 VALUES(candidate_value->>'version',candidate,encode(sha256(convert_to(candidate,'UTF8')),'hex'),actor,btrim(explanation))
 RETURNING revision INTO new_revision;
 UPDATE community.content_policy_head SET revision=new_revision WHERE singleton;
 INSERT INTO community.content_policy_operations(actor_id,request_id,fingerprint,revision) VALUES(actor,req,fingerprint,new_revision);
 RETURN jsonb_build_object('revision',new_revision,'current_revision',new_revision,'replayed',false);
END $$;

REVOKE ALL ON community.content_policy_versions,community.content_policy_head,community.content_policy_operations FROM PUBLIC,shilie_pvapp;
REVOKE ALL ON FUNCTION community.content_policy_actor(bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.content_policy_current() FROM PUBLIC;
REVOKE ALL ON FUNCTION community.content_policy_read(bytea,bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.content_policy_history(bytea,bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.content_policy_publish(bytea,uuid,bigint,text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.content_policy_current(),community.content_policy_read(bytea,bigint),
 community.content_policy_history(bytea,bigint),community.content_policy_publish(bytea,uuid,bigint,text,text,text,text) TO shilie_pvapp;
COMMIT;
