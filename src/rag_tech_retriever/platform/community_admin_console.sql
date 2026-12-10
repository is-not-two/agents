-- Step 32: 管理后台只读投影（组织总览 / 审核队列 / 在线会话）。
-- 三个函数都是 SECURITY DEFINER + 只读，授权统一复用 community.member_admin_actor：
-- 只有「在职 moderator」的会话才能读，停用账号即使持有会话也读不到。
-- 不返回任何凭据：sessions 只暴露成员与时间，绝不返回 token_digest。
BEGIN;

DROP FUNCTION IF EXISTS community.admin_overview(bytea);
CREATE FUNCTION community.admin_overview(session_hash bytea) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 IF community.member_admin_actor(session_hash) IS NULL THEN
  RAISE EXCEPTION 'moderator required' USING ERRCODE='42501';
 END IF;
 RETURN jsonb_build_object(
  'generated_at', clock_timestamp(),
  'members', (SELECT jsonb_build_object(
    'total', count(*),
    'moderators', count(*) FILTER (WHERE m.role='moderator'),
    'plain_members', count(*) FILTER (WHERE m.role='member'),
    'active', count(*) FILTER (WHERE m.status='active'),
    'suspended', count(*) FILTER (WHERE m.status='suspended'),
    'workspace_owner', count(*) FILTER (WHERE m.subject='system:workspace-owner'))
   FROM community.members m),
  'invitations', (SELECT jsonb_build_object(
    'pending', count(*),
    'next_expiry', min(i.expires_at))
   FROM community.invitations i WHERE i.expires_at>clock_timestamp()),
  'sessions', (SELECT jsonb_build_object(
    'live', count(*) FILTER (WHERE s.expires_at>clock_timestamp()),
    'expired', count(*) FILTER (WHERE s.expires_at<=clock_timestamp()),
    'members_with_live', count(DISTINCT s.member_id) FILTER (WHERE s.expires_at>clock_timestamp()))
   FROM community.sessions s),
  'posts', (SELECT jsonb_build_object(
    'draft', count(*) FILTER (WHERE p.state='draft'),
    'pending', count(*) FILTER (WHERE p.state='pending'),
    'published', count(*) FILTER (WHERE p.state='published'),
    'rejected', count(*) FILTER (WHERE p.state='rejected'),
    'withdrawn', count(*) FILTER (WHERE p.state='withdrawn'),
    'oldest_pending_seconds', coalesce(extract(epoch FROM clock_timestamp()-min(p.created_at) FILTER (WHERE p.state='pending'))::bigint,0))
   FROM community.posts p),
  'questions', (SELECT jsonb_build_object(
    'open', count(*) FILTER (WHERE q.state='open'),
    'resolved', count(*) FILTER (WHERE q.state='resolved'),
    'public', count(*) FILTER (WHERE q.visibility='public'),
    'pending_visibility', count(*) FILTER (WHERE q.visibility='pending'),
    'hidden', count(*) FILTER (WHERE q.visibility='hidden'),
    'oldest_pending_seconds', coalesce(extract(epoch FROM clock_timestamp()-min(q.created_at) FILTER (WHERE q.visibility='pending'))::bigint,0))
   FROM community.questions q),
  'audit', (SELECT jsonb_build_object(
    'total', count(*),
    'last_24h', count(*) FILTER (WHERE a.created_at>clock_timestamp()-interval '24 hours'))
   FROM community.member_audit a),
  'recent_audit', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.id DESC),'[]'::jsonb) FROM (
    SELECT a.id,a.action,a.reason,a.created_at,
     actor_member.display_name AS actor_name, target_member.display_name AS target_name
    FROM community.member_audit a
    JOIN community.members actor_member ON actor_member.id=a.actor_id
    JOIN community.members target_member ON target_member.id=a.target_id
    ORDER BY a.id DESC LIMIT 5) x)
 );
END $$;

-- 审核队列：待审帖子 + 待定可见性问题，一次返回，避免前端两次往返。
DROP FUNCTION IF EXISTS community.admin_moderation_queue(bytea,integer);
CREATE FUNCTION community.admin_moderation_queue(session_hash bytea, max_rows integer) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; cap integer;
BEGIN
 IF community.member_admin_actor(session_hash) IS NULL THEN
  RAISE EXCEPTION 'moderator required' USING ERRCODE='42501';
 END IF;
 cap:=least(greatest(coalesce(max_rows,25),1),50);
 RETURN jsonb_build_object(
  'posts', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.created_at, x.id),'[]'::jsonb) FROM (
    SELECT p.id,p.title,substring(p.body from 1 for 280) AS excerpt,p.version,p.score,p.state,
     p.created_at,m.id AS author_id,m.display_name AS author_name,m.status AS author_status,
     extract(epoch FROM clock_timestamp()-p.created_at)::bigint AS waiting_seconds
    FROM community.posts p JOIN community.members m ON m.id=p.author_id
    WHERE p.state='pending' ORDER BY p.created_at,p.id LIMIT cap) x),
  'questions', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.created_at, x.id),'[]'::jsonb) FROM (
    SELECT q.id,q.title,substring(q.body from 1 for 280) AS excerpt,q.version,q.state,q.visibility,
     q.created_at,m.id AS author_id,m.display_name AS author_name,m.status AS author_status,
     extract(epoch FROM clock_timestamp()-q.created_at)::bigint AS waiting_seconds
    FROM community.questions q JOIN community.members m ON m.id=q.author_id
    WHERE q.visibility='pending' ORDER BY q.created_at,q.id LIMIT cap) x),
  'posts_total', (SELECT count(*) FROM community.posts p WHERE p.state='pending'),
  'questions_total', (SELECT count(*) FROM community.questions q WHERE q.visibility='pending'),
  'cap', cap
 );
END $$;

-- 在线会话：按成员聚合成「谁有几条会话」，token_digest 永不出库。
-- 粒度与写动作对齐：踢下线是按成员删全部会话，所以列表也一行一个成员。
DROP FUNCTION IF EXISTS community.admin_sessions(bytea,boolean,integer);
CREATE FUNCTION community.admin_sessions(session_hash bytea, include_expired boolean, max_rows integer) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; cap integer;
BEGIN
 IF community.member_admin_actor(session_hash) IS NULL THEN
  RAISE EXCEPTION 'moderator required' USING ERRCODE='42501';
 END IF;
 cap:=least(greatest(coalesce(max_rows,50),1),100);
 RETURN jsonb_build_object(
  'items', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.last_seen DESC),'[]'::jsonb) FROM (
    SELECT m.id AS member_id,m.display_name,m.role,m.status,m.version AS member_version,
     (m.subject='system:workspace-owner') AS workspace_owner,
     count(*)::integer AS session_count,
     min(s.created_at) AS first_seen,
     max(s.created_at) AS last_seen,
     max(s.expires_at) AS expires_at,
     bool_and(s.expires_at<=clock_timestamp()) AS all_expired
    FROM community.sessions s JOIN community.members m ON m.id=s.member_id
    WHERE include_expired OR s.expires_at>clock_timestamp()
    GROUP BY m.id,m.display_name,m.role,m.status,m.version,m.subject
    ORDER BY max(s.created_at) DESC LIMIT cap) x),
  'live_total', (SELECT count(*) FROM community.sessions s WHERE s.expires_at>clock_timestamp()),
  'expired_total', (SELECT count(*) FROM community.sessions s WHERE s.expires_at<=clock_timestamp()),
  'cap', cap
 );
END $$;

REVOKE ALL ON FUNCTION community.admin_overview(bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.admin_moderation_queue(bytea,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.admin_sessions(bytea,boolean,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.admin_overview(bytea) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.admin_moderation_queue(bytea,integer) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.admin_sessions(bytea,boolean,integer) TO shilie_pvapp;
COMMIT;
