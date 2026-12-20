BEGIN;
CREATE TABLE IF NOT EXISTS community.member_items (
 member_id uuid NOT NULL REFERENCES community.members(id) ON DELETE CASCADE,
 id uuid NOT NULL DEFAULT gen_random_uuid(),
 kind text NOT NULL CHECK(kind IN ('note','flow','task')),
 title text NOT NULL, content text NOT NULL DEFAULT '', steps jsonb NOT NULL DEFAULT '[]',
 source_id uuid, state text NOT NULL DEFAULT 'saved', results jsonb NOT NULL DEFAULT '[]',
 revision bigint NOT NULL DEFAULT 1, updated timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(member_id,id)
);
CREATE INDEX IF NOT EXISTS member_queue_idx ON community.member_items(updated) WHERE state IN ('queued','running');
REVOKE ALL ON community.member_items FROM PUBLIC,shilie_pvapp;
CREATE OR REPLACE FUNCTION community.member_action(tok bytea, uid uuid, op text, args jsonb, daily integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE item community.member_items; src community.member_items; note community.member_items;
 target uuid:=(args->>'id')::uuid; rev bigint:=(args->>'revision')::bigint;
 k text:=args->>'kind'; amount integer; result jsonb;
BEGIN
 IF NOT EXISTS(SELECT FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=tok AND s.expires_at>now() AND m.status='active' AND m.id=uid)
 THEN RAISE EXCEPTION 'login' USING ERRCODE='28000'; END IF;
 IF op='list' THEN
  SELECT coalesce(jsonb_agg(to_jsonb(i)-'member_id' ORDER BY updated DESC),'[]') INTO result
   FROM community.member_items i WHERE member_id=uid;
  RETURN result;
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(uid::text,293));
 IF target IS NOT NULL THEN
  SELECT * INTO item FROM community.member_items WHERE member_id=uid AND id=target FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'missing' USING ERRCODE='P0002'; END IF;
  IF item.revision IS DISTINCT FROM rev THEN RAISE EXCEPTION 'stale' USING ERRCODE='40001'; END IF;
 END IF;
 IF op='delete' AND target IS NOT NULL AND item.state NOT IN ('queued','running') THEN
  DELETE FROM community.member_items WHERE member_id=uid AND id=target;
  RETURN jsonb_build_object('deleted',target);
 ELSIF op='cancel' AND item.state IN ('queued','running') THEN
  UPDATE community.member_items SET state='cancelled',revision=revision+1,updated=now()
   WHERE member_id=uid AND id=target RETURNING * INTO item;
 ELSIF op='save' AND k IN ('note','flow') THEN
  IF target IS NULL THEN
   IF (SELECT count(*) FROM community.member_items WHERE member_id=uid AND kind=k)>=100 THEN
    RAISE EXCEPTION 'limit' USING ERRCODE='22023'; END IF;
   INSERT INTO community.member_items(member_id,kind,title,content,steps,source_id)
   VALUES(uid,k,args->>'title',args->>'content',args->'steps',(args->>'source_id')::uuid) RETURNING * INTO item;
  ELSIF k=item.kind THEN
   UPDATE community.member_items SET title=args->>'title',content=args->>'content',steps=args->'steps',
    source_id=(args->>'source_id')::uuid,revision=revision+1,updated=now()
    WHERE member_id=uid AND id=target RETURNING * INTO item;
  ELSE RAISE EXCEPTION 'kind' USING ERRCODE='22023'; END IF;
  IF k='flow' AND NOT EXISTS(SELECT FROM community.member_items WHERE member_id=uid AND id=item.source_id AND kind='note')
   THEN RAISE EXCEPTION 'note' USING ERRCODE='P0002'; END IF;
 ELSIF op='run' AND item.kind='flow' THEN
  src:=item;
  SELECT * INTO note FROM community.member_items WHERE member_id=uid AND id=src.source_id AND kind='note' FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'note' USING ERRCODE='P0002'; END IF;
  IF note.revision IS DISTINCT FROM (args->>'note_revision')::bigint THEN
   RAISE EXCEPTION 'changed' USING ERRCODE='40001'; END IF;
  IF EXISTS(SELECT FROM community.member_items WHERE member_id=uid AND state IN ('queued','running'))
   OR (SELECT count(*) FROM community.member_items WHERE member_id=uid AND kind='task')>=100
   THEN RAISE EXCEPTION 'limit' USING ERRCODE='22023'; END IF;
  amount:=jsonb_array_length(src.steps);
  IF amount NOT BETWEEN 1 AND 5 THEN RAISE EXCEPTION 'count' USING ERRCODE='22023'; END IF;
  PERFORM community.personal_space(tok,uid,'read',NULL,NULL,daily);
  UPDATE community.explore_spaces SET usage_day=(now() AT TIME ZONE 'Asia/Shanghai')::date,
   calls=amount+CASE WHEN usage_day=(now() AT TIME ZONE 'Asia/Shanghai')::date THEN calls ELSE 0 END
   WHERE member_id=uid AND amount+CASE WHEN usage_day=(now() AT TIME ZONE 'Asia/Shanghai')::date THEN calls ELSE 0 END<=daily;
  IF NOT FOUND THEN RETURN NULL; END IF;
  INSERT INTO community.member_items(member_id,kind,title,content,steps,source_id,state)
   VALUES(uid,'task',src.title,note.content,src.steps,src.id,'queued') RETURNING * INTO item;
 ELSE RAISE EXCEPTION 'operation' USING ERRCODE='22023'; END IF;
 RETURN to_jsonb(item)-'member_id';
END $$;
CREATE OR REPLACE FUNCTION community.member_tick(uid uuid, job uuid, expected bigint, answer text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE t community.member_items;
BEGIN
 IF job IS NULL THEN
  UPDATE community.member_items SET state='failed',revision=revision+1,updated=now()
   WHERE state='running' AND updated<now()-interval '10 minutes';
  SELECT i.* INTO t FROM community.member_items i JOIN community.members m ON m.id=i.member_id
   WHERE i.state='queued' AND m.status='active' ORDER BY i.updated FOR UPDATE OF i SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN NULL; END IF;
  UPDATE community.member_items SET state='running',revision=revision+1,updated=now()
   WHERE member_id=t.member_id AND id=t.id RETURNING * INTO t;
 ELSE
  UPDATE community.member_items i SET revision=revision+1,updated=now(),
   results=CASE WHEN answer IS NULL THEN results ELSE results||jsonb_build_array(answer) END,
   state=CASE WHEN answer IS NULL OR NOT EXISTS(SELECT FROM community.members WHERE id=uid AND status='active') THEN 'failed'
    WHEN jsonb_array_length(results)+1=jsonb_array_length(steps) THEN 'done' ELSE 'running' END
   WHERE member_id=uid AND id=job AND revision=expected AND state='running' RETURNING * INTO t;
  IF NOT FOUND THEN RETURN NULL; END IF;
 END IF;
 RETURN to_jsonb(t);
END $$;
REVOKE ALL ON FUNCTION community.member_action(bytea,uuid,text,jsonb,integer),community.member_tick(uuid,uuid,bigint,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.member_action(bytea,uuid,text,jsonb,integer),community.member_tick(uuid,uuid,bigint,text) TO shilie_pvapp;
COMMIT;