BEGIN;
CREATE TABLE IF NOT EXISTS community.explore_spaces (
 member_id uuid PRIMARY KEY REFERENCES community.members(id) ON DELETE CASCADE,
 body jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(body)='object' AND octet_length(body::text)<=1048576),
 revision bigint NOT NULL DEFAULT 0,
 usage_day date NOT NULL DEFAULT CURRENT_DATE,
 calls integer NOT NULL DEFAULT 0
);
REVOKE ALL ON community.explore_spaces FROM PUBLIC;
CREATE OR REPLACE FUNCTION community.personal_space(token bytea, expected uuid, action text, rev bigint, payload jsonb, daily integer)
RETURNS TABLE(body jsonb, revision bigint, used integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE today date := (now() AT TIME ZONE 'Asia/Shanghai')::date;
BEGIN
 IF NOT EXISTS (SELECT FROM community.sessions s JOIN community.members m ON m.id=s.member_id
    WHERE s.token_digest=token AND s.expires_at>now() AND m.id=expected AND m.status='active')
 THEN RAISE EXCEPTION 'session expired' USING ERRCODE='28000'; END IF;
 INSERT INTO community.explore_spaces(member_id) VALUES(expected) ON CONFLICT DO NOTHING;
 IF action='save' THEN
   UPDATE community.explore_spaces p SET body=payload,revision=p.revision+1
     WHERE p.member_id=expected AND p.revision=rev;
   IF NOT FOUND THEN RAISE EXCEPTION 'stale' USING ERRCODE='40001'; END IF;
 ELSIF action='charge' THEN
   UPDATE community.explore_spaces p SET calls=CASE WHEN usage_day=today THEN calls+1 ELSE 1 END,usage_day=today
     WHERE p.member_id=expected AND (usage_day<>today OR calls<daily);
   IF NOT FOUND THEN RETURN; END IF;
 ELSIF action<>'read' THEN RAISE EXCEPTION 'invalid action'; END IF;
 RETURN QUERY SELECT p.body,p.revision,CASE WHEN usage_day=today THEN calls ELSE 0 END
 FROM community.explore_spaces p WHERE p.member_id=expected;
END $$;
REVOKE ALL ON FUNCTION community.personal_space(bytea,uuid,text,bigint,jsonb,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.personal_space(bytea,uuid,text,bigint,jsonb,integer) TO shilie_pvapp;
COMMIT;
