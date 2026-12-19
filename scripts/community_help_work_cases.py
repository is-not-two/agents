"""Real HTTP/PG cases for immutable delivery, bilateral termination and support."""
import base64
import hashlib
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from psycopg2 import Error as DatabaseError


def run_work_cases(client,tokens,moderator_token,admin,transaction,guard_sql=None,quota_sql=None,race_connect=None,ui_fixture=False):
    """All actors and content belong to the caller's disposable database."""
    approver_id=str(uuid4());approver_token=secrets.token_urlsafe(32)
    admin("INSERT INTO community.members(id,subject,display_name,role) VALUES(%s,%s,%s,'moderator')",(approver_id,"support-probe:"+approver_id,"Independent support approver"))
    admin("INSERT INTO community.sessions(token_digest,member_id,expires_at) VALUES(%s,%s,now()+interval '5 minutes')",(hashlib.sha256(approver_token.encode()).digest(),approver_id))
    prefix="/api/community/"
    support_ui=None

    def key(**fields):return {"request_id":str(uuid4()),**fields}

    def post(c,path,data,status=200):
        response=c.post(prefix+path,json=data)
        assert response.status_code==status,(path,response.status_code,response.text)
        return response.json()

    def get(c,path,status=200):
        response=c.get(prefix+path)
        assert response.status_code==status,(path,response.status_code,response.text)
        return response.json()

    with client(tokens[0]) as author,client(tokens[1]) as helper,client(moderator_token) as support,client(approver_token) as approver,client() as guest:
        def seed(*,confirm=True,revisions=2,author=author):
            draft=post(author,"help-requests",key(mode="free",title="临时协作验收夹具",summary="排查脱敏通知分页，仅本次测试。",private_context="PRIVATE_WORK_CONTEXT",category="文档处理",service_kind="guidance"),201)
            h="help-requests/"+draft["id"]
            post(author,h+"/publish",key(expected_version=1,public_confirmed=True))
            post(support,h+"/review",key(expected_version=2,publish=True,reason="脱敏测试内容"))
            a=post(helper,h+"/applications",key(approach="检查分页与字段",estimate="两条样例"),201)
            c=post(author,h+"/selection",key(expected_version=3,application_id=a["id"],requester_confirmed=True,agreement={
                "deliverables":"提供可操作的排查与修订步骤","acceptance_criteria":"两条记录各一页，无截断","excluded_scope":"不含发送或真实名单处理","max_revisions":revisions}),201)
            path="cases/"+c["id"]
            if confirm:post(helper,path+"/agreement-acceptances",key(expected_version=1,agreement_id=c["agreement_id"]))
            return c,path,h

        def current(c,path):return get(c,path)["item"]

        _waiting,waiting_path,history_request=seed(confirm=False)
        post(helper,waiting_path+"/messages",key(expected_version=1,body="未确认不能交接私有内容"),409)
        case,path,h=seed()
        author_id=get(author,"session")["member"]["member_id"]
        helper_id=get(helper,"session")["member"]["member_id"]
        before=admin("SELECT count(*) FROM community.help_messages")[0][0]
        mismatch=author.post(prefix+path+"/messages",json=key(expected_version=2,body="must not cross identities"),headers={"X-Community-Member":helper_id})
        assert mismatch.status_code==409 and mismatch.json()["detail"]["code"]=="identity_changed"
        assert admin("SELECT count(*) FROM community.help_messages")[0][0]==before
        assert author.get(prefix+path,headers={"X-Community-Member":author_id}).status_code==200
        message=key(expected_version=2,body="请先使用两条脱敏记录，核对长地址。")
        sent=post(helper,path+"/messages",message,201)
        assert sent["version"]==3
        assert post(helper,path+"/messages",message)["replayed"]
        post(helper,path+"/messages",{**message,"body":"changed"},409)
        assert get(author,path+"/messages")["items"][0]["body"]==message["body"]
        get(guest,path+"/messages",401);get(support,path+"/messages",404)
        delivery=lambda version,body:key(expected_version=version,agreement_id=case["agreement_id"],body=body,file_ids=[])
        post(author,path+"/deliveries",delivery(3,"not helper"),403)
        post(helper,path+"/deliveries",{**delivery(3,"unsafe file"),"file_ids":[str(uuid4())]},409)
        first_payload=delivery(3,"第1版：修订分页选项，并检查长地址。")
        first=post(helper,path+"/deliveries",first_payload,201)
        assert first["version"]==4 and first["state"]=="submitted"
        assert post(helper,path+"/deliveries",first_payload)["delivery_id"]==first["delivery_id"]
        post(helper,path+"/revision-requests",key(expected_version=4,delivery_id=first["delivery_id"],reason="not requester",within_scope_confirmed=True),403)
        post(author,path+"/revision-requests",key(expected_version=4,delivery_id=first["delivery_id"],reason="超出范围",within_scope_confirmed=False),422)
        revised=post(author,path+"/revision-requests",key(expected_version=4,delivery_id=first["delivery_id"],reason="长地址仍有截断，请按约定核对。",within_scope_confirmed=True))
        assert revised["version"]==5 and revised["state"]=="active"
        second=post(helper,path+"/deliveries",delivery(5,"第2版：补充换行设置。"),201)
        post(author,path+"/acceptance",key(expected_version=6,delivery_id=first["delivery_id"],agreement_id=case["agreement_id"],verified=True),409)
        post(author,path+"/revision-requests",key(expected_version=6,delivery_id=second["delivery_id"],reason="另一条样例分页未核对。",within_scope_confirmed=True))
        third=post(helper,path+"/deliveries",delivery(7,"第3版：两条样例各一页，长地址完整。"),201)
        post(author,path+"/revision-requests",key(expected_version=8,delivery_id=third["delivery_id"],reason="超过约定次数",within_scope_confirmed=True),409)
        accepted_payload=key(expected_version=8,delivery_id=third["delivery_id"],agreement_id=case["agreement_id"],verified=True)
        accepted=post(author,path+"/acceptance",accepted_payload)
        assert accepted["version"]==9 and accepted["state"]=="accepted"
        history_path=history_request+"/applications"
        proof=get(author,history_path)["items"][0]
        assert proof["distinct_requests"]>=proof["accepted_cases"]>=1
        assert get(helper,history_path)["items"][0]["accepted_cases"] is None
        assert proof["reputation"] is None
        for index in range(3):
            actor=str(uuid4())
            token=secrets.token_urlsafe(32)
            admin("INSERT INTO community.members(id,subject,display_name,role) VALUES(%s,%s,%s,'member')",
                  (actor,"rep-probe:"+actor,"Independent requester"))
            admin("INSERT INTO community.sessions(token_digest,member_id,expires_at) VALUES(%s,%s,now()+interval '5 minutes')",
                  (hashlib.sha256(token.encode()).digest(),actor))
            with client(token) as requester:
                for _ in range(2 if index==0 else 1):
                    rep_case,rep_path,_request=seed(author=requester)
                    terms=rep_case["agreement_id"]
                    delivered=post(helper,rep_path+"/deliveries",key(expected_version=2,agreement_id=terms,
                                   body="已逐页核对并整理清单",file_ids=[]),201)
                    post(requester,rep_path+"/acceptance",key(expected_version=3,
                         delivery_id=delivered["delivery_id"],agreement_id=terms,verified=True))
            assert get(author,history_path)["items"][0]["reputation"]==(60 if index==2 else None)
        assert get(helper,history_path)["items"][0]["reputation"] is None
        print("reputation distinct counterparties, privacy and threshold passed",flush=True)
        assert post(author,path+"/acceptance",accepted_payload)["replayed"]
        assert get(author,h)["item"]["state"]=="completed"
        history=get(helper,path+"/deliveries")["items"]
        assert len(history)==3 and [row["state"] for row in history]==["accepted","superseded","superseded"]
        assert next(row for row in history if row["id"]==first["delivery_id"])["body"]==first_payload["body"]
        post(helper,path+"/messages",key(expected_version=9,body="terminal write"),409)
        post(helper,path+"/deliveries",delivery(9,"terminal delivery"),409)
        post(author,path+"/disputes",key(expected_version=9,reason="terminal reopen"),409)
        assert admin("SELECT count(*) FROM community.help_case_events WHERE case_id=%s",(case["id"],))[0][0]==9

        # Message and event cursors are bounded and cannot be reused on a case.
        _paged,paged_path,_=seed()
        for index in range(25):post(helper,paged_path+"/messages",key(expected_version=index+2,body="分页消息 "+str(index)),201)
        first_page=get(author,paged_path+"/messages")
        second_page=get(author,paged_path+"/messages?before="+first_page["next"])
        assert len(first_page["items"])==20 and len(second_page["items"])==5 and not second_page["next"]
        assert not {r["id"] for r in first_page["items"]}&{r["id"] for r in second_page["items"]}
        get(author,path+"/messages?before="+first_page["next"],422)
        events=get(author,paged_path+"/events")
        assert len(events["items"])==20 and events["next"]
        tail=get(author,paged_path+"/events?before="+events["next"])
        assert len(tail["items"])==7 and not tail["next"]

        # Pending termination freezes delivery/revision/acceptance, never silently
        # cancels work. The author of the request cannot confirm it themselves.
        terminated,terminated_path,terminated_h=seed()
        post(author,terminated_path+"/termination-requests",key(expected_version=2,reason="先协商是否结束。"))
        t=current(author,terminated_path)["pending_termination"]["id"]
        post(helper,terminated_path+"/deliveries",key(expected_version=3,agreement_id=terminated["agreement_id"],body="cannot deliver during termination"),409)
        post(author,terminated_path+"/termination-confirmations",key(expected_version=3,termination_request_id=t,reason="self approval"),403)
        post(helper,terminated_path+"/termination-rejections",key(expected_version=3,termination_request_id=t,reason="希望继续完成约定。"))
        assert current(author,terminated_path)["pending_termination"] is None
        post(author,terminated_path+"/termination-requests",key(expected_version=4,reason="重新协商"))
        t=current(author,terminated_path)["pending_termination"]["id"]
        post(author,terminated_path+"/termination-withdrawals",key(expected_version=5,termination_request_id=t,reason="同意继续"))
        post(helper,terminated_path+"/termination-requests",key(expected_version=6,reason="双方同意结束"))
        t=current(author,terminated_path)["pending_termination"]["id"]
        ended=post(author,terminated_path+"/termination-confirmations",key(expected_version=7,termination_request_id=t,reason="已核对交接记录"))
        assert ended["state"]=="cancelled" and get(author,terminated_h)["item"]["state"]=="cancelled"
        assert current(helper,terminated_path)["private_context"]=="PRIVATE_WORK_CONTEXT"
        post(author,terminated_path+"/messages",key(expected_version=8,body="cannot resume terminal case"),409)

        # Support has no ambient private access. Read-only isn't resolve, grants
        # expire, self-approval is rejected, and resuming requires a new delivery.
        disputed,disputed_path,_disputed_h=seed()
        support_file=post(helper,disputed_path+"/files",key(filename="support.txt",content=base64.b64encode(b"file permission fixture").decode()),201)
        admin("UPDATE community.help_files SET scan_state='clean' WHERE id=%s",(support_file["id"],))
        old=post(helper,disputed_path+"/deliveries",key(expected_version=2,agreement_id=disputed["agreement_id"],body="争议前的交付",file_ids=[support_file["id"]]),201)
        post(author,disputed_path+"/termination-requests",key(expected_version=3,reason="先协商结束"))
        post(helper,disputed_path+"/disputes",key(expected_version=4,reason="PRIVATE_DISPUTE_REASON"))
        assert current(author,disputed_path)["pending_termination"] is None
        get(support,disputed_path,404);get(approver,disputed_path,404)
        public_queue=get(support,"support/disputes")
        assert disputed["id"] in {r["case_id"] for r in public_queue["items"]}
        projection=next(r for r in public_queue['items'] if r['case_id']==disputed['id'])
        assert projection['support_id'] is None and projection['case_state']=='disputed'
        assert "PRIVATE_DISPUTE_REASON" not in json.dumps(public_queue) and "PRIVATE_WORK_CONTEXT" not in json.dumps(public_queue)
        get(helper,"support/disputes",403)

        def grant(permission):
            access=post(support,"support/access-requests",key(expected_version=5,case_id=disputed["id"],reason="需要介入本次争议"))
            queue=get(approver,'support/access-requests')
            identity=next(row for row in queue['items'] if row['id']==access['id'])
            actor_id=admin('SELECT member_id FROM community.sessions WHERE token_digest=%s',(hashlib.sha256(moderator_token.encode()).digest(),))[0][0]
            assert identity['support_id']==str(actor_id) and identity['support_name']
            assert identity['support_role']=='moderator' and identity['support_status']=='active' and identity['case_state']=='disputed'
            decision=key(expected_version=5,approve=True,permission=permission,reason="限时处理这一个协作")
            post(support,"support/access-requests/"+access["id"]+"/decisions",decision,403)
            approved=post(approver,"support/access-requests/"+access["id"]+"/decisions",decision)
            assert post(approver,"support/access-requests/"+access["id"]+"/decisions",decision)["replayed"]
            return approved["grant_id"]
        read_grant=grant("read")
        assert current(support,disputed_path)["can_resolve"] is False
        assert get(support,disputed_path+"/files")["items"][0]["can_download"] is False
        file_path=disputed_path+"/files/"+support_file["id"]
        get(support,file_path,404)
        file_grant=grant("files")
        assert get(support,disputed_path+"/files")["items"][0]["can_download"] is True
        downloaded=support.get(prefix+file_path)
        assert downloaded.status_code==200 and downloaded.content==b"file permission fixture"
        admin("UPDATE community.help_support_grants SET created_at=now()-interval '2 hours',expires_at=now()-interval '1 second' WHERE id=%s",(file_grant,))
        get(support,file_path,404)
        resolve=key(expected_version=5,reason="双方核对后重新交付",outcome="resume")
        post(support,"support/"+disputed_path+"/resolutions",resolve,404)
        resolving_grant=grant("resolve")
        assert current(support,disputed_path)["can_resolve"] is True
        admin("UPDATE community.help_support_grants SET created_at=now()-interval '2 hours',expires_at=now()-interval '1 second' WHERE id=%s",(resolving_grant,))
        post(support,"support/"+disputed_path+"/resolutions",resolve,404)
        grant("resolve")
        resumed=post(support,"support/"+disputed_path+"/resolutions",resolve)
        assert resumed["state"]=="active" and resumed["version"]==6
        assert current(author,disputed_path)["current_delivery"] is None
        post(author,disputed_path+"/acceptance",key(expected_version=6,delivery_id=old["delivery_id"],agreement_id=disputed["agreement_id"],verified=True),409)
        admin("UPDATE community.help_support_grants SET created_at=now()-interval '2 hours',expires_at=now()-interval '1 second' WHERE case_id=%s",(disputed["id"],))
        get(support,disputed_path,404)
        post(support,"support/"+disputed_path+"/resolutions",resolve,404)

        # Two different state commands cannot both consume the same version.
        raced,race_path,race_h=seed()
        candidate=post(helper,race_path+"/deliveries",key(expected_version=2,agreement_id=raced["agreement_id"],body="竞态交付"),201)
        commands=[("acceptance",key(expected_version=3,delivery_id=candidate["delivery_id"],agreement_id=raced["agreement_id"],verified=True)),
                  ("revision-requests",key(expected_version=3,delivery_id=candidate["delivery_id"],reason="需要修改",within_scope_confirmed=True))]
        def consume(args):
            suffix,data=args
            with client(tokens[0]) as caller:
                response=caller.post(prefix+race_path+"/"+suffix,json=data)
                return response.status_code,response.json()
        with ThreadPoolExecutor(max_workers=2) as pool:outcomes=list(pool.map(consume,commands))
        assert sorted(row[0] for row in outcomes)==[200,409],outcomes
        final=current(author,race_path)
        assert (final["state"],get(author,race_h)["item"]["state"]) in {("accepted","completed"),("active","assigned")}
        def file_case():
            c,p,h=seed()
            uploaded=post(helper,p+"/files",key(filename="check.txt",content=base64.b64encode(b"plain acceptance fixture").decode()),201)
            f=uploaded["id"]
            admin("UPDATE community.help_files SET scan_state='clean' WHERE id=%s",(f,))
            d=post(helper,p+"/deliveries",key(expected_version=2,agreement_id=c["agreement_id"],body="文件交付",file_ids=[f]),201)
            admin("UPDATE community.help_files SET scan_state='rejected' WHERE id=%s",(f,))
            return c,p,h,f,key(expected_version=3,agreement_id=c["agreement_id"],delivery_id=d["delivery_id"],verified=True)
        baseline=None
        if guard_sql:
            _,p,_,_,payload=file_case()
            baseline=post(author,p+"/acceptance",payload)["state"]
            assert baseline=="accepted"
            admin(guard_sql)
            admin(guard_sql)  # Migration is safe to reapply, without duplicating guards.
        c,p,h,f,payload=file_case()
        post(author,p+"/acceptance",payload,409)
        assert current(author,p)["state"]=="submitted" and current(author,p)["version"]==3
        assert get(author,h)["item"]["state"]=="assigned"
        get(author,p+"/files/"+f,423)
        assert admin("SELECT count(*) FROM community.help_case_events WHERE case_id=%s AND kind='delivery_accepted'",(c["id"],))[0][0]==0
        admin("UPDATE community.help_files SET scan_state='clean' WHERE id=%s",(f,))
        assert post(author,p+"/acceptance",payload)["state"]=="accepted"
        assert post(author,p+"/acceptance",payload)["replayed"]
        print(json.dumps({"file_guard_baseline":baseline,"revoked_file_acceptance":409,"state_unchanged_on_rejection":True,"clean_retry_accepted_once":True}),flush=True)
        budget_case,_,_=seed()
        helper_key=hashlib.sha256(tokens[1].encode()).digest()
        author_key=hashlib.sha256(tokens[0].encode()).digest()
        with transaction() as cur:
            cur.execute("SELECT * FROM community.add_help_file_once(%s,%s,%s,%s,%s,%s,%s)",
                        (helper_key,budget_case["id"],"budget.txt","text/plain",b"x"*700000,1048576,2097152))
            assert cur.fetchone()["outcome"]=="created"
        helper_post=post(helper,"posts",key(title="budget helper",body="temporary budget fixture"),201)
        author_post=post(author,"posts",key(title="budget author",body="temporary budget fixture"),201)
        def post_admission(key_hash,target,total):
            with transaction() as cur:
                cur.execute("SAVEPOINT budget_probe")
                cur.execute("SELECT * FROM community.add_attachment_once(%s,%s,%s,%s,%s,%s,%s,%s)",
                            (key_hash,target,"post-budget.txt","text/plain",b"y"*700000,None,1048576,total))
                outcome=cur.fetchone()["outcome"]
                cur.execute("ROLLBACK TO SAVEPOINT budget_probe")
                return outcome
        old_budget=None
        if quota_sql:
            old_budget=[post_admission(helper_key,helper_post["id"],2097152),post_admission(author_key,author_post["id"],1048576)]
            assert old_budget==["created","created"],old_budget
            admin(quota_sql);admin(quota_sql)
        assert post_admission(helper_key,helper_post["id"],2097152)=="quota"
        assert post_admission(author_key,author_post["id"],1048576)=="quota"
        def concurrent_admission(args):
            key_hash,target=args
            with transaction() as cur:
                cur.execute("SELECT * FROM community.add_attachment_once(%s,%s,%s,%s,%s,%s,%s,%s)",
                            (key_hash,target,"race-budget.txt","text/plain",b"z"*300000,None,1048576,1048576))
                return cur.fetchone()["outcome"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            race=list(pool.map(concurrent_admission,[(helper_key,helper_post["id"]),(author_key,author_post["id"])]))
        assert sorted(race)==["created","quota"],race
        charged=admin("SELECT (SELECT coalesce(sum(greatest(bytes,4096)),0) FROM community.attachments)+(SELECT coalesce(sum(greatest(bytes,4096)),0) FROM community.help_files)")[0][0]
        assert charged<=1048576,charged
        print(json.dumps({"mixed_budget_baseline":old_budget,"member_combined":"quota","global_combined":"quota","baseline_writes_rolled_back":True}),flush=True)
        print(json.dumps({"mixed_budget_parallel":sorted(race),"total_charged":int(charged),"limit":1048576}),flush=True)
        if race_connect:
            from community_file_race_cases import run_file_races
            print(json.dumps(run_file_races(seed,client,tokens,admin,race_connect)),flush=True)
        for table in ("help_messages","help_deliveries","help_revision_requests","help_terminations","help_disputes","help_support_requests","help_support_grants"):
            try:
                with transaction() as cur:cur.execute("SELECT * FROM community."+table)
            except (DatabaseError,RuntimeError) as exc:assert getattr(exc,"pgcode",None)=="42501" or getattr(exc.__cause__,"pgcode",None)=="42501"
            else:raise AssertionError("raw work table exposed: "+table)
        if ui_fixture:
            # Renew only an already independently approved read-only test grant.
            # Browser then verifies disabled controls against real API/PG data.
            admin("UPDATE community.help_support_grants SET expires_at=now()+interval '15 minutes' WHERE id=%s",(read_grant,))
            support_ui={"approver_id":approver_id,"cases":{}}
            for label in ('read_files','reject_resolve','expired'):
                ui_case,ui_path,_=seed()
                if label!='expired':
                    ui_file=post(helper,ui_path+'/files',key(filename='scope.txt',content=base64.b64encode(b'UI support scope fixture').decode()),201)
                    admin("UPDATE community.help_files SET scan_state='clean' WHERE id=%s",(ui_file['id'],))
                post(author,ui_path+'/disputes',key(expected_version=2,reason='PRIVATE_UI_DISPUTE_CONTEXT'))
                support_ui['cases'][label]=ui_case['id']
                if label=='expired':
                    access=post(support,'support/access-requests',key(expected_version=3,case_id=ui_case['id'],reason='Temporary expiry fixture'))
                    result=post(approver,'support/access-requests/'+access['id']+'/decisions',key(expected_version=3,approve=True,permission='read',reason='Expiry boundary fixture'))
                    admin("UPDATE community.help_support_grants SET created_at=now()-interval '2 hours',expires_at=now()-interval '1 second' WHERE id=%s",(result['grant_id'],))
                    get(support,ui_path,404)
    return {"work_http_pg":"passed","support_ui_fixtures":support_ui,"support_readonly_ui_case":disputed["id"] if ui_fixture else None,"private_messages_cursor_and_replay":True,"immutable_deliveries_and_revision_limit":True,
            "accept_only_current_delivery":True,"terminal_cases_read_only":True,"termination_two_party_and_freeze":True,
            "support_independent_read_resolve_expiry":True,"support_file_grant_independent_and_expires":True,"resume_requires_new_delivery":True,"accept_revision_race_atomic":True,"member_binding_rejects_cookie_identity_race":True}
