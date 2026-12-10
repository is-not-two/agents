-- Step 26: member governance (suspend / restore / role / revoke sessions) with audit.
-- Rules that matter: an actor cannot govern themselves, the workspace-owner identity is
-- never a target, the last active moderator cannot be suspended or demoted, and a
-- suspension revokes every existing session so it takes effect immediately. Every
-- accepted command writes an audit row with before/after state and the request id.
BEGIN;

ALTER TABLE community.members ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'active';
ALTER TABLE community.members ADD COLUMN IF NOT EXISTS status_reason text NOT NULL DEFAULT '';
ALTER TABLE community.members ADD COLUMN IF NOT EXISTS status_changed_at timestamptz;
ALTER TABLE community.members ADD COLUMN IF NOT EXISTS status_changed_by uuid REFERENCES community.members(id);
ALTER TABLE community.members ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1;
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.members'::regclass
               AND conname='member_status_valid') THEN
  ALTER TABLE community.members ADD CONSTRAINT member_status_valid
   CHECK (status IN ('active','suspended'));
 END IF;
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.members'::regclass
               AND conname='member_status_reason_len') THEN
  ALTER TABLE community.members ADD CONSTRAINT member_status_reason_len
   CHECK (length(status_reason)<=500);
 END IF;
END $$;
CREATE INDEX IF NOT EXISTS member_status ON community.members(status,id);

CREATE TABLE IF NOT EXISTS community.member_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 actor_id uuid NOT NULL REFERENCES community.members(id),
 target_id uuid NOT NULL REFERENCES community.members(id),
 action text NOT NULL CHECK(action IN ('suspend','restore','set_role','revoke_sessions')),
 before_state jsonb NOT NULL,
 after_state jsonb NOT NULL,
 reason text NOT NULL DEFAULT '' CHECK(length(reason)<=500),
 request_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS member_audit_target ON community.member_audit(target_id,id DESC);
CREATE INDEX IF NOT EXISTS member_audit_actor ON community.member_audit(actor_id,id DESC);

CREATE TABLE IF NOT EXISTS community.member_admin_operations (
 actor_id uuid NOT NULL REFERENCES community.members(id) ON DELETE CASCADE,
 request_key uuid NOT NULL,
 fingerprint text NOT NULL,
 result jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(actor_id,request_key)
);

-- 执行者必须是"在职的 moderator"；停用中的账号即使持有会话也不能治理别人。
CREATE OR REPLACE FUNCTION community.member_admin_actor(session_hash bytea) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp()
 AND m.role='moderator' AND m.status='active';
 RETURN actor;
END $$;

CREATE OR REPLACE FUNCTION community.member_admin_command(
 session_hash bytea, command text, target uuid, expected integer, req uuid, payload jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; t community.members%ROWTYPE; previous community.member_admin_operations%ROWTYPE;
 fingerprint text; new_role text; new_status text; reason text := ''; before_state jsonb; after_state jsonb;
 revoked integer := 0; result jsonb; active_moderators integer;
BEGIN
 IF command IS NULL OR command NOT IN ('suspend','restore','set_role','revoke_sessions')
 OR target IS NULL OR req IS NULL OR expected IS NULL OR expected<1
 OR payload IS NULL OR jsonb_typeof(payload)<>'object' OR octet_length(payload::text)>4096 THEN
  RAISE EXCEPTION 'invalid member command' USING ERRCODE='22023';
 END IF;
 actor:=community.member_admin_actor(session_hash);
 IF actor IS NULL THEN RAISE EXCEPTION 'moderator required' USING ERRCODE='42501'; END IF;
 reason:=coalesce(payload->>'reason','');
 IF length(reason)>500 THEN RAISE EXCEPTION 'reason too long' USING ERRCODE='22023'; END IF;
 IF command IN ('suspend','set_role') AND length(btrim(reason))<1 THEN
  RAISE EXCEPTION 'reason required' USING ERRCODE='22023';
 END IF;
 fingerprint:=encode(sha256(convert_to(jsonb_build_array(command,target,expected,payload)::text,'UTF8')),'hex');
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||req::text,0));
 SELECT o.* INTO previous FROM community.member_admin_operations o WHERE o.actor_id=actor AND o.request_key=req;
 IF previous.actor_id IS NOT NULL THEN
  IF previous.fingerprint<>fingerprint THEN RAISE EXCEPTION 'operation key conflict' USING ERRCODE='23505'; END IF;
  RETURN previous.result||jsonb_build_object('replayed',true);
 END IF;
 SELECT m.* INTO t FROM community.members m WHERE m.id=target FOR UPDATE;
 IF t.id IS NULL THEN RAISE EXCEPTION 'unavailable' USING ERRCODE='P0002'; END IF;
 IF t.id=actor THEN RAISE EXCEPTION 'cannot govern yourself' USING ERRCODE='42501'; END IF;
 IF t.subject='system:workspace-owner' THEN RAISE EXCEPTION 'owner identity is not governable' USING ERRCODE='42501'; END IF;
 IF t.version<>expected THEN RAISE EXCEPTION 'stale member' USING ERRCODE='40001'; END IF;
 before_state:=jsonb_build_object('status',t.status,'role',t.role,'reason',t.status_reason);
 new_role:=t.role;new_status:=t.status;
 IF command='suspend' THEN
  IF t.status='suspended' THEN RAISE EXCEPTION 'already suspended' USING ERRCODE='40001'; END IF;
  IF t.role='moderator' THEN
   SELECT count(*) INTO active_moderators FROM community.members m WHERE m.role='moderator' AND m.status='active';
   IF active_moderators<=1 THEN RAISE EXCEPTION 'last moderator' USING ERRCODE='40001'; END IF;
  END IF;
  new_status:='suspended';
 ELSIF command='restore' THEN
  IF t.status='active' THEN RAISE EXCEPTION 'already active' USING ERRCODE='40001'; END IF;
  new_status:='active';
 ELSIF command='set_role' THEN
  new_role:=coalesce(payload->>'role','');
  IF new_role NOT IN ('member','moderator') THEN RAISE EXCEPTION 'invalid role' USING ERRCODE='22023'; END IF;
  IF new_role=t.role THEN RAISE EXCEPTION 'role unchanged' USING ERRCODE='40001'; END IF;
  IF t.role='moderator' THEN
   SELECT count(*) INTO active_moderators FROM community.members m WHERE m.role='moderator' AND m.status='active';
   IF active_moderators<=1 THEN RAISE EXCEPTION 'last moderator' USING ERRCODE='40001'; END IF;
  END IF;
  -- 降级为普通成员时同时收回管理会话：否则旧会话仍带着 moderator 权限。
  IF new_role='member' THEN
   DELETE FROM community.sessions WHERE member_id=t.id;
   GET DIAGNOSTICS revoked=ROW_COUNT;
  END IF;
 ELSIF command='revoke_sessions' THEN
  DELETE FROM community.sessions WHERE member_id=t.id;
  GET DIAGNOSTICS revoked=ROW_COUNT;
 END IF;
 IF new_status<>t.status OR new_role<>t.role OR command='revoke_sessions' THEN
  -- 只有状态真的改变时才动 status_reason / status_changed_*：单纯的踢下线不能
  -- 抹掉停用原因，也不能把停用账号标成刚变更。
  UPDATE community.members SET status=new_status,role=new_role,
   status_reason=CASE WHEN new_status='suspended' AND new_status<>t.status THEN btrim(reason)
                      WHEN new_status='active' AND new_status<>t.status THEN ''
                      ELSE status_reason END,
   status_changed_at=CASE WHEN new_status<>t.status THEN clock_timestamp() ELSE status_changed_at END,
   status_changed_by=CASE WHEN new_status<>t.status THEN actor ELSE status_changed_by END,
   version=version+1
  WHERE id=t.id RETURNING * INTO t;
 END IF;
 IF command='suspend' THEN
  DELETE FROM community.sessions WHERE member_id=t.id;
  GET DIAGNOSTICS revoked=ROW_COUNT;
 END IF;
 after_state:=jsonb_build_object('status',t.status,'role',t.role,'reason',t.status_reason);
 INSERT INTO community.member_audit(actor_id,target_id,action,before_state,after_state,reason,request_id)
 VALUES(actor,t.id,command,before_state,after_state,btrim(reason),req);
 result:=jsonb_build_object('id',t.id,'version',t.version,'status',t.status,'role',t.role,
  'sessions_revoked',revoked,'reason',t.status_reason);
 INSERT INTO community.member_admin_operations(actor_id,request_key,fingerprint,result) VALUES(actor,req,fingerprint,result);
 RETURN result;
END $$;

-- 名单：只给治理者看，含会话数与最近一次治理动作，不含任何凭据。
DROP FUNCTION IF EXISTS community.member_admin_page(bytea,text,uuid);
CREATE FUNCTION community.member_admin_page(session_hash bytea, q text, before_id uuid)
RETURNS TABLE(id uuid,display_name text,role text,status text,status_reason text,version integer,
 sessions integer,created_at timestamptz,last_action text,last_action_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF community.member_admin_actor(session_hash) IS NULL THEN
  RAISE EXCEPTION 'moderator required' USING ERRCODE='42501';
 END IF;
 RETURN QUERY
 SELECT m.id,m.display_name,m.role,m.status,m.status_reason,m.version,
  (SELECT count(*)::integer FROM community.sessions s WHERE s.member_id=m.id AND s.expires_at>clock_timestamp()),
  m.created_at,
  (SELECT a.action FROM community.member_audit a WHERE a.target_id=m.id ORDER BY a.id DESC LIMIT 1),
  (SELECT a.created_at FROM community.member_audit a WHERE a.target_id=m.id ORDER BY a.id DESC LIMIT 1)
 FROM community.members m
 WHERE m.subject<>'system:workspace-owner'
 AND (q IS NULL OR btrim(q)='' OR strpos(lower(m.display_name),lower(btrim(q)))>0)
 AND (before_id IS NULL OR m.id>before_id)
 ORDER BY m.id LIMIT 26;
END $$;

DROP FUNCTION IF EXISTS community.member_audit_page(bytea,uuid,bigint);
CREATE FUNCTION community.member_audit_page(session_hash bytea, target uuid, before_id bigint)
RETURNS TABLE(id bigint,actor_id uuid,actor_name text,target_id uuid,target_name text,action text,
 before_state jsonb,after_state jsonb,reason text,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF community.member_admin_actor(session_hash) IS NULL THEN
  RAISE EXCEPTION 'moderator required' USING ERRCODE='42501';
 END IF;
 RETURN QUERY
 -- 别名不能与参数同名（target / before_id），否则 PL/pgSQL 会把列引用判成歧义。
 SELECT a.id,a.actor_id,actor_member.display_name,a.target_id,target_member.display_name,a.action,
  a.before_state,a.after_state,a.reason,a.created_at
 FROM community.member_audit a
 JOIN community.members actor_member ON actor_member.id=a.actor_id
 JOIN community.members target_member ON target_member.id=a.target_id
 WHERE (target IS NULL OR a.target_id=target)
 AND (before_id IS NULL OR a.id<before_id)
 ORDER BY a.id DESC LIMIT 26;
END $$;

-- 邀请登录：停用中的账号既不能换新会话，邀请也不会被消耗（过期自然失效）。
CREATE OR REPLACE FUNCTION community.member_login(invitation_hash bytea, session_hash bytea, seconds integer)
RETURNS TABLE(outcome text,member_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE target uuid; state text;
BEGIN
 IF invitation_hash IS NULL OR octet_length(invitation_hash)<>32
 OR session_hash IS NULL OR octet_length(session_hash)<>32
 OR seconds IS NULL OR seconds NOT BETWEEN 60 AND 2592000 THEN
  RAISE EXCEPTION 'invalid login' USING ERRCODE='22023';
 END IF;
 SELECT i.member_id,m.status INTO target,state FROM community.invitations i
 JOIN community.members m ON m.id=i.member_id
 WHERE i.digest=invitation_hash AND i.expires_at>clock_timestamp() FOR UPDATE OF i;
 IF target IS NULL THEN outcome:='invalid';member_id:=NULL;RETURN NEXT;RETURN;END IF;
 IF state<>'active' THEN outcome:='suspended';member_id:=NULL;RETURN NEXT;RETURN;END IF;
 DELETE FROM community.invitations WHERE digest=invitation_hash;
 INSERT INTO community.sessions(token_digest,member_id,expires_at)
 VALUES(session_hash,target,clock_timestamp()+seconds*interval '1 second');
 outcome:='ok';member_id:=target;RETURN NEXT;
END $$;

-- 补发邀请同样不能绕过停用。
CREATE OR REPLACE FUNCTION community.return_member_invite(actor uuid, token_hash bytea)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF token_hash IS NULL OR octet_length(token_hash)<>32 THEN
  RAISE EXCEPTION 'invalid invitation' USING ERRCODE='22023';
 END IF;
 PERFORM 1 FROM community.members m WHERE m.id=actor AND m.subject='invited:'||actor::text
 AND m.role='member' AND m.status='active' FOR NO KEY UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 DELETE FROM community.invitations WHERE member_id=actor;
 INSERT INTO community.invitations(digest,member_id,expires_at)
 VALUES(token_hash,actor,now()+interval '24 hours');
 RETURN actor;
END $$;

REVOKE ALL ON community.member_audit,community.member_admin_operations FROM PUBLIC;
REVOKE ALL ON FUNCTION community.member_admin_actor(bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.member_admin_command(bytea,text,uuid,integer,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.member_admin_page(bytea,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.member_audit_page(bytea,uuid,bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.member_login(bytea,bytea,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.return_member_invite(uuid,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.member_admin_command(bytea,text,uuid,integer,uuid,jsonb) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.member_admin_page(bytea,text,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.member_audit_page(bytea,uuid,bigint) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.member_login(bytea,bytea,integer) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.return_member_invite(uuid,bytea) TO shilie_pvapp;
COMMIT;
