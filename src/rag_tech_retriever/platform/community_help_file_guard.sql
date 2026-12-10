BEGIN;
-- Check again at acceptance; a later scan may revoke the original verdict.
DO $guard$
DECLARE original text; candidate text;
 acceptance text:='UPDATE community.help_deliveries SET state=''accepted'' WHERE id=d.id;';
 binding text:='SELECT count(DISTINCT f.id) INTO count_files FROM community.help_files f';
 marker text:='delivery attachments no longer releasable';
BEGIN
 SELECT pg_get_functiondef('community.help_case_command(bytea,text,uuid,integer,uuid,jsonb,integer)'::regprocedure) INTO original;
 IF strpos(original,marker)>0 THEN RETURN; END IF;
 IF array_length(string_to_array(original,acceptance),1)<>2 OR array_length(string_to_array(original,binding),1)<>2 THEN
  RAISE EXCEPTION 'Unexpected file command definition; refuse partial guard';
 END IF;
 candidate:=replace(original,binding,
  'PERFORM f.id FROM community.help_files f WHERE f.case_id=c.id AND f.id IN(SELECT e.value::uuid FROM jsonb_array_elements_text(payload->''file_ids'') e) ORDER BY f.id FOR UPDATE;'||E'\n   '||binding);
 candidate:=replace(candidate,acceptance,
  'PERFORM f.id FROM community.help_files f WHERE f.case_id=c.id AND f.delivery_id=d.id ORDER BY f.id FOR SHARE;'||E'\n   '||
  'IF EXISTS(SELECT FROM community.help_files f LEFT JOIN community.help_file_content b ON b.help_file_id=f.id WHERE f.case_id=c.id AND f.delivery_id=d.id AND ('||
  'NOT(f.scan_state=''clean'' OR(f.scan_state=''unscanned'' AND coalesce(nullif(current_setting(''shilie.attachment_release'',true),''''),''clean'')=''structural'')) OR b.payload IS NULL OR octet_length(b.payload)<>f.bytes)) THEN '||
  'RAISE EXCEPTION ''delivery attachments no longer releasable'' USING ERRCODE=''40001''; END IF;'||E'\n   '||acceptance);
 IF strpos(candidate,marker)=0 OR strpos(candidate,'ORDER BY f.id FOR UPDATE')=0 THEN RAISE EXCEPTION 'Incomplete file transition guard'; END IF;
 EXECUTE candidate;
END $guard$;
COMMIT;
