-- Run as PostgreSQL administrator on the 8771 preview database only.
BEGIN;
DO $$ BEGIN
 IF current_database() <> 'shilie_full_20261125' OR current_setting('port') <> '5433'
 THEN RAISE EXCEPTION 'Wrong preview target'; END IF;
 IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='shilie_scan8771') THEN
  CREATE ROLE shilie_scan8771 LOGIN NOINHERIT;
 END IF;
END $$;
GRANT CONNECT ON DATABASE shilie_full_20261125 TO shilie_scan8771;
GRANT shilie_attachment_scanner TO shilie_scan8771;
GRANT USAGE ON SCHEMA community TO shilie_attachment_scanner;
GRANT SELECT(id,scan_state),UPDATE(scan_state) ON community.attachments TO shilie_attachment_scanner;
GRANT SELECT(attachment_id,payload) ON community.attachment_content TO shilie_attachment_scanner;
GRANT SELECT(id,scan_state),UPDATE(scan_state) ON community.help_files TO shilie_attachment_scanner;
GRANT SELECT(help_file_id,payload) ON community.help_file_content TO shilie_attachment_scanner;
COMMIT;
