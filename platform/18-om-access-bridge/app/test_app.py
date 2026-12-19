"""Unit tests for the pure logic of om-access-bridge (no network).

    cd platform/18-om-access-bridge/app && python -m pytest -q test_app.py
"""

import base64
import hashlib
import hmac
import json
from pathlib import Path

import pytest

import app

NOW = 1_800_000_000_000
BOT = "accessbridgebot"
DP = "<#E::dataProduct::dfu_opensource_usage>"
TABLE = "<#E::table::trino.gold.dfu_opensource_usage_gold.mart_oss_country_quarter>"


def task(status, *, about=DP, user="data.engineer", approver="data.steward", stage=None, expires=NOW + 86_400_000,
         tid="t1"):
    return {"id": tid, "taskId": f"TASK-{tid}", "status": status, "about": about,
            "createdBy": {"name": user, "type": "user"},
            "approvedBy": {"name": approver, "type": "user"} if approver else None,
            "workflowStageId": stage, "payload": {"expirationDate": expires}}


def kinds(p):
    return [(a.kind, a.task_id, a.transition) for a in p.actions]


# --- entity links and roles -------------------------------------------------

def test_role_for_data_product():
    assert app.role_for_about(DP) == "data_product:dfu_opensource_usage"


def test_role_for_trino_table_is_schema_scoped():
    assert app.role_for_about(TABLE) == "data_access:gold.dfu_opensource_usage_gold"


def test_role_for_entity_reference_dict():
    ref = {"type": "dataProduct", "fullyQualifiedName": "sales"}
    assert app.role_for_about(ref) == "data_product:sales"


def test_role_for_unsupported_entities():
    assert app.role_for_about("<#E::dashboard::superset.2>") is None
    assert app.role_for_about("<#E::table::postgres.db.schema.t>") is None
    assert app.role_for_about("not a link") is None


def test_quoted_fqn_parts():
    assert app.split_fqn('trino.gold."a.b".t') == ["trino", "gold", "a.b", "t"]
    assert app.trino_table_name('trino.gold."a.b".t') == "gold.a.b.t"
    assert app.trino_table_name("superset.2") is None


# --- planning ---------------------------------------------------------------

def test_approved_by_someone_else_is_granted():
    p = app.plan([task("Approved")], NOW, BOT)
    assert kinds(p) == [("grant", "t1", "markAsGranted")]
    assert p.keep == {("data.engineer", "data_product:dfu_opensource_usage")}


@pytest.mark.parametrize("approver", ["data.engineer", BOT, None])
def test_self_bot_or_unknown_approval_is_not_granted(approver):
    p = app.plan([task("Approved", approver=approver)], NOW, BOT)
    assert [a.kind for a in p.actions] == ["skip"]
    assert p.keep == set()


@pytest.mark.parametrize("approver", ["data.engineer", BOT, None])
def test_granted_without_valid_approval_is_not_kept(approver):
    p = app.plan([task("Granted", approver=approver)], NOW, BOT)
    assert [a.kind for a in p.actions] == ["skip"]
    assert p.keep == set()


def test_granted_within_period_is_kept():
    p = app.plan([task("Granted")], NOW, BOT)
    assert p.actions == []
    assert p.keep == {("data.engineer", "data_product:dfu_opensource_usage")}


def test_granted_past_expiry_is_expired_and_dropped():
    p = app.plan([task("Granted", expires=NOW - 1)], NOW, BOT)
    assert kinds(p) == [("expire", "t1", "expire")]
    assert p.keep == set()


def test_manual_revoke_and_expiry_end_states():
    p = app.plan([task("ManualRevoke", stage="revoking", tid="a"),
                  task("ManualRevoke", stage="expiring", tid="b")], NOW, BOT)
    assert kinds(p) == [("revoke", "a", "markAsRevoked"), ("revoke", "b", "markAsExpired")]
    assert p.keep == set()


def test_revoke_keeps_role_another_grant_still_needs():
    p = app.plan([task("ManualRevoke", stage="revoking", tid="old"), task("Granted", tid="new")], NOW, BOT)
    assert ("data.engineer", "data_product:dfu_opensource_usage") in p.keep
    assert [a.kind for a in p.actions] == ["revoke"]
    assert "kept" in p.actions[0].reason


def test_unsupported_request_is_skipped():
    p = app.plan([task("Approved", about="<#E::dashboard::superset.2>")], NOW, BOT)
    assert [a.kind for a in p.actions] == ["skip"]


# --- OPA document -----------------------------------------------------------

def test_grants_document_shape():
    doc = app.grants_document(
        {("bob", "data_product:x"), ("alice", "data_access:gold.s"), ("alice", "data_product:x")},
        {"x": ["gold.s.b", "gold.s.a"]})
    assert doc == {
        "users": {"alice": ["data_access:gold.s", "data_product:x"], "bob": ["data_product:x"]},
        "data_products": {"x": {"tables": ["gold.s.a", "gold.s.b"]}},
    }


# --- webhook signature ------------------------------------------------------

def test_signature_accepts_om_format_and_rejects_others():
    body = b'{"eventType":"entityUpdated"}'
    sig = base64.b64encode(hmac.new(b"s3cret", body, hashlib.sha256).digest()).decode()
    assert app.verify_signature("s3cret", body, f"sha256={sig}")
    assert not app.verify_signature("s3cret", body + b" ", f"sha256={sig}")
    assert not app.verify_signature("other", body, f"sha256={sig}")
    assert not app.verify_signature("", body, f"sha256={sig}")
    assert not app.verify_signature("s3cret", body, sig)


# --- workflow definition ----------------------------------------------------

def test_workflow_definition_is_consistent():
    wf = json.loads((Path(app.__file__).parent / "workflows" / "DataAccessRequestTaskWorkflow.json").read_text())
    assert wf["name"] == "DataAccessRequestTaskWorkflow"
    nodes = {n["name"]: n for n in wf["nodes"]}
    for e in wf["edges"]:
        assert e["from"] in nodes and e["to"] in nodes, e
    transitions = {t["id"] for n in wf["nodes"] if n.get("subType") == "userApprovalTask"
                   for t in n["config"]["transitionMetadata"]}
    # Every transition the bridge resolves must exist in the workflow.
    assert {"markAsGranted", "expire", "markAsRevoked", "markAsExpired"} <= transitions
    for n in wf["nodes"]:
        if n.get("subType") == "userApprovalTask":
            # An empty assignee list must never auto-approve a request.
            assert n["config"]["assignees"]["emptyAssigneeStrategy"] != "none", n["name"]


def test_request_page_only_framed_by_its_own_site():
    from fastapi.testclient import TestClient
    r = TestClient(app.app).get("/")  # no `with`: startup (OpenMetadata, reconcile loop) does not run
    assert r.status_code == 200
    assert r.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
