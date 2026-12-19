"""End-to-end test of the data-product access request flow (ADR-0008).

Runs inside the om-access-bridge pod (tests/integration/om-bridge-e2e.sh copies
it there), so it uses the bridge's own code, bot token and cluster DNS:

  1. the bridge files a Data Access Request as E2E_REQUESTER;
  2. the requester cannot approve it (OpenMetadata TaskAuthorPolicy);
  3. E2E_APPROVER, a member of the product's owning team, approves it;
  4. the bridge grants it: task Granted, Keycloak realm role, OPA allows a
     product table for the requester but not for the approver;
  5. the approver revokes it; the role and the OPA grant disappear.

    python3 om_bridge_e2e.py [grant|revoke|all]
"""
import asyncio
import json
import os
import sys
import time

import httpx

sys.path.insert(0, "/srv")
import app  # noqa: E402  (the bridge itself: same code path as POST /api/requests)

REQUESTER = os.environ.get("E2E_REQUESTER", "data.engineer")
APPROVER = os.environ.get("E2E_APPROVER", "data.steward")
PRODUCT = os.environ["E2E_DATA_PRODUCT"]
ROLE = f"data_product:{PRODUCT}"
OM = "http://openmetadata.uwv-meta.svc.cluster.local:8585/api/v1"
OPA = os.environ.get("E2E_OPA_URL", "http://opa-server.uwv-platform.svc.cluster.local:8081/v1/data/trino/allow")
H = {"Authorization": f"Bearer {os.environ['OM_BOT_TOKEN']}"}
STATE = "/tmp/om_bridge_e2e_task.json"


def om(method, path, as_user=None, **kw):
    h = dict(H)
    if as_user:
        h["X-Impersonate-User"] = as_user
    return httpx.request(method, OM + path, headers=h, timeout=30, **kw)


def task(tid):
    return om("GET", f"/tasks/{tid}", params={"fields": "payload,about,createdBy,assignees,reviewers,availableTransitions"}).json()


def show(label, t):
    print(f"  {label:28s} status={t.get('status')} stage={t.get('workflowStageId')} "
          f"assignees={[a['name'] for a in t.get('assignees') or []]} "
          f"next={[x['id'] for x in t.get('availableTransitions') or []]} "
          f"approvedBy={(t.get('approvedBy') or {}).get('name')}")


_TABLE = None


def product_table():
    global _TABLE
    if _TABLE is None:
        tables = asyncio.run(app.openmetadata.data_product_tables()).get(PRODUCT) or []
        if not tables:
            print(f"SKIP data product {PRODUCT} has no Trino tables")
            sys.exit(0)
        _TABLE = tables[0].split(".")
        print("   probe table:", ".".join(_TABLE))
    return _TABLE


def opa_allows(user):
    catalog, schema, table = product_table()
    q = {"input": {"context": {"identity": {"user": user, "groups": []}}, "action": {
        "operation": "SelectFromColumns", "resource": {"table": {
            "catalogName": catalog, "schemaName": schema, "tableName": table, "columns": []}}}}}
    return httpx.post(OPA, json=q, timeout=10).json().get("result")


def keycloak_members():
    async def run():
        kc = app.Keycloak()
        async with httpx.AsyncClient(timeout=15) as c:
            headers = {"Authorization": f"Bearer {await kc._token(c)}"}
            roles = await kc._roles(c, headers)
            if ROLE not in roles:
                return None
            return sorted(await kc._members(c, headers, ROLE))
    return asyncio.run(run())


def wait_status(tid, want, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        t = task(tid)
        if t.get("status") == want:
            return t
        time.sleep(3)
    return task(tid)


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        sys.exit(1)


def grant():
    print("== before")
    check("no OPA access for the requester yet", opa_allows(REQUESTER) is False)

    print("== request filed by the bridge as", REQUESTER)
    expires = int((time.time() + 7 * 86400) * 1000)
    if os.path.exists(STATE) and task(json.load(open(STATE))["id"]).get("status") == "Open":
        created = {"id": json.load(open(STATE))["id"]}
        print("   (reusing the open request from a previous run)")
    else:
      created = asyncio.run(app.openmetadata.create_request(
        requester=REQUESTER, about=f"<#E::dataProduct::{PRODUCT}>", expires_ms=expires,
        reason="Purpose: end-to-end test of the access-request flow\n\nAutomated test; revoked right after."))
    tid = created["id"]
    json.dump({"id": tid}, open(STATE, "w"))
    t = task(tid)
    show("created", t)
    check("task created by the requester", (t.get("createdBy") or {}).get("name") == REQUESTER)
    names = [a["name"] for a in t.get("assignees") or []]
    check("the approver is an assignee (owner or owning-team member)", APPROVER in names)
    check("the requester is not an assignee", REQUESTER not in names)

    print("== the requester tries to approve their own request")
    r = om("POST", f"/tasks/{tid}/resolve", as_user=REQUESTER, json={"transitionId": "approve", "comment": "self"})
    print("  ", r.status_code, r.text[:160])
    check("self-approval refused", r.status_code in (400, 401, 403))

    print("== approved by", APPROVER)
    r = om("POST", f"/tasks/{tid}/resolve", as_user=APPROVER,
           json={"transitionId": "approve", "comment": "Approved for the end-to-end test."})
    print("  ", r.status_code, r.text[:160] if r.status_code >= 300 else "")
    check("owner approval accepted", r.status_code < 300)

    t0 = time.time()
    t = wait_status(tid, "Granted")
    show(f"after {time.time() - t0:.0f}s", t)
    check("bridge moved the task to Granted", t.get("status") == "Granted")
    check("approvedBy is the approver", (t.get("approvedBy") or {}).get("name") == APPROVER)
    members = keycloak_members()
    print("   Keycloak", ROLE, "members:", members)
    check("Keycloak role granted", members is not None and REQUESTER in members)
    for _ in range(20):  # the OPA bundle refresh takes a few seconds
        if opa_allows(REQUESTER):
            break
        time.sleep(3)
    check("OPA now allows the requester on a product table", opa_allows(REQUESTER) is True)
    check("OPA still denies the approver (no grant)", opa_allows(APPROVER) is False)


def revoke():
    tid = json.load(open(STATE))["id"]
    print("== revoked by", APPROVER)
    r = om("POST", f"/tasks/{tid}/resolve", as_user=APPROVER,
           json={"transitionId": "revoke", "comment": "End of the end-to-end test."})
    print("  ", r.status_code, r.text[:160] if r.status_code >= 300 else "")
    check("revoke accepted", r.status_code < 300)
    t0 = time.time()
    t = wait_status(tid, "Revoked")
    show(f"after {time.time() - t0:.0f}s", t)
    check("bridge moved the task to Revoked", t.get("status") == "Revoked")
    members = keycloak_members()
    print("   Keycloak", ROLE, "members:", members)
    check("Keycloak role removed", not members or REQUESTER not in members)
    for _ in range(20):
        if opa_allows(REQUESTER) is False:
            break
        time.sleep(3)
    check("OPA denies the requester again", opa_allows(REQUESTER) is False)


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("grant", "all"):
        grant()
    if step in ("revoke", "all"):
        revoke()
