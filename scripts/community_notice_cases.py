"""Real HTTP/PG cases for per-recipient notifications and termination expiry."""
import hashlib
import secrets
from uuid import uuid4


def run_notice_cases(client,tokens,moderator_token,admin,transaction):
    """All members/content live in the caller's disposable database."""
    prefix="/api/community/"
    outsider_id=str(uuid4());outsider_token=secrets.token_urlsafe(32)
    admin("INSERT INTO community.members(id,subject,display_name) VALUES(%s,%s,%s)",(outsider_id,"notice-probe:"+outsider_id,"Outsider"))
    admin("INSERT INTO community.sessions(token_digest,member_id,expires_at) VALUES(%s,%s,now()+interval '5 minutes')",(hashlib.sha256(outsider_token.encode()).digest(),outsider_id))

    def key(**fields):return {"request_id":str(uuid4()),**fields}

    def post(c,path,data,status=200):
        response=c.post(prefix+path,json=data)
        assert response.status_code==status,(path,response.status_code,response.text)
        return response.json()

    def get(c,path,status=200):
        response=c.get(prefix+path)
        assert response.status_code==status,(path,response.status_code,response.text)
        return response.json()

    with client(tokens[0]) as author,client(tokens[1]) as helper,client(moderator_token) as moderator,client(outsider_token) as outsider,client() as guest:
        def seed():
            draft=post(author,"help-requests",key(mode="free",title="通知与到期验收夹具",summary="排查脱敏通知分页，仅本次测试。",private_context="PRIVATE_NOTICE_CONTEXT",category="文档处理",service_kind="guidance"),201)
            h="help-requests/"+draft["id"]
            post(author,h+"/publish",key(expected_version=1,public_confirmed=True))
            post(moderator,h+"/review",key(expected_version=2,publish=True,reason="脱敏测试内容"))
            application=post(helper,h+"/applications",key(approach="检查通知与到期",estimate="两条样例"),201)
            case=post(author,h+"/selection",key(expected_version=3,application_id=application["id"],requester_confirmed=True,agreement={
                "deliverables":"提供可操作的排查与修订步骤","acceptance_criteria":"通知与到期各一条可核对记录","excluded_scope":"不含发送或真实名单处理","max_revisions":1}),201)
            path="cases/"+case["id"]
            post(helper,path+"/agreement-acceptances",key(expected_version=1,agreement_id=case["agreement_id"]))
            return case,path

        case,path=seed()
        case_id=case["id"]
        baseline=get(author,"notifications")["unread"]
        # A message produces exactly one notification for the other party.
        sent=post(helper,path+"/messages",key(expected_version=2,body="请先看两条脱敏记录。"),201)
        assert sent["version"]==3
        page=get(author,"notifications")
        assert page["unread"]==baseline+1,(baseline,page["unread"])
        notice=page["items"][0]
        assert notice["kind"]=="message_sent" and notice["case_id"]==case_id
        assert notice["title"]=="通知与到期验收夹具" and notice["read_at"] is None
        assert isinstance(notice["id"],str) and notice["id"].isdigit()
        # Notifications are recipient-scoped: a member who never participated sees none.
        assert get(outsider,"notifications")["items"]==[]
        assert get(outsider,"notifications")["unread"]==0
        assert guest.get(prefix+"notifications").status_code==401
        # Mark read is idempotent per request key and refuses another recipient's row.
        read={"request_id":str(uuid4())}
        first=post(author,"notifications/"+notice["id"]+"/read",read)
        assert first["read_at"] and first["replayed"] is False
        again=post(author,"notifications/"+notice["id"]+"/read",read)
        assert again["replayed"] is True and again["read_at"]==first["read_at"]
        post(author,"notifications/"+notice["id"]+"/read",{"request_id":str(uuid4()),"extra":1},422)
        reread=author.post(prefix+"notifications/"+notice["id"]+"/read",json={"request_id":str(uuid4())})
        assert reread.status_code==200 and reread.json()["read_at"]==first["read_at"],reread.text
        assert get(author,"notifications")["unread"]==baseline
        assert outsider.post(prefix+"notifications/"+notice["id"]+"/read",json={"request_id":str(uuid4())}).status_code==404
        # A pending termination that reached its deadline stops blocking work.
        post(author,path+"/termination-requests",key(expected_version=3,reason="测试到期后是否仍阻塞交付"))
        admin("UPDATE community.help_terminations SET created_at=now()-interval '2 minutes',expires_at=now()-interval '1 minute' WHERE case_id=%s AND state='pending'",(case_id,))
        view=get(author,path)["item"]
        assert view["pending_termination"] is None,view["pending_termination"]
        assert admin("SELECT state FROM community.help_terminations WHERE case_id=%s",(case_id,))[0][0]=="expired"
        delivery=post(helper,path+"/deliveries",key(expected_version=4,agreement_id=case["agreement_id"],body="到期后仍可提交第1版交付。",file_ids=[]),201)
        assert delivery["state"]=="submitted"
        # One request key can never be reused for a different notification row.
        fresh=get(author,"notifications")
        assert fresh["unread"]==baseline+1 and fresh["items"][0]["kind"]=="delivery_submitted",fresh
        replay_target=author.post(prefix+"notifications/"+fresh["items"][0]["id"]+"/read",
                                  json={"request_id":read["request_id"]})
        assert replay_target.status_code==409,replay_target.text
        # A second termination is allowed after the first expired.
        post(author,path+"/termination-requests",key(expected_version=5,reason="再次提出终止以验证唯一性"))
        assert admin("SELECT count(*) FROM community.help_terminations WHERE case_id=%s AND state='pending'",(case_id,))[0][0]==1
        # Bounded maintenance sweep expires the second case without touching work state.
        case2,path2=seed()
        post(author,path2+"/termination-requests",key(expected_version=2,reason="批量到期清扫夹具"))
        admin("UPDATE community.help_terminations SET created_at=now()-interval '2 minutes',expires_at=now()-interval '1 minute' WHERE case_id=%s AND state='pending'",(case2["id"],))
        with transaction() as cur:
            cur.execute("SELECT * FROM community.help_expire_terminations(20)")
            swept=cur.fetchall()
            cur.execute("SELECT * FROM community.help_expire_terminations(20)")
            empty=cur.fetchall()
        assert len(swept)>=1 and empty==[],(swept,empty)
        assert admin("SELECT state FROM community.help_terminations WHERE case_id=%s",(case2["id"],))[0][0]=="expired"
        # Expiry is not acceptance: the case stays active and no delivery is accepted.
        assert admin("SELECT state FROM community.help_cases WHERE id=%s",(case2["id"],))[0][0]=="active"
        # Newest-first ordering and a rejected tampered cursor.
        for i in range(3):
            post(helper,path2+"/messages",key(expected_version=3+i,body="通知分页夹具 "+str(i)),201)
        first_page=get(author,"notifications")
        ids=[int(row["id"]) for row in first_page["items"]]
        assert ids==sorted(ids,reverse=True) and len(ids)>=3
        assert sum(1 for row in first_page["items"] if not row["read_at"])<=first_page["unread"]
        assert author.get(prefix+"notifications?before=not-a-cursor").status_code==422
        assert all(isinstance(row["title"],str) and row["title"] for row in first_page["items"])
        return {"notifications_and_expiry":"passed","recipient_scoped":True,"unread_counts":True,
                "read_idempotent_and_scoped":True,"expired_termination_unblocks_delivery":True,
                "second_termination_after_expiry":True,"bounded_sweep":True,
                "expiry_never_accepts":True,"cursor_stable":True}
