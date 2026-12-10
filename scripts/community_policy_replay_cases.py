"""Exact committed retries must survive a policy replacement or temporary outage."""
import json
from uuid import uuid4


def run_policy_replay_cases(client,tokens,moderator_token,policy_path,admin):
    """Only change the disposable probe's policy file, never project/live config."""
    original=policy_path.read_bytes();prefix="/api/community/"
    with client(tokens[0]) as author,client(tokens[1]) as helper,client(moderator_token) as reviewer:
        question={"request_id":str(uuid4()),"body":"REPLAY_POLICY_MARKER_Q"}
        created=author.post(prefix+"questions",json=question)
        assert created.status_code==201,created.text
        reply_path="questions/"+created.json()["id"]+"/replies"
        reply={"request_id":str(uuid4()),"body":"REPLAY_POLICY_MARKER_R"}
        submitted=helper.post(prefix+reply_path,json=reply)
        assert submitted.status_code==201,submitted.text
        approved=reviewer.post(prefix+"question-reply-reviews",json={"request_id":str(uuid4()),"reply_id":submitted.json()["id"],"expected_version":1,"publish":True,"reason":"规则更新重放测试"})
        assert approved.status_code==200,approved.text
        help_body={"request_id":str(uuid4()),"mode":"free","title":"重试确认", "summary":"REPLAY_POLICY_MARKER_H","category":"测试","service_kind":"guidance"}
        help_created=author.post(prefix+"help-requests",json=help_body)
        assert help_created.status_code==201,help_created.text
        count=admin("SELECT count(*) FROM community.question_admission_events")[0][0]
        try:
            changed=json.loads(original);changed["version"]+=".replay"
            changed["rules"].append({"id":"probe-policy-replay","action":"block","mode":"phrase","terms":[question["body"],reply["body"],help_body["summary"]]})
            policy_path.write_text(json.dumps(changed),encoding="utf8")
            for path,payload,caller,identifier in (("questions",question,author,created.json()["id"]),(reply_path,reply,helper,submitted.json()["id"]),("help-requests",help_body,author,help_created.json()["id"])):
                existing=caller.post(prefix+path,json=payload)
                assert existing.status_code==200 and existing.json()["id"]==identifier and existing.json()["replayed"],existing.text
                if path==reply_path:assert existing.json()["visibility"]=="public"
                blocked=caller.post(prefix+path,json={**payload,"request_id":str(uuid4())})
                assert blocked.status_code==422 and blocked.json()["detail"]["code"]=="content_blocked",blocked.text
                conflict=caller.post(prefix+path,json={**payload,"body":"changed"} if path!="help-requests" else {**payload,"summary":"changed"})
                assert conflict.status_code==409,conflict.text
            assert admin("SELECT count(*) FROM community.question_admission_events")[0][0]==count
            policy_path.write_text("{",encoding="utf8")
            assert author.post(prefix+"questions",json=question).status_code==200
            assert helper.post(prefix+reply_path,json=reply).status_code==200
            assert author.post(prefix+"help-requests",json=help_body).status_code==200
            assert author.post(prefix+"questions",json={"request_id":str(uuid4()),"body":"new input"}).status_code==503
        finally:policy_path.write_bytes(original)
    return {"policy_changed_replay":"passed","existing_confirmable_new_blocked":True,"unavailable_policy_replay_without_new_write":True,"approved_reply_replay_reports_current_visibility":True}
