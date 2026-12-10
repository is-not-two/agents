BEGIN;
CREATE TABLE IF NOT EXISTS community.invite_requests (
 issuer_id uuid NOT NULL REFERENCES community.members(id) ON DELETE CASCADE,
 request_id uuid NOT NULL,
 display_name text NOT NULL CHECK(length(display_name) BETWEEN 1 AND 80),
 token_digest bytea NOT NULL CHECK(octet_length(token_digest)=32),
 member_id uuid UNIQUE REFERENCES community.members(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(issuer_id,request_id)
);
REVOKE ALL ON community.invite_requests FROM PUBLIC;
REVOKE ALL ON community.invite_requests FROM shilie_pvapp;

CREATE OR REPLACE FUNCTION community.issue_member_invite_once(
 owner_session bytea, requested uuid, desired_label text, credential_hash bytea
) RETURNS TABLE(member_id uuid,outcome text,expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE issuer uuid; previous community.invite_requests%ROWTYPE; expiry timestamptz; created uuid;
BEGIN
 IF requested IS NULL OR desired_label IS NULL OR length(btrim(desired_label)) NOT BETWEEN 1 AND 80
 OR credential_hash IS NULL OR octet_length(credential_hash)<>32 THEN
  RAISE EXCEPTION 'invalid invitation request' USING ERRCODE='22023';
 END IF;
 SELECT s.member_id INTO issuer FROM community.sessions s JOIN community.members m ON m.id=s.member_id
 WHERE s.token_digest=owner_session AND s.expires_at>clock_timestamp()
 AND m.subject='system:workspace-owner';
 IF issuer IS NULL THEN RETURN; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(issuer::text||'/'||requested::text,0));
 SELECT r.* INTO previous FROM community.invite_requests r
 WHERE r.issuer_id=issuer AND r.request_id=requested;
 IF FOUND THEN
  IF previous.display_name<>btrim(desired_label) THEN
   member_id:=NULL;outcome:='conflict';expires_at:=NULL;RETURN NEXT;RETURN;
  END IF;
  member_id:=previous.member_id;
  IF member_id IS NULL THEN outcome:='deleted';expires_at:=NULL;RETURN NEXT;RETURN;END IF;
  SELECT i.expires_at INTO expiry FROM community.invitations i
  WHERE i.member_id=previous.member_id AND i.digest=previous.token_digest AND i.expires_at>clock_timestamp();
  outcome:=CASE WHEN previous.token_digest=credential_hash AND expiry IS NOT NULL THEN 'replayed' ELSE 'recover' END;
  expires_at:=expiry;RETURN NEXT;RETURN;
 END IF;
 created:=community.issue_member_invite(btrim(desired_label),credential_hash);
 INSERT INTO community.invite_requests(issuer_id,request_id,display_name,token_digest,member_id)
 VALUES(issuer,requested,btrim(desired_label),credential_hash,created);
 SELECT i.expires_at INTO expiry FROM community.invitations i WHERE i.member_id=created AND i.digest=credential_hash;
 member_id:=created;outcome:='created';expires_at:=expiry;RETURN NEXT;
END $$;
REVOKE ALL ON FUNCTION community.issue_member_invite_once(bytea,uuid,text,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION community.issue_member_invite_once(bytea,uuid,text,bytea) TO shilie_pvapp;
COMMIT;
