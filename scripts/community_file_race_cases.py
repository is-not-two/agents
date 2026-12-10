"""Controlled PostgreSQL lock interleavings against real community HTTP commands."""
import base64
import time
from concurrent.futures import ThreadPoolExecutor


def run_file_races(seed,client,tokens,admin,connect):
    """Only in the disposable native probe DB; test-only triggers never deploy."""
    from uuid import uuid4
    prefix="/api/community/"
    def key(**data):return {"request_id":str(uuid4()),**data}
    def command(token,path,payload):
        with client(token) as caller:
            response=caller.post(prefix+path,json=payload)
            return response.status_code,response.json()
    def blocked(needle):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            count=admin("SELECT count(*) FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND wait_event_type='Lock' AND strpos(query,%s)>0",(needle,))[0][0]
            if count:return
            time.sleep(.03)
        raise AssertionError("expected a real database lock wait: "+needle)
    def fixture(submitted):
        c,path,_=seed()
        code,f=command(tokens[1],path+"/files",key(filename="race.txt",content=base64.b64encode(b"controlled file race").decode()))
        assert code==201,(code,f)
        admin("UPDATE community.help_files SET scan_state='clean' WHERE id=%s",(f["id"],))
        delivery=key(expected_version=2,agreement_id=c["agreement_id"],body="race delivery",file_ids=[f["id"]])
        if submitted:
            code,d=command(tokens[1],path+"/deliveries",delivery);assert code==201,(code,d)
            acceptance=key(expected_version=3,agreement_id=c["agreement_id"],delivery_id=d["delivery_id"],verified=True)
        else:acceptance=None
        return c,path,f,delivery,acceptance
    def scanner(file_id):
        conn=connect(application_name="file-race-scanner")
        try:
            with conn,conn.cursor() as cur:
                cur.execute("SET LOCAL ROLE shilie_pv_attachment_scanner")
                cur.execute("UPDATE community.help_files SET scan_state='rejected' WHERE id=%s",(file_id,))
        finally:conn.close()
    def read(path):
        with client(tokens[0]) as caller:return caller.get(prefix+path).json()["item"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        # Scanner commits first: acceptance must wait, then reject the new verdict.
        c,path,f,_,acceptance=fixture(True)
        lock=connect()
        try:
            with lock.cursor() as cur:
                cur.execute("SET LOCAL ROLE shilie_pv_attachment_scanner")
                cur.execute("UPDATE community.help_files SET scan_state='rejected' WHERE id=%s",(f["id"],))
            future=pool.submit(command,tokens[0],path+"/acceptance",acceptance)
            blocked("community.help_case_command(");lock.commit()
            code,_=future.result(timeout=8);assert code==409,code
            assert read(path)["state"]=="submitted"
        finally:lock.close()

        # Acceptance owns its share lock first; the scanner cannot change the
        # verdict until acceptance commits. A later revocation still blocks download.
        c,path,f,_,acceptance=fixture(True)
        gate=connect()
        admin("""CREATE FUNCTION community.probe_file_accept_pause() RETURNS trigger LANGUAGE plpgsql AS $$
         BEGIN PERFORM pg_advisory_xact_lock(7361206); RETURN NEW; END $$;
         CREATE TRIGGER probe_file_accept_pause BEFORE UPDATE OF state ON community.help_deliveries
         FOR EACH ROW WHEN(NEW.state='accepted' AND NEW.case_id='{}'::uuid) EXECUTE FUNCTION community.probe_file_accept_pause();""".format(c["id"]))
        try:
            with gate.cursor() as cur:cur.execute("SELECT pg_advisory_xact_lock(7361206)")
            accepted=pool.submit(command,tokens[0],path+"/acceptance",acceptance)
            blocked("community.help_case_command(")
            scanning=pool.submit(scanner,f["id"]);blocked("UPDATE community.help_files SET scan_state='rejected'")
            gate.commit()
            code,_=accepted.result(timeout=8);assert code==200,code
            scanning.result(timeout=8)
            assert read(path)["state"]=="accepted"
            with client(tokens[0]) as caller:assert caller.get(prefix+path+"/files/"+f["id"]).status_code==423
        finally:
            gate.close();admin("DROP TRIGGER probe_file_accept_pause ON community.help_deliveries; DROP FUNCTION community.probe_file_accept_pause();")

        # An uncommitted deletion owns the file first: binding cannot count a row
        # that disappears after its wait; the delivery insert must roll back too.
        c,path,f,delivery,_=fixture(False)
        lock=connect()
        try:
            with lock.cursor() as cur:cur.execute("DELETE FROM community.help_files WHERE id=%s",(f["id"],))
            sending=pool.submit(command,tokens[1],path+"/deliveries",delivery)
            blocked("community.help_case_command(");lock.commit()
            code,_=sending.result(timeout=8);assert code==409,code
            state=read(path);assert state["state"]=="active" and state["current_delivery"] is None
        finally:lock.close()

        # Binding owns the file first: a real HTTP remove must wait, then report
        # locked, rather than delete a file referenced by an immutable delivery.
        c,path,f,delivery,_=fixture(False)
        admin("""CREATE FUNCTION community.probe_file_bind_pause() RETURNS trigger LANGUAGE plpgsql AS $$
         BEGIN PERFORM pg_advisory_xact_lock(7361207); RETURN NEW; END $$;
         CREATE TRIGGER probe_file_bind_pause BEFORE UPDATE OF delivery_id ON community.help_files
         FOR EACH ROW WHEN(NEW.id='{}'::uuid AND NEW.delivery_id IS NOT NULL) EXECUTE FUNCTION community.probe_file_bind_pause();""".format(f["id"]))
        gate=connect()
        try:
            with gate.cursor() as cur:cur.execute("SELECT pg_advisory_xact_lock(7361207)")
            sending=pool.submit(command,tokens[1],path+"/deliveries",delivery);blocked("community.help_case_command(")
            removing=pool.submit(command,tokens[1],path+"/files/"+f["id"]+"/remove",{})
            blocked("community.remove_help_file_once(");gate.commit()
            code,_=sending.result(timeout=8);assert code==201,code
            code,_=removing.result(timeout=8);assert code==409,code
            assert read(path)["state"]=="submitted"
        finally:
            gate.close();admin("DROP TRIGGER probe_file_bind_pause ON community.help_files; DROP FUNCTION community.probe_file_bind_pause();")
    return {"file_lock_interleavings":"passed","scanner_first_acceptance_409":True,
            "acceptance_first_scanner_waits_then_download_423":True,"delete_first_delivery_rolls_back_409":True,
            "binding_first_remove_waits_then_409":True,"observed_database_lock_waits":True}
