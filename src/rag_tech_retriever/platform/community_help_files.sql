BEGIN;
-- 私有协作附件：只在某个 help_case 的参与方之间可见，交付时引用，未放行不放行。
-- 与帖子附件（community.attachments）同构但独立：post 附件面向审稿，协作附件面向已确认的双方。
-- 放行口径由 session GUC shilie.attachment_release 决定：
--   clean（默认，fail-closed）：只有扫描判定 clean 的文件可交付/下载；
--   structural：本机没有 clamd 时，允许"离线结构校验通过"的文件以 unscanned 状态流转，
--               下载响应与页面必须标注未扫描。该口径只能由运维显式配置开启。

CREATE TABLE IF NOT EXISTS community.help_files (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 case_id uuid NOT NULL REFERENCES community.help_cases(id) ON DELETE CASCADE,
 uploader_id uuid NOT NULL REFERENCES community.members(id),
 filename text NOT NULL CHECK(length(btrim(filename)) BETWEEN 1 AND 150),
 media_type text NOT NULL CHECK(media_type IN ('image/png','image/jpeg','application/pdf','text/plain',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')),
 bytes integer NOT NULL CHECK(bytes BETWEEN 1 AND 1048576),
 delivery_id uuid,
 scan_state text NOT NULL DEFAULT 'pending' CHECK(scan_state IN ('pending','clean','rejected','unscanned')),
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK(filename !~ '[[:cntrl:]]'),
 CHECK(position('/' in filename)=0 AND position(chr(92) in filename)=0),
 FOREIGN KEY(case_id,delivery_id) REFERENCES community.help_deliveries(case_id,id)
);
CREATE INDEX IF NOT EXISTS help_files_case ON community.help_files(case_id,created_at,id);
CREATE INDEX IF NOT EXISTS help_files_uploader ON community.help_files(uploader_id);
CREATE INDEX IF NOT EXISTS help_files_pending ON community.help_files(id) WHERE scan_state='pending';

CREATE TABLE IF NOT EXISTS community.help_file_content (
 help_file_id uuid PRIMARY KEY REFERENCES community.help_files(id) ON DELETE CASCADE,
 payload bytea NOT NULL CHECK(octet_length(payload) BETWEEN 1 AND 1048576)
);

-- 上传：参与方本人、case 仍在协作期、同内容重复提交返回同一文件（可重放）。
CREATE OR REPLACE FUNCTION community.add_help_file_once(
 session_hash bytea, target_case uuid, upload_name text, upload_type text, upload_bytes bytea,
 member_limit bigint, total_limit bigint
) RETURNS TABLE(id uuid, scan_state text, outcome text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; target community.help_cases%ROWTYPE; previous community.help_files%ROWTYPE;
 amount integer; used bigint; new_id uuid; minimum_charge integer; initial_state text; release_mode text;
BEGIN
 minimum_charge:=coalesce(nullif(current_setting('shilie.attachment_minimum_bytes',true),''),'4096')::integer;
 release_mode:=coalesce(nullif(current_setting('shilie.attachment_release',true),''),'clean');
 IF upload_bytes IS NULL OR octet_length(upload_bytes) NOT BETWEEN 1 AND 1048576
 OR upload_name IS NULL OR length(btrim(upload_name)) NOT BETWEEN 1 AND 150
 OR upload_name ~ '[[:cntrl:]]' OR position('/' in upload_name)>0 OR position(chr(92) in upload_name)>0
 OR upload_type IS NULL OR upload_type NOT IN ('image/png','image/jpeg','application/pdf','text/plain',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
 OR member_limit IS NULL OR total_limit IS NULL OR member_limit<1048576 OR total_limit<member_limit
 OR minimum_charge<1024 OR minimum_charge>1048576 OR release_mode NOT IN ('clean','structural') THEN
  RAISE EXCEPTION 'invalid attachment or quota' USING ERRCODE='22023';
 END IF;
 SELECT s.member_id INTO actor FROM community.sessions s
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN outcome:='unauthenticated';RETURN NEXT;RETURN;END IF;
 -- 存储预算串行化：帖子附件与协作附件共用同一本账。
 PERFORM pg_advisory_xact_lock(hashtextextended('community.attachment-storage',0));
 SELECT p.* INTO target FROM community.help_cases p WHERE p.id=target_case AND actor IN(p.requester_id,p.helper_id) FOR UPDATE;
 IF NOT FOUND THEN outcome:='forbidden';RETURN NEXT;RETURN;END IF;
 IF target.state NOT IN ('active','submitted','disputed') THEN outcome:='forbidden';RETURN NEXT;RETURN;END IF;
 SELECT f.* INTO previous FROM community.help_files f JOIN community.help_file_content c ON c.help_file_id=f.id
 WHERE f.case_id=target_case AND f.uploader_id=actor AND f.filename=btrim(upload_name)
 AND f.media_type=upload_type AND c.payload=upload_bytes LIMIT 1;
 IF FOUND THEN id:=previous.id;scan_state:=previous.scan_state;outcome:='replayed';RETURN NEXT;RETURN;END IF;
 SELECT count(*) INTO amount FROM community.help_files f WHERE f.case_id=target_case;
 IF amount>=6 THEN outcome:='full';RETURN NEXT;RETURN;END IF;
 SELECT coalesce(sum(greatest(a.bytes,minimum_charge)),0) INTO used FROM community.attachments a
  JOIN community.posts p ON p.id=a.post_id WHERE p.author_id=actor;
 used:=used+coalesce((SELECT sum(greatest(f.bytes,minimum_charge)) FROM community.help_files f
  WHERE f.uploader_id=actor),0);
 IF used+greatest(octet_length(upload_bytes),minimum_charge)>member_limit THEN outcome:='quota';RETURN NEXT;RETURN;END IF;
 SELECT coalesce(sum(greatest(a.bytes,minimum_charge)),0) INTO used FROM community.attachments a;
 used:=used+coalesce((SELECT sum(greatest(f.bytes,minimum_charge)) FROM community.help_files f),0);
 IF used+greatest(octet_length(upload_bytes),minimum_charge)>total_limit THEN outcome:='quota';RETURN NEXT;RETURN;END IF;
 -- structural 口径下没有扫描器可指望，直接标 unscanned 并在界面标注；clean 口径仍进待扫队列。
 initial_state:=CASE WHEN release_mode='structural' THEN 'unscanned' ELSE 'pending' END;
 new_id:=gen_random_uuid();
 INSERT INTO community.help_files(id,case_id,uploader_id,filename,media_type,bytes,scan_state)
 VALUES(new_id,target_case,actor,btrim(upload_name),upload_type,octet_length(upload_bytes),initial_state);
 INSERT INTO community.help_file_content(help_file_id,payload) VALUES(new_id,upload_bytes);
 id:=new_id;scan_state:=initial_state;outcome:='created';RETURN NEXT;
END $$;

-- 删除：仅上传者本人，且尚未被某次交付引用。case 必须与文件一致，避免跨协作越权。
CREATE OR REPLACE FUNCTION community.remove_help_file_once(session_hash bytea,target_case uuid,target_file uuid)
RETURNS TABLE(outcome text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid; target community.help_files%ROWTYPE;
BEGIN
 SELECT s.member_id INTO actor FROM community.sessions s
 WHERE s.token_digest=session_hash AND s.expires_at>clock_timestamp();
 IF actor IS NULL THEN outcome:='unauthenticated';RETURN NEXT;RETURN;END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('community.attachment-storage',0));
 SELECT f.* INTO target FROM community.help_files f
 WHERE f.id=target_file AND f.case_id=target_case AND f.uploader_id=actor FOR UPDATE;
 IF NOT FOUND THEN outcome:='missing';RETURN NEXT;RETURN;END IF;
 IF target.delivery_id IS NOT NULL THEN outcome:='locked';RETURN NEXT;RETURN;END IF;
 DELETE FROM community.help_files f WHERE f.id=target_file;
 outcome:='removed';RETURN NEXT;
END $$;

-- 列表：参与方与持有 can_read 授权的审核者可看元数据，永不返回内容。
CREATE OR REPLACE FUNCTION community.help_files_page(session_hash bytea,target_case uuid)
RETURNS TABLE(id uuid,filename text,media_type text,bytes integer,scan_state text,delivery_id uuid,
 uploader_id uuid,created_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM community.help_case_read_actor(session_hash,target_case);
 RETURN QUERY SELECT f.id,f.filename,f.media_type,f.bytes,f.scan_state,f.delivery_id,f.uploader_id,f.created_at
  FROM community.help_files f WHERE f.case_id=target_case ORDER BY f.created_at,f.id;
END $$;

-- 下载：只有该 case 的参与方（或 can_read 审核者）且扫描口径允许时返回内容；否则 outcome=quarantined。
CREATE OR REPLACE FUNCTION community.help_file_for_download(session_hash bytea,target_case uuid,target_file uuid)
RETURNS TABLE(id uuid,filename text,media_type text,payload bytea,scan_state text,outcome text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE target community.help_files%ROWTYPE; blob bytea; release_mode text;
BEGIN
 SELECT f.* INTO target FROM community.help_files f WHERE f.id=target_file AND f.case_id=target_case;
 IF NOT FOUND THEN outcome:='missing';RETURN NEXT;RETURN;END IF;
 PERFORM community.help_case_read_actor(session_hash,target.case_id);
 release_mode:=coalesce(nullif(current_setting('shilie.attachment_release',true),''),'clean');
 SELECT c.payload INTO blob FROM community.help_file_content c WHERE c.help_file_id=target_file;
 IF blob IS NULL THEN outcome:='missing';RETURN NEXT;RETURN;END IF;
 id:=target.id;filename:=target.filename;media_type:=target.media_type;scan_state:=target.scan_state;
 IF target.scan_state='clean' OR (target.scan_state='unscanned' AND release_mode='structural') THEN
  payload:=blob;outcome:='ok';
 ELSE
  payload:=NULL;outcome:='quarantined';
 END IF;
 RETURN NEXT;
END $$;

REVOKE ALL ON community.help_files,community.help_file_content FROM PUBLIC;
REVOKE ALL ON FUNCTION community.add_help_file_once(bytea,uuid,text,text,bytea,bigint,bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.remove_help_file_once(bytea,uuid,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_files_page(bytea,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION community.help_file_for_download(bytea,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.add_help_file_once(bytea,uuid,text,text,bytea,bigint,bigint) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.remove_help_file_once(bytea,uuid,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.help_files_page(bytea,uuid) TO shilie_pvapp;
GRANT EXECUTE ON FUNCTION community.help_file_for_download(bytea,uuid,uuid) TO shilie_pvapp;
DO $$ BEGIN
 IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='shilie_pv_attachment_scanner') THEN
  CREATE ROLE shilie_pv_attachment_scanner NOLOGIN;
 END IF;
END $$;
GRANT USAGE ON SCHEMA community TO shilie_pv_attachment_scanner;
GRANT SELECT(id,case_id,scan_state,bytes) ON community.help_files TO shilie_pv_attachment_scanner;
GRANT SELECT ON community.help_file_content TO shilie_pv_attachment_scanner;
GRANT UPDATE(scan_state) ON community.help_files TO shilie_pv_attachment_scanner;

-- 交付放行：把原来的 fail-closed 闸门替换为"逐文件校验 + 绑定交付"。
-- 用定点字符串替换，并在替换前后做结构断言，避免半途替换出坏函数。
DO $helpdelivery$
DECLARE original text; candidate text; bound text;
 old_guard text:='jsonb_array_length(payload->''file_ids'')<>0';
 new_guard text:='jsonb_array_length(payload->''file_ids'')>3';
 old_raise text:='RAISE EXCEPTION ''file delivery not enabled'' USING ERRCODE=''40001'';';
 new_raise text:='RAISE EXCEPTION ''invalid file list'' USING ERRCODE=''22023'';';
 anchor text:='INSERT INTO community.help_deliveries(case_id,agreement_id,author_id,ordinal,body) VALUES(c.id,c.agreement_id,actor,ordinal,payload->>''body'') RETURNING id INTO new_delivery;';
 declare_anchor text:='count_revisions integer;max_revisions integer;';
BEGIN
 SELECT pg_get_functiondef('community.help_case_command(bytea,text,uuid,integer,uuid,jsonb,integer)'::regprocedure) INTO original;
 IF strpos(original,'help_files f')>0 AND strpos(original,'file not ready for delivery')>0 THEN
  RETURN; -- 已应用
 END IF;
 IF array_length(string_to_array(original,old_guard),1)<>2
 OR array_length(string_to_array(original,old_raise),1)<>2
 OR array_length(string_to_array(original,anchor),1)<>2
 OR array_length(string_to_array(original,declare_anchor),1)<>2 THEN
  RAISE EXCEPTION 'Unexpected help_case_command definition;refuse partial replacement';
 END IF;
 candidate:=replace(original,old_guard,new_guard);
 candidate:=replace(candidate,old_raise,new_raise);
 candidate:=replace(candidate,declare_anchor,declare_anchor||'count_files integer;');
 bound:=anchor||E'\n  IF jsonb_array_length(payload->''file_ids'')>0 THEN\n'
  ||E'   IF EXISTS(SELECT 1 FROM jsonb_array_elements_text(payload->''file_ids'') e\n'
  ||E'    WHERE e.value !~ ''^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'') THEN\n'
  ||E'    RAISE EXCEPTION ''invalid file id'' USING ERRCODE=''22023'';\n'
  ||E'   END IF;\n'
  ||E'   SELECT count(DISTINCT f.id) INTO count_files FROM community.help_files f\n'
  ||E'    WHERE f.id IN(SELECT(e.value)::uuid FROM jsonb_array_elements_text(payload->''file_ids'') e)\n'
  ||E'    AND f.case_id=c.id AND f.uploader_id=actor AND f.delivery_id IS NULL\n'
  ||E'    AND(f.scan_state=''clean'' OR(f.scan_state=''unscanned'' AND coalesce(current_setting(''shilie.attachment_release'',true),''clean'')=''structural''));\n'
  ||E'   IF count_files<>jsonb_array_length(payload->''file_ids'') THEN\n'
  ||E'    RAISE EXCEPTION ''file not ready for delivery'' USING ERRCODE=''40001'';\n'
  ||E'   END IF;\n'
  ||E'   UPDATE community.help_files f SET delivery_id=new_delivery\n'
  ||E'    WHERE f.id IN(SELECT(e.value)::uuid FROM jsonb_array_elements_text(payload->''file_ids'') e);\n'
  ||E'  END IF;';
 candidate:=replace(candidate,anchor,bound);
 IF strpos(candidate,'count_files integer;')=0 OR strpos(candidate,'file not ready for delivery')=0
 OR strpos(candidate,'file delivery not enabled')>0 THEN
  RAISE EXCEPTION 'Replacement incomplete;refuse to install';
 END IF;
 EXECUTE candidate;
END $helpdelivery$;
COMMIT;
