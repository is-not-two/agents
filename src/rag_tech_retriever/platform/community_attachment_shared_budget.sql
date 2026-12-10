BEGIN;
-- Both upload routes take community.attachment-storage. The public-post route
-- must charge private case files too, or alternating routes bypasses the budget.
DO $budget$
DECLARE original text;candidate text;function_owner text;
 member_anchor text:=E' WHERE p.author_id=actor;';
 total_anchor text:='SELECT coalesce(sum(greatest(a.bytes,minimum_charge)),0) INTO used FROM community.attachments a;';
BEGIN
 SELECT r.rolname INTO function_owner FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner
 WHERE p.oid='community.add_attachment_once(bytea,uuid,text,text,bytea,integer,bigint,bigint)'::regprocedure;
 IF function_owner IN ('shilie_app','shilie_pvapp') THEN RAISE EXCEPTION 'Admission owner must not be the application role'; END IF;
 -- Production has a restricted shilie_owner, unlike a superuser-owned test DB.
 -- Only aggregate metadata is needed; never grant payload access to the app.
 EXECUTE format('GRANT SELECT(bytes,uploader_id) ON community.help_files TO %I',function_owner);
 SELECT pg_get_functiondef('community.add_attachment_once(bytea,uuid,text,text,bytea,integer,bigint,bigint)'::regprocedure) INTO original;
 IF strpos(original,'community.help_files')>0 THEN RETURN; END IF;
 IF array_length(string_to_array(original,member_anchor),1)<>2 OR array_length(string_to_array(original,total_anchor),1)<>2
 OR strpos(original,'community.attachment-storage')=0 OR strpos(original,'minimum_charge integer')=0 THEN
  RAISE EXCEPTION 'Unexpected post admission; refuse partial shared budget';
 END IF;
 candidate:=replace(original,member_anchor,member_anchor||E'\n used:=used+coalesce((SELECT sum(greatest(f.bytes,minimum_charge)) FROM community.help_files f WHERE f.uploader_id=actor),0);');
 candidate:=replace(candidate,total_anchor,total_anchor||E'\n used:=used+coalesce((SELECT sum(greatest(f.bytes,minimum_charge)) FROM community.help_files f),0);');
 EXECUTE candidate;
END $budget$;
COMMIT;
