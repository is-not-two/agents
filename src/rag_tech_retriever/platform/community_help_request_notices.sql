-- Step 25: request-level notifications on top of case events.
-- Case events already notify the other party. Request-level actions either bump the
-- request version (review / close -> help_request_events) or leave it untouched
-- (apply / update_application / withdraw -> direct row with request_id + kind).
-- Recipients are computed server-side; rows never carry the other party's context.
BEGIN;

ALTER TABLE community.help_notifications
 ADD COLUMN IF NOT EXISTS request_event_id bigint REFERENCES community.help_request_events(id);
ALTER TABLE community.help_notifications
 ADD COLUMN IF NOT EXISTS request_id uuid REFERENCES community.help_requests(id);
ALTER TABLE community.help_notifications ADD COLUMN IF NOT EXISTS kind text;
ALTER TABLE community.help_notifications ALTER COLUMN event_id DROP NOT NULL;

-- 旧版只覆盖 event_id / request_event_id 两个来源；加上直接通知后要重建成三选一。
ALTER TABLE community.help_notifications DROP CONSTRAINT IF EXISTS help_notification_one_event;
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.help_notifications'::regclass
               AND conname='help_notification_one_event') THEN
  ALTER TABLE community.help_notifications ADD CONSTRAINT help_notification_one_event
   CHECK (num_nonnulls(event_id,request_event_id,request_id)=1);
 END IF;
END $$;
-- 直接通知没有事件行可 join，必须自带 kind 才能渲染。
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='community.help_notifications'::regclass
               AND conname='help_notification_direct_kind') THEN
  ALTER TABLE community.help_notifications ADD CONSTRAINT help_notification_direct_kind
   CHECK (request_id IS NULL OR kind IS NOT NULL);
 END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS help_notification_request_event
 ON community.help_notifications(request_event_id,recipient_id) WHERE request_event_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS help_notification_direct
 ON community.help_notifications(request_id,kind,recipient_id) WHERE request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS help_notification_case_event
 ON community.help_notifications(event_id,recipient_id) WHERE event_id IS NOT NULL;

-- 列表同时覆盖三类来源，并给出 request_id 让前端能跳到需求详情。
DROP FUNCTION IF EXISTS community.help_notifications_page(bytea,timestamptz,bigint);
CREATE FUNCTION community.help_notifications_page(session_hash bytea,before_at timestamptz,before_id bigint)
RETURNS TABLE(id bigint,case_id uuid,request_id uuid,kind text,reason text,new_version integer,title text,
 case_state text,visibility text,read_at timestamptz,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_actor(session_hash);
 RETURN QUERY
 SELECT t.id,t.case_id,t.request_id,t.kind,t.reason,t.new_version,t.title,t.case_state,t.visibility,t.read_at,t.created_at
 FROM (
  SELECT n.id,c.id AS case_id,h.id AS request_id,e.kind,e.reason,e.new_version,
   CASE WHEN h.visibility='public' THEN h.title ELSE '不公开的协作' END AS title,
   c.state AS case_state,h.visibility,n.read_at,n.created_at
  FROM community.help_notifications n
  JOIN community.help_case_events e ON e.id=n.event_id
  JOIN community.help_cases c ON c.id=e.case_id
  JOIN community.help_requests h ON h.id=c.request_id
  WHERE n.recipient_id=actor AND n.event_id IS NOT NULL
  UNION ALL
  SELECT n.id,NULL::uuid,h.id,e.kind,e.reason,e.new_version,
   CASE WHEN h.visibility='public' THEN h.title ELSE '不公开的协作' END,
   h.state,h.visibility,n.read_at,n.created_at
  FROM community.help_notifications n
  JOIN community.help_request_events e ON e.id=n.request_event_id
  JOIN community.help_requests h ON h.id=e.request_id
  WHERE n.recipient_id=actor AND n.request_event_id IS NOT NULL
  UNION ALL
  SELECT n.id,NULL::uuid,h.id,n.kind,''::text,0,
   CASE WHEN h.visibility='public' THEN h.title ELSE '不公开的需求' END,
   h.state,h.visibility,n.read_at,n.created_at
  FROM community.help_notifications n
  JOIN community.help_requests h ON h.id=n.request_id
  WHERE n.recipient_id=actor AND n.request_id IS NOT NULL
 ) t
 WHERE before_at IS NULL OR (t.created_at,t.id)<(before_at,before_id)
 ORDER BY t.created_at DESC,t.id DESC LIMIT 21;
END $$;

-- 补丁一：review / close 走请求版本事件（这两条命令都会 bump version）。
DO $requestnotice$
DECLARE original text; candidate text; bound text;
 declare_anchor text:='reason text;parent uuid;request_old_version integer:=0;';
 event_anchor text:=$anchor$VALUES(h.id,actor,command,request_old_version,h.version,coalesce(reason,''))$anchor$;
 replays text:=$replays$result:=result||jsonb_build_object('replayed',false);$replays$;
BEGIN
 SELECT pg_get_functiondef('community.help_command(bytea,text,uuid,integer,uuid,jsonb)'::regprocedure) INTO original;
 IF strpos(original,'request_event_id bigint;')>0 AND strpos(original,'help_notifications(request_event_id')>0 THEN
  RETURN; -- 已应用
 END IF;
 IF array_length(string_to_array(original,declare_anchor),1)<>2
 OR array_length(string_to_array(original,event_anchor),1)<>2
 OR array_length(string_to_array(original,replays),1)<>2 THEN
  RAISE EXCEPTION 'Unexpected help_command definition;refuse partial replacement';
 END IF;
 candidate:=replace(original,declare_anchor,declare_anchor||'request_event_id bigint;');
 bound:=event_anchor||' RETURNING id INTO request_event_id;'
  ||E'\n  IF command=''review'' THEN\n'
  ||E'   INSERT INTO community.help_notifications(request_event_id,recipient_id)\n'
  ||E'   VALUES(request_event_id,h.requester_id) ON CONFLICT DO NOTHING;\n'
  ||E'  ELSIF command=''close'' THEN\n'
  ||E'   INSERT INTO community.help_notifications(request_event_id,recipient_id)\n'
  ||E'   SELECT request_event_id,p.applicant_id FROM community.help_applications p\n'
  ||E'   WHERE p.request_id=h.id AND p.state<>''withdrawn'' AND p.applicant_id<>actor\n'
  ||E'   ON CONFLICT DO NOTHING;\n'
  ||E'  END IF';
 candidate:=replace(candidate,event_anchor,bound);
 IF strpos(candidate,'request_event_id bigint;')=0
 OR strpos(candidate,'help_notifications(request_event_id')=0 THEN
  RAISE EXCEPTION 'Replacement incomplete;refuse to install';
 END IF;
 EXECUTE candidate;
END $requestnotice$;

-- 补丁二：apply / update_application / withdraw 不改请求版本（否则会把作者的
-- expected_version 弄失效），因此用直接通知；kind 由命令本身决定。
DO $appnotice$
DECLARE original text; candidate text;
 result_anchor text:=$q$result:=jsonb_build_object('id',a.id,'version',a.version,'state',a.state,'request_id',h.id);$q$;
BEGIN
 SELECT pg_get_functiondef('community.help_command(bytea,text,uuid,integer,uuid,jsonb)'::regprocedure) INTO original;
 IF strpos(original,'help_notifications(request_id,kind,recipient_id)')>0 THEN
  RETURN; -- 已应用
 END IF;
 IF array_length(string_to_array(original,result_anchor),1)<>2 THEN
  RAISE EXCEPTION 'Unexpected application branch;refuse partial replacement';
 END IF;
 candidate:=replace(original,result_anchor,
  E'IF command IN (''apply'',''update_application'',''withdraw'') THEN\n'
  ||E'    INSERT INTO community.help_notifications(request_id,kind,recipient_id)\n'
  ||E'    VALUES(h.id,command,h.requester_id) ON CONFLICT DO NOTHING;\n'
  ||E'   END IF;\n   '||result_anchor);
 IF strpos(candidate,'help_notifications(request_id,kind,recipient_id)')=0 THEN
  RAISE EXCEPTION 'Application replacement incomplete;refuse to install';
 END IF;
 EXECUTE candidate;
END $appnotice$;

REVOKE ALL ON FUNCTION community.help_notifications_page(bytea,timestamptz,bigint) FROM PUBLIC,shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.help_notifications_page(bytea,timestamptz,bigint) TO shilie_pvapp;
COMMIT;
