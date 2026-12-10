"""Recruitment/selection acceptance cases, using actual mounted API and PostgreSQL."""
import hashlib
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from psycopg2 import Error as DatabaseError


def run_help_cases(client,tokens,moderator_token,admin,transaction):
    """No service mocks. Caller owns and removes the disposable database."""
    extra_token=secrets.token_urlsafe(32);extra_id=str(uuid4())
    admin("INSERT INTO community.members(id,subject,display_name) VALUES(%s,%s,%s)",(extra_id,"help-probe:"+extra_id,"Another helper"))
    admin("INSERT INTO community.sessions(token_digest,member_id,expires_at) VALUES(%s,%s,now()+interval '5 minutes')",
          (hashlib.sha256(extra_token.encode()).digest(),extra_id))
    prefix="/api/community/"

    def post(c,path,body=None,status=200,method="POST"):
        response=c.request(method,prefix+path,json=body)
        assert response.status_code==status,(path,response.status_code,response.text)
        return response.json()

    def get(c,path,status=200):
        response=c.get(prefix+path)
        assert response.status_code==status,(path,response.status_code,response.text)
        return response.json()

    def key(**values):return {"request_id":str(uuid4()),**values}

    draft={"mode":"free","title":"请排查模板分页","summary":"已有脱敏模板，希望确认每人一页。",
           "private_context":"PRIVATE_CONTEXT_ONLY_PARTICIPANTS_72819","category":"文档处理","service_kind":"diagnosis"}
    agreement={"deliverables":"问题定位和修订步骤","acceptance_criteria":"两条记录分别一页且无截断",
               "excluded_scope":"不含发送通知与真实客户信息","max_revisions":2,"deadline_at":None}
    with client(tokens[0]) as author,client(tokens[1]) as helper,client(extra_token) as another,client(moderator_token) as reviewer,client() as guest:
        post(guest,"help-requests",key(**draft),401)
        post(author,"help-requests",key(**{**draft,"mode":"paid"}),422)
        count=admin("SELECT count(*) FROM community.help_requests")[0][0]
        post(author,"help-requests",key(**{**draft,"summary":"出售银行卡"}),422)
        assert admin("SELECT count(*) FROM community.help_requests")[0][0]==count

        def open_request():
            body=key(**draft);created=post(author,"help-requests",body,201);identifier=created["id"]
            assert post(author,"help-requests",body)["id"]==identifier
            post(author,"help-requests",{**body,"summary":"changed"},409)
            path="help-requests/"+identifier
            assert get(author,path)["item"]["private_context"]==draft["private_context"]
            get(guest,path,404);get(helper,path,404);get(reviewer,path,404)
            published=post(author,path+"/publish",key(expected_version=1,public_confirmed=True))
            assert published["version"]==2 and published["visibility"]=="pending"
            queue=get(reviewer,"help-reviews")
            queued=next(row for row in queue["items"] if row["id"]==identifier)
            assert "private_context" not in queued and draft["private_context"] not in json.dumps(queue)
            post(helper,path+"/review",key(expected_version=999,publish=True,reason="not authorized"),403)
            approved=post(reviewer,path+"/review",key(expected_version=2,publish=True,reason="公开摘要脱敏完整"))
            assert approved["version"]==3 and approved["visibility"]=="public"
            public=get(guest,path)["item"]
            assert "private_context" not in public and draft["private_context"] not in json.dumps(get(guest,"help-requests"))
            assert "private_context" not in get(helper,path)["item"]
            assert "private_context" not in get(reviewer,path)["item"]
            return identifier,path

        identifier,path=open_request()
        application=key(approach="先检查段落与合并域设置。",estimate="需要两条脱敏样例")
        post(author,path+"/applications",application,403)
        post(guest,path+"/applications",application,401)
        applied=post(helper,path+"/applications",application,201)
        assert post(helper,path+"/applications",application)["id"]==applied["id"]
        post(helper,path+"/applications",{**application,"approach":"changed"},409)
        post(helper,path+"/applications",key(approach="another duplicate",estimate="test"),409)
        applied2=post(another,path+"/applications",key(approach="带你逐步排查",estimate="提供操作指导"),201)
        assert {row["id"] for row in get(helper,path+"/applications")["items"]}=={applied["id"]}
        assert {row["id"] for row in get(another,path+"/applications")["items"]}=={applied2["id"]}
        assert len(get(author,path+"/applications")["items"])==2
        assert get(reviewer,path+"/applications")["items"]==[]

        _other_identifier,other_path=open_request()
        wrong=post(helper,other_path+"/applications",key(approach="wrong request",estimate="test"),201)
        post(author,path+"/selection",key(expected_version=3,application_id=wrong["id"],requester_confirmed=True,agreement=agreement),409)
        selections=[key(expected_version=3,application_id=a["id"],requester_confirmed=True,agreement=agreement) for a in (applied,applied2)]

        def select_one(payload):
            with client(tokens[0]) as caller:
                response=caller.post(prefix+path+"/selection",json=payload)
                return response.status_code,response.json(),payload
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(select_one,selections))
        assert sorted(row[0] for row in results)==[201,409],results
        selected=next(row for row in results if row[0]==201);case=selected[1];case_path="cases/"+case["id"]
        is_first=selected[2]["application_id"]==applied["id"]
        chosen=helper if is_first else another;loser=another if is_first else helper
        assert post(author,path+"/selection",selected[2])["id"]==case["id"]
        assert admin("SELECT count(*) FROM community.help_cases WHERE request_id=%s AND state<>'cancelled'",(identifier,))[0][0]==1
        assert get(chosen,case_path)["item"]["acceptances"]==1
        assert "private_context" not in get(chosen,case_path)["item"]
        get(loser,case_path,404);get(reviewer,case_path,404);get(guest,case_path,401)
        confirm=key(expected_version=1,agreement_id=case["agreement_id"])
        post(author,case_path+"/agreement-acceptances",confirm,403)
        post(chosen,case_path+"/agreement-acceptances",key(expected_version=1,agreement_id=str(uuid4())),409)
        active=post(chosen,case_path+"/agreement-acceptances",confirm)
        assert active["state"]=="active" and active["version"]==2
        assert post(chosen,case_path+"/agreement-acceptances",confirm)["replayed"]
        assert get(chosen,case_path)["item"]["private_context"]==draft["private_context"]
        assert get(chosen,case_path)["item"]["acceptances"]==2
        post(author,case_path+"/cancel-selection",key(expected_version=2,reason="cannot silently cancel active"),409)
        post(chosen,case_path+"/decline",key(expected_version=2,reason="cannot decline active"),409)
        post(author,path+"/close",key(expected_version=4,reason="cannot directly close assigned"),409)
        hidden=post(reviewer,path+"/review",key(expected_version=4,publish=False,reason="公开内容事后隐藏演练"))
        assert hidden["visibility"]=="hidden" and hidden["state"]=="assigned"
        get(guest,path,404)
        assert get(chosen,case_path)["item"]["private_context"]==draft["private_context"]

        # Decline reopens recruitment but doesn't reactivate rejected applications.
        second=post(author,other_path+"/selection",key(expected_version=3,application_id=wrong["id"],requester_confirmed=True,agreement=agreement),201)
        second_path="cases/"+second["id"]
        declined=post(helper,second_path+"/decline",key(expected_version=1,reason="当前条件不适合承接"))
        assert declined["state"]=="cancelled"
        reopened=get(author,other_path)["item"]
        assert reopened["state"]=="open" and reopened["version"]==5
        own=get(helper,other_path+"/applications")["items"][0]
        assert own["state"]=="not_selected"
        fresh=post(helper,"applications/"+own["id"],key(expected_version=own["version"],approach="重新确认可以指导",estimate="逐步排查"),method="PATCH")
        assert fresh["state"]=="active"
        second_selection=post(author,other_path+"/selection",key(expected_version=5,application_id=own["id"],requester_confirmed=True,agreement=agreement),201)
        assert second_selection["id"]!=second["id"]

        def race(action):
            token,tail,data=action
            with client(token) as caller:
                response=caller.post(prefix+"cases/"+second_selection["id"]+tail,json=data)
                return response.status_code,response.json()
        actions=[(tokens[1],"/agreement-acceptances",key(expected_version=1,agreement_id=second_selection["agreement_id"])),
                 (tokens[0],"/cancel-selection",key(expected_version=1,reason="先暂停选人"))]
        with ThreadPoolExecutor(max_workers=2) as pool:raced=list(pool.map(race,actions))
        assert sorted(row[0] for row in raced)==[200,409],raced
        observed=get(author,"cases/"+second_selection["id"])["item"]
        request_observed=get(author,other_path)["item"]
        assert observed["state"] in {"active","cancelled"}
        assert (observed["state"],request_observed["state"]) in {("active","assigned"),("cancelled","open")}

        # Author edits must not alter assigned scope or retain old applications.
        post(author,path,{**key(**draft),"expected_version":5},409,method="PATCH")
        edit_id,edit_path=open_request()
        edit_application=post(helper,edit_path+"/applications",key(approach="基于旧范围的申请",estimate="旧条件"),201)
        edit_body=key(**{**draft,"summary":"修改后的脱敏范围，需要重新确认。"},expected_version=3)
        post(helper,edit_path,edit_body,404,method="PATCH")
        post(author,edit_path,{**edit_body,"expected_version":2},409,method="PATCH")
        post(author,edit_path,{**edit_body,"summary":"出售银行卡"},422,method="PATCH")
        assert get(author,edit_path)["item"]["version"]==3
        edited=post(author,edit_path,edit_body,method="PATCH")
        assert edited["version"]==4 and edited["visibility"]=="pending"
        assert post(author,edit_path,edit_body,method="PATCH")["replayed"]
        get(guest,edit_path,404)
        post(reviewer,edit_path+"/review",key(expected_version=3,publish=True,reason="stale inspection"),409)
        post(reviewer,edit_path+"/review",key(expected_version=4,publish=True,reason="已重新核对修改内容"))
        assert get(helper,edit_path+"/applications")["items"][0]["state"]=="not_selected"
        post(author,edit_path+"/selection",key(expected_version=5,application_id=edit_application["id"],requester_confirmed=True,agreement=agreement),409)
        assert admin("SELECT count(*) FROM community.help_request_events WHERE request_id=%s AND kind='edit'",(edit_id,))[0][0]==1

        for table in ("help_requests","help_applications","help_cases","help_agreements","help_operations","help_notifications","help_case_events","help_request_events"):
            try:
                with transaction() as cur:cur.execute("SELECT * FROM community."+table)
            except (DatabaseError,RuntimeError) as exc:assert getattr(exc,"pgcode",None)=="42501" or getattr(exc.__cause__,"pgcode",None)=="42501"
            else:raise AssertionError("private table read granted: "+table)
        assert admin("SELECT count(*) FROM community.help_case_events WHERE case_id=%s",(case["id"],))[0][0]==2
        assert admin("SELECT count(*) FROM community.help_notifications n JOIN community.help_case_events e ON e.id=n.event_id WHERE e.case_id=%s",(case["id"],))[0][0]==2
    return {"help_recruitment":"passed","mode":"free_only","independent_review":True,"private_context_scoped":True,
            "application_scoped":True,"two_parallel_selections_one_case":True,"bilateral_same_agreement":True,
            "selection_replay_once":True,"decline_reopen_reselect":True,"accept_cancel_race_atomic":True,"private_raw_tables_denied":True,
            "edit_rechecks_publication_and_invalidates_old_applications":True,"assigned_scope_edit_rejected":True}
