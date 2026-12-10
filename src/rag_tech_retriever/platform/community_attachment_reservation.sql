BEGIN;
-- Logical reservation includes a minimum per record; it is not a physical disk measurement.
DO $reservation$
DECLARE original text; candidate text;
 old_sum text:='sum(a.bytes)'; old_new text:='used+octet_length(upload_bytes)';
 new_sum text:='sum(greatest(a.bytes,minimum_charge))';
 new_new text:='used+greatest(octet_length(upload_bytes),minimum_charge)';
 declaration text:=' amount bigint; used bigint; new_id uuid;';
 validation text:=' OR member_limit IS NULL OR total_limit IS NULL OR member_limit<1048576 OR total_limit<member_limit THEN';
BEGIN
 SELECT pg_get_functiondef('community.add_attachment_once(bytea,uuid,text,text,bytea,integer,bigint,bigint)'::regprocedure) INTO original;
 IF strpos(original,'minimum_charge integer :=')>0
 AND array_length(string_to_array(original,new_sum),1)=3
 AND array_length(string_to_array(original,new_new),1)=3
 AND strpos(original,old_sum)=0 AND strpos(original,old_new)=0 THEN
  RETURN;
 END IF;
 IF array_length(string_to_array(original,old_sum),1)<>3
 OR array_length(string_to_array(original,old_new),1)<>3
 OR array_length(string_to_array(original,declaration),1)<>2
 OR array_length(string_to_array(original,validation),1)<>2
 OR strpos(original,'minimum_charge integer :=')>0 THEN
  RAISE EXCEPTION 'Unexpected attachment admission definition;refuse partial replacement';
 END IF;
 candidate:=replace(original,declaration,declaration||E'\n minimum_charge integer := coalesce(nullif(current_setting(''shilie.attachment_minimum_bytes'',true),''''),''4096'')::integer;');
 candidate:=replace(candidate,validation,' OR minimum_charge<1024 OR minimum_charge>1048576'||validation);
 candidate:=replace(candidate,old_sum,new_sum);
 candidate:=replace(candidate,old_new,new_new);
 EXECUTE candidate;
END $reservation$;
COMMIT;
