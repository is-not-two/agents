BEGIN;
CREATE OR REPLACE FUNCTION community.add_attachment_once(
 session_hash bytea, target_post uuid, upload_name text, upload_type text, upload_bytes bytea,
 expected_version integer, member_limit bigint, total_limit bigint
) RETURNS TABLE(id uuid,state text,post_version integer,post_state text,outcome text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; target community.posts%ROWTYPE; previous community.attachments%ROWTYPE;
 amount bigint; used bigint; new_id uuid;
BEGIN
 IF upload_bytes IS NULL OR octet_length(upload_bytes) NOT BETWEEN 1 AND 1048576
 OR upload_name IS NULL OR length(btrim(upload_name)) NOT BETWEEN 1 AND 150
 OR upload_name ~ '[[:cntrl:]]' OR position('/' in upload_name)>0 OR position(chr(92) in upload_name)>0
 OR upload_type IS NULL OR upload_type NOT IN ('image/png','image/jpeg','application/pdf','text/plain',
 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
 OR member_limit IS NULL OR total_limit IS NULL OR member_limit<1048576 OR total_limit<member_limit THEN
  RAISE EXCEPTION 'invalid attachment or quota' USING ERRCODE='22023';
 END IF;
 SELECT s.member_id INTO actor FROM community.sessions s
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN outcome:='unauthenticated';RETURN NEXT;RETURN;END IF;
 -- Admission/commit is serialized, so two authors cannot overspend the same storage budget.
 PERFORM pg_advisory_xact_lock(hashtextextended('community.attachment-storage',0));
 SELECT p.* INTO target FROM community.posts p WHERE p.id=target_post AND p.author_id=actor FOR UPDATE;
 IF NOT FOUND THEN outcome:='forbidden';RETURN NEXT;RETURN;END IF;
 post_version:=target.version;
 post_state:=target.state;
 SELECT a.* INTO previous FROM community.attachments a JOIN community.attachment_content c ON c.attachment_id=a.id
 WHERE a.post_id=target_post AND a.filename=btrim(upload_name) AND a.media_type=upload_type
 AND c.payload=upload_bytes LIMIT 1;
 IF FOUND THEN
  id:=previous.id;state:=previous.scan_state;outcome:='replayed';RETURN NEXT;RETURN;
 END IF;
 IF target.state<>'pending' THEN outcome:='forbidden';RETURN NEXT;RETURN;END IF;
 IF expected_version IS NOT NULL AND target.version<>expected_version THEN
  outcome:='conflict';RETURN NEXT;RETURN;
 END IF;
 SELECT count(*) INTO amount FROM community.attachments a WHERE a.post_id=target_post;
 IF amount>=3 THEN outcome:='full';RETURN NEXT;RETURN;END IF;
 SELECT coalesce(sum(a.bytes),0) INTO used FROM community.attachments a JOIN community.posts p ON p.id=a.post_id
 WHERE p.author_id=actor;
 IF used+octet_length(upload_bytes)>member_limit THEN outcome:='quota';RETURN NEXT;RETURN;END IF;
 SELECT coalesce(sum(a.bytes),0) INTO used FROM community.attachments a;
 IF used+octet_length(upload_bytes)>total_limit THEN outcome:='quota';RETURN NEXT;RETURN;END IF;
 new_id:=gen_random_uuid();
 INSERT INTO community.attachments(id,post_id,object_key,filename,media_type,bytes)
 VALUES(new_id,target_post,gen_random_uuid(),btrim(upload_name),upload_type,octet_length(upload_bytes));
 INSERT INTO community.attachment_content(attachment_id,payload) VALUES(new_id,upload_bytes);
 UPDATE community.posts p SET version=p.version+1 WHERE p.id=target_post RETURNING p.version INTO post_version;
 id:=new_id;state:='pending';outcome:='created';RETURN NEXT;
END $$;
REVOKE ALL ON FUNCTION community.add_attachment_once(bytea,uuid,text,text,bytea,integer,bigint,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.add_attachment_once(bytea,uuid,text,text,bytea,integer,bigint,bigint) TO shilie_pvapp;
REVOKE INSERT ON community.attachments FROM shilie_pvapp;
REVOKE INSERT(id,post_id,object_key,filename,media_type,bytes) ON community.attachments FROM shilie_pvapp;
REVOKE INSERT ON community.attachment_content FROM shilie_pvapp;

CREATE OR REPLACE FUNCTION community.remove_attachment_once(
 session_hash bytea,target_post uuid,target_file uuid,expected_version integer
) RETURNS TABLE(post_version integer,post_state text,outcome text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; target community.posts%ROWTYPE; found_file uuid;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN outcome:='unauthenticated';RETURN NEXT;RETURN;END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('community.attachment-storage',0));
 SELECT p.* INTO target FROM community.posts p WHERE p.id=target_post AND p.author_id=actor FOR UPDATE;
 IF NOT FOUND THEN outcome:='forbidden';RETURN NEXT;RETURN;END IF;
 post_version:=target.version;post_state:=target.state;
 SELECT a.id INTO found_file FROM community.attachments a WHERE a.id=target_file AND a.post_id=target_post;
 IF NOT FOUND THEN outcome:='missing';RETURN NEXT;RETURN;END IF;
 IF target.state NOT IN ('pending','rejected','withdrawn') THEN outcome:='forbidden';RETURN NEXT;RETURN;END IF;
 IF expected_version IS NULL OR target.version<>expected_version THEN outcome:='conflict';RETURN NEXT;RETURN;END IF;
 DELETE FROM community.attachments a WHERE a.id=found_file;
 UPDATE community.posts p SET version=p.version+1 WHERE p.id=target_post RETURNING p.version INTO post_version;
 outcome:='removed';RETURN NEXT;
END $$;
REVOKE ALL ON FUNCTION community.remove_attachment_once(bytea,uuid,uuid,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.remove_attachment_once(bytea,uuid,uuid,integer) TO shilie_pvapp;
COMMIT;
