BEGIN;
-- Read a conversation != download its documents. Legacy support grants gain
-- no new permission; both case participants retain their existing access.
ALTER TABLE community.help_support_grants ADD COLUMN IF NOT EXISTS can_files boolean NOT NULL DEFAULT false;
CREATE OR REPLACE FUNCTION community.help_file_download_allowed(session_hash bytea,target_case uuid) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor uuid;
BEGIN
 actor:=community.help_case_read_actor(session_hash,target_case);
 RETURN EXISTS(SELECT FROM community.help_cases c WHERE c.id=target_case AND actor IN(c.requester_id,c.helper_id))
 OR EXISTS(SELECT FROM community.help_support_grants g JOIN community.members m ON m.id=g.support_id
  WHERE g.case_id=target_case AND g.support_id=actor AND g.can_read AND g.can_files AND g.expires_at>statement_timestamp() AND m.role='moderator');
END $$;
DO $access$
DECLARE original text;candidate text;
 validation text:='payload->>''permission'' NOT IN (''read'',''resolve'')';
 columns_anchor text:='granted_by,can_read,can_resolve,reason,expires_at)';
 values_anchor text:='actor,true,payload->>''permission''=''resolve'',payload->>''reason''';
 download_anchor text:='PERFORM community.help_case_read_actor(session_hash,target.case_id);';
BEGIN
 SELECT pg_get_functiondef('community.help_support_command(bytea,text,uuid,integer,uuid,jsonb,integer)'::regprocedure) INTO original;
 IF strpos(original,'can_files')=0 THEN
  IF array_length(string_to_array(original,validation),1)<>2 OR array_length(string_to_array(original,columns_anchor),1)<>2 OR array_length(string_to_array(original,values_anchor),1)<>2 THEN
   RAISE EXCEPTION 'Unexpected support command; refuse partial file grant';
  END IF;
  candidate:=replace(original,validation,'payload->>''permission'' NOT IN (''read'',''resolve'',''files'',''resolve_files'')');
  candidate:=replace(candidate,columns_anchor,'granted_by,can_read,can_resolve,can_files,reason,expires_at)');
  candidate:=replace(candidate,values_anchor,'actor,true,payload->>''permission'' IN (''resolve'',''resolve_files''),payload->>''permission'' IN (''files'',''resolve_files''),payload->>''reason''');
  EXECUTE candidate;
 END IF;
 SELECT pg_get_functiondef('community.help_support_queue(bytea,text,timestamptz,uuid)'::regprocedure) INTO original;
 IF strpos(original,'can_files')=0 THEN
  IF array_length(string_to_array(original,'CASE WHEN g.can_resolve THEN ''resolve'' ELSE ''read'' END'),1)<>2 THEN RAISE EXCEPTION 'Unexpected grant projection'; END IF;
  EXECUTE replace(original,'CASE WHEN g.can_resolve THEN ''resolve'' ELSE ''read'' END','CASE WHEN g.can_resolve AND g.can_files THEN ''resolve_files'' WHEN g.can_files THEN ''files'' WHEN g.can_resolve THEN ''resolve'' ELSE ''read'' END');
 END IF;
 SELECT pg_get_functiondef('community.help_file_for_download(bytea,uuid,uuid)'::regprocedure) INTO original;
 IF strpos(original,'help_file_download_allowed')=0 THEN
  IF array_length(string_to_array(original,download_anchor),1)<>2 THEN RAISE EXCEPTION 'Unexpected file download'; END IF;
  EXECUTE replace(original,download_anchor,'IF NOT community.help_file_download_allowed(session_hash,target.case_id) THEN RAISE EXCEPTION ''file grant required'' USING ERRCODE=''P0002''; END IF;');
 END IF;
END $access$;
REVOKE ALL ON FUNCTION community.help_file_download_allowed(bytea,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.help_file_download_allowed(bytea,uuid) TO shilie_pvapp;
COMMIT;
