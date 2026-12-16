"""Offline design checks, not a service/SQL/load test. Uses only Python stdlib."""
import ast
from collections import deque
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
docs = root / "docs"
contract = json.loads((docs / "COMMUNITY_DESIGN_CONTRACT.json").read_text(encoding="utf-8"))
names = ["COMMUNITY_XIADAO.md", "COMMUNITY_ARCHITECTURE.md", "COMMUNITY_DATA_MODEL.md", "COMMUNITY_DELIVERY_PLAN.md"]
checks = []
def check(name, condition):
    if not condition:
        raise AssertionError(name)
    checks.append(name)

texts = {n:(docs/n).read_text(encoding="utf-8") for n in names}
for name, text in texts.items():
    check(name+": balanced code fences", text.count("```") % 2 == 0)
    for reference in set(re.findall(r"COMMUNITY_[A-Z_]+\.(?:md|json)", text)):
        check(name+": local reference "+reference, (docs/reference).is_file())

states = set(contract["case_states"])
terminal = set(contract["case_terminal"])
edges = contract["transitions"]
check("unique case states", len(states) == len(contract["case_states"]))
check("terminal states are declared", terminal <= states)
check("paid feature disabled", contract["payment_enabled"] is False)
check("idempotent replay must reauthorize", contract["object_authorization_before_idempotent_replay"] is True)
check("all states have request projection", set(contract["request_projection"]) == states)
check("actions unique", len({e["action"] for e in edges}) == len(edges))
for e in edges:
    check(e["action"]+": declared states", e["from"] in states and e["to"] in states)
    check(e["action"]+": terminal immutable", e["from"] not in terminal)
    check(e["action"]+": concurrency version guard", "current_version" in e["guards"])
    check(e["action"]+": actor whitelist", bool(e["roles"]) and set(e["roles"]) <= {"requester","helper","support","system"})
    if "endpoint" in e:
        check(e["action"]+": endpoint documented", e["endpoint"] in texts["COMMUNITY_DELIVERY_PLAN.md"])
    else:
        check(e["action"]+": job declared", e.get("job") in contract["jobs"] and e["roles"] == ["system"])
    if e["to"] == "cancelled":
        check(e["action"]+": cancellation projection", e.get("request_to") in {"open","cancelled"})

def reachable(start):
    found, todo = {start}, deque([start])
    while todo:
        current = todo.popleft()
        for edge in edges:
            if edge["from"] == current and edge["to"] not in found:
                found.add(edge["to"]); todo.append(edge["to"])
    return found

check("all states reachable from selection", reachable(contract["case_initial"]) == states)
for state in states - terminal:
    check(state+": path to terminal", bool(reachable(state) & terminal))
check("acceptance requester only", next(e for e in edges if e["action"]=="accept_delivery")["roles"] == ["requester"])
check("delivery helper only", next(e for e in edges if e["action"]=="submit_delivery")["roles"] == ["helper"])
for e in edges:
    if "support" in e["roles"]:
        check(e["action"]+": support requires resolution grant", "support_resolution_grant" in e["guards"])

# Enumerate admission decisions on the declarative model, not on the real API.
roles = ["anonymous","unrelated_member","moderator","requester","helper","support","system"]
rejected_role_cases = 0
missing_guard_cases = 0
for e in edges:
    for role in roles:
        if role not in e["roles"]:
            rejected_role_cases += 1
    for guard in e["guards"]:
        supplied = set(e["guards"]) - {guard}
        check(e["action"]+": missing "+guard+" not admitted", not set(e["guards"]) <= supplied)
        missing_guard_cases += 1

# Corroborate a few architectural baseline facts without importing application code.
package = json.loads((root/"shilie/package.json").read_text())
check("existing Vue dependency", package["dependencies"]["vue"] == "3.5.24")
check("existing Pinia dependency", package["dependencies"]["pinia"] == "2.3.1")
tree = ast.parse((root/"src/rag_tech_retriever/platform/community_migrations.py").read_text(encoding="utf-8"))
migrations = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="MIGRATIONS" for t in n.targets))
check("baseline migrations retained and additive questions migration", len(migrations)>=18 and migrations[:2]==("community_schema.sql","community_identity.sql"))
check("all baseline SQL scripts exist", all((root/"src/rag_tech_retriever/platform"/n).is_file() for n in migrations))
api = (root/"src/rag_tech_retriever/api/routes/community.py").read_text(encoding="utf-8")
check("baseline community cookie distinct", '__Secure-community_session' in api)
model = texts["COMMUNITY_DATA_MODEL.md"]
check("noncancelled single unique constraint documented", "UNIQUE(request_id) WHERE state<>'cancelled'" in model)
check("versioned reply references documented", "reply_versions(question_id,reply_id,version)" in model)
check("retention and access not conflated", "撤销窗口" in texts["COMMUNITY_ARCHITECTURE.md"])

paths = [docs/n for n in names] + [docs/"COMMUNITY_DESIGN_CONTRACT.json", Path(__file__).resolve(), root/"shilie/package.json", root/"src/rag_tech_retriever/platform/community_migrations.py"]
result = {
    "status":"offline_design_structure_checked_not_runtime_verified",
    "checks_passed":len(checks), "case_states":len(states), "transition_rules":len(edges),
    "declarative_role_rejections":rejected_role_cases, "declarative_missing_guard_rejections":missing_guard_cases,
    "not_proved":["database DDL/locks", "real object authorization", "HTTP contracts", "UI rendering", "capacity", "payment compliance", "backup recovery"],
    "checks":checks,
    "manifest":[{"path":str(p.resolve()),"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]
}
destination=docs/"COMMUNITY_DESIGN_CHECK_RESULTS.json"
destination.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps({k:v for k,v in result.items() if k not in {"checks","manifest"}},ensure_ascii=False))
print(str(destination.resolve()))
