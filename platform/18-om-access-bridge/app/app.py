"""om-access-bridge: OpenMetadata Data Access Requests -> Keycloak + OPA (ADR-0008).

OpenMetadata 2.x has a first-class task type for access requests
(`DataAccessRequest`) with a lifecycle Open -> Approved -> Granted ->
Revoked/Expired. The open-source edition ships the task type but not the
"Request access" button or the Policy Agent that carries out grants, and the
Policy Agent has no Trino support anyway. This bridge supplies both halves:

1. Request. A logged-in portal user asks for access to a data product (or a
   Trino table) at /access-request-api/. The ingress authenticates the call
   with the portal's oauth2-proxy and forwards the user's Keycloak access
   token; the bridge verifies its signature and files the task in
   OpenMetadata *as that user* (bot impersonation, X-Impersonate-User), with
   the bridge bot as reviewer.

2. Approval. OpenMetadata routes the task through the workflow
   DataAccessRequestTaskWorkflow (workflows/, installed by this bridge) to the
   asset's owners. They approve or reject it in OpenMetadata; the requester
   can never approve their own request.

3. Enforcement. The bridge reconciles every RECONCILE_INTERVAL_SECONDS, and
   at once when OpenMetadata calls the webhook:

     Approved      grant the Keycloak realm role, publish the OPA grants,
                   resolve `markAsGranted`                    -> Granted
     Granted       expiry date passed? resolve `expire`       -> ManualRevoke
     ManualRevoke  remove the role unless another Granted request still
                   needs it, publish the OPA grants, resolve
                   `markAsRevoked` / `markAsExpired`          -> Revoked/Expired

   Keycloak is reconciled declaratively: a realm role the bridge created
   (attribute managedBy=om-access-bridge) holds exactly the users with a live
   grant, so a grant left behind by a failed run or a manual edit is removed.

   OPA reads ConfigMap opa-access-grants and allows Trino access per username
   (opa-policies-src/trino/trino-access-grants.rego).

Roles:

    <#E::dataProduct::NAME>                   -> data_product:NAME
    <#E::table::trino.CATALOG.SCHEMA.TABLE>   -> data_access:CATALOG.SCHEMA

OpenMetadata stays the source of truth: the webhook body is never trusted,
it only triggers a reconcile that reads the tasks through the API.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jwt
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

LOG = logging.getLogger("om-access-bridge")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
# One line per HTTP call every reconcile round is noise; errors still surface.
logging.getLogger("httpx").setLevel(logging.WARNING)

HERE = Path(__file__).parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


OM_BASE_URL = _env("OM_BASE_URL", "http://openmetadata.uwv-meta.svc.cluster.local:8585").rstrip("/")
OM_UI_URL = _env("OM_UI_URL", OM_BASE_URL).rstrip("/")
# Token of a bot with impersonation enabled (allowImpersonation + Impersonate
# permission). OM_ADMIN_TOKEN is the pre-2.x name.
OM_BOT_TOKEN = _env("OM_BOT_TOKEN") or _env("OM_ADMIN_TOKEN")
OM_WEBHOOK_SECRET = _env("OM_WEBHOOK_SECRET")
TRINO_SERVICE = _env("TRINO_SERVICE", "trino")

KEYCLOAK_URL = _env("KEYCLOAK_URL", "http://keycloak.uwv-auth.svc.cluster.local:80").rstrip("/")
KEYCLOAK_REALM = _env("KEYCLOAK_REALM", "uwv")
KEYCLOAK_CLIENT_ID = _env("KEYCLOAK_CLIENT_ID", "om-access-bridge")
KEYCLOAK_CLIENT_SECRET = _env("KEYCLOAK_CLIENT_SECRET")
# Issuers accepted on user tokens: the browser-facing Keycloak URLs.
KEYCLOAK_ISSUERS = [s.strip() for s in _env("KEYCLOAK_ISSUERS").split(",") if s.strip()]
# Clients whose access tokens may file requests (the portal's oauth2-proxy).
KEYCLOAK_ALLOWED_AZP = [s.strip() for s in _env("KEYCLOAK_ALLOWED_AZP", "portal").split(",") if s.strip()]
# Realm roles the bridge creates carry this attribute; their members are
# managed declaratively (exactly the users with a live grant).
MANAGED_BY = "om-access-bridge"

OPA_GRANTS_NAMESPACE = _env("OPA_GRANTS_NAMESPACE", "uwv-platform")
OPA_GRANTS_CONFIGMAP = _env("OPA_GRANTS_CONFIGMAP", "opa-access-grants")

RECONCILE_INTERVAL_SECONDS = int(_env("RECONCILE_INTERVAL_SECONDS", "20"))
DEFAULT_ACCESS_DAYS = int(_env("DEFAULT_ACCESS_DAYS", "90"))
MAX_ACCESS_DAYS = int(_env("MAX_ACCESS_DAYS", "365"))
WORKFLOW_FILE = Path(_env("WORKFLOW_FILE", str(HERE / "workflows" / "DataAccessRequestTaskWorkflow.json")))

ACTIVE_STATUSES = "Approved,Granted,ManualRevoke"
_ENTITY_LINK = re.compile(r"^<#E::(?P<type>[^:]+)::(?P<fqn>.+?)>$")


# ---------------------------------------------------------------------------
# Pure logic (unit-tested in test_app.py)
# ---------------------------------------------------------------------------


def _unquote_fqn_part(part: str) -> str:
    return part[1:-1] if len(part) >= 2 and part[0] == part[-1] == '"' else part


def split_fqn(fqn: str) -> list[str]:
    """Split an OpenMetadata FQN on dots outside double quotes."""
    parts, cur, quoted = [], "", False
    for ch in fqn:
        if ch == '"':
            quoted = not quoted
            cur += ch
        elif ch == "." and not quoted:
            parts.append(_unquote_fqn_part(cur))
            cur = ""
        else:
            cur += ch
    parts.append(_unquote_fqn_part(cur))
    return parts


def parse_about(about: Any) -> tuple[str, str] | None:
    """Return (entity_type, fqn) from a task's `about` (entity link or reference)."""
    if isinstance(about, dict):
        etype, fqn = about.get("type"), about.get("fullyQualifiedName") or about.get("name")
        return (etype, fqn) if etype and fqn else None
    if isinstance(about, str):
        m = _ENTITY_LINK.match(about.strip())
        if m:
            return m.group("type"), m.group("fqn")
    return None


def role_for_about(about: Any, trino_service: str = TRINO_SERVICE) -> str | None:
    """The Keycloak realm role an access request on `about` grants, or None."""
    parsed = parse_about(about)
    if not parsed:
        return None
    etype, fqn = parsed
    if etype == "dataProduct":
        return f"data_product:{fqn}"
    if etype == "table":
        parts = split_fqn(fqn)
        if len(parts) == 4 and parts[0] == trino_service:
            return f"data_access:{parts[1]}.{parts[2]}"
    return None


def trino_table_name(table_fqn: str, trino_service: str = TRINO_SERVICE) -> str | None:
    """`trino.gold.schema.table` -> `gold.schema.table` (OPA resource name)."""
    parts = split_fqn(table_fqn)
    if len(parts) == 4 and parts[0] == trino_service:
        return ".".join(parts[1:])
    return None


def _name(ref: Any) -> str | None:
    if isinstance(ref, dict):
        return ref.get("name")
    if isinstance(ref, str):
        return ref
    return None


@dataclass
class Action:
    kind: str  # grant | expire | revoke | skip
    task_id: str
    task_key: str
    user: str
    role: str | None
    transition: str | None = None
    reason: str = ""


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    # (user, role) pairs that must exist after this round: Granted tasks that
    # are not expiring, plus the Approved tasks granted in this round.
    keep: set[tuple[str, str]] = field(default_factory=set)


def plan(tasks: list[dict[str, Any]], now_ms: int, bot_name: str) -> Plan:
    """Decide what to do with the active Data Access Request tasks."""
    p = Plan()
    revokes: list[Action] = []
    for t in tasks:
        tid, key = t.get("id", ""), t.get("taskId") or t.get("id", "")
        user = _name(t.get("createdBy"))
        role = role_for_about(t.get("about"))
        status = t.get("status")
        if not user or not role:
            p.actions.append(Action("skip", tid, key, user or "?", role,
                                    reason=f"unsupported request about={t.get('about')!r}"))
            continue
        approver = _name(t.get("approvedBy"))
        valid_approval = bool(approver) and approver not in (user, bot_name)
        if status in ("Approved", "Granted") and not valid_approval:
            # OpenMetadata already refuses self-approval (TaskAuthorPolicy);
            # this guards against a bot or a misconfigured workflow approving.
            p.actions.append(Action("skip", tid, key, user, role,
                                    reason=f"approval by {approver!r} is not a valid approval"))
            continue
        if status == "Approved":
            p.actions.append(Action("grant", tid, key, user, role, "markAsGranted",
                                    reason=f"approved by {approver}"))
            p.keep.add((user, role))
        elif status == "Granted":
            expires = (t.get("payload") or {}).get("expirationDate")
            if isinstance(expires, (int, float)) and expires <= now_ms:
                p.actions.append(Action("expire", tid, key, user, role, "expire",
                                        reason="access period ended"))
            else:
                p.keep.add((user, role))
        elif status == "ManualRevoke":
            transition = "markAsExpired" if t.get("workflowStageId") == "expiring" else "markAsRevoked"
            revokes.append(Action("revoke", tid, key, user, role, transition))
    # Removals last, and only for roles no other live request still needs.
    for a in revokes:
        if (a.user, a.role) in p.keep:
            a.reason = "role kept: another granted request covers it"
        p.actions.append(a)
    return p


def grants_document(keep: set[tuple[str, str]], products: dict[str, list[str]]) -> dict[str, Any]:
    users: dict[str, list[str]] = {}
    for user, role in sorted(keep):
        users.setdefault(user, []).append(role)
    return {
        "users": users,
        "data_products": {name: {"tables": sorted(tables)} for name, tables in sorted(products.items())},
    }


def verify_signature(secret: str, body: bytes, header: str) -> bool:
    """OpenMetadata signs webhooks as `sha256=<base64(HMAC-SHA256(secret, body))>`."""
    if not secret or not header.startswith("sha256="):
        return False
    received = header.split("=", 1)[1].strip()
    digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
    candidates = {base64.b64encode(digest).decode(), base64.urlsafe_b64encode(digest).decode(), digest.hex()}
    candidates |= {c.rstrip("=") for c in candidates}
    return any(hmac.compare_digest(received, c) for c in candidates)


# ---------------------------------------------------------------------------
# OpenMetadata
# ---------------------------------------------------------------------------


class OpenMetadata:
    def __init__(self, base_url: str, token: str) -> None:
        self.base = base_url
        self.token = token
        claims = jwt.decode(token, options={"verify_signature": False}) if token else {}
        # OM bot tokens carry the bot user's name in `sub`.
        self.bot_name: str = claims.get("sub", "")

    def _client(self, as_user: str | None = None) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.token}"}
        if as_user:
            headers["X-Impersonate-User"] = as_user
        return httpx.AsyncClient(base_url=f"{self.base}/api/v1", headers=headers, timeout=30.0)

    async def get(self, path: str, **params: Any) -> Any:
        async with self._client() as c:
            r = await c.get(path, params=params)
            r.raise_for_status()
            return r.json()

    async def ensure_workflow(self) -> None:
        definition = json.loads(WORKFLOW_FILE.read_text())
        async with self._client() as c:
            r = await c.put("/governance/workflowDefinitions", json=definition)
            if r.status_code >= 300:
                raise RuntimeError(f"workflow upsert failed: {r.status_code} {r.text[:300]}")
        LOG.info("Workflow %s installed (HTTP %s)", definition["name"], r.status_code)

    async def list_active_requests(self) -> list[dict[str, Any]]:
        out, offset = [], 0
        async with self._client() as c:
            while True:
                r = await c.get("/tasks/dataAccessRequests", params={
                    "status": ACTIVE_STATUSES, "limit": 100, "offset": offset,
                    "fields": "payload,about,createdBy,approvedBy,resolution,assignees"})
                r.raise_for_status()
                page = r.json().get("data", [])
                out.extend(page)
                if len(page) < 100:
                    return out
                offset += 100

    async def list_requests_of(self, user: str) -> list[dict[str, Any]]:
        async with self._client() as c:
            r = await c.get("/tasks/dataAccessRequests", params={
                "requestedBy": user, "limit": 50, "fields": "payload,about,createdBy,approvedBy,resolution"})
            r.raise_for_status()
            return r.json().get("data", [])

    async def resolve(self, task_id: str, transition: str, comment: str) -> None:
        async with self._client() as c:
            r = await c.post(f"/tasks/{task_id}/resolve", json={"transitionId": transition, "comment": comment})
            if r.status_code >= 300:
                raise RuntimeError(f"resolve {transition} failed: {r.status_code} {r.text[:300]}")

    async def data_product_tables(self) -> dict[str, list[str]]:
        products: dict[str, list[str]] = {}
        async with self._client() as c:
            r = await c.get("/dataProducts", params={"limit": 1000})
            r.raise_for_status()
            for dp in r.json().get("data", []):
                fqn = dp["fullyQualifiedName"]
                tables, offset = [], 0
                while True:
                    a = await c.get(f"/dataProducts/name/{quote(fqn, safe='')}/assets", params={"limit": 500, "offset": offset})
                    a.raise_for_status()
                    page = a.json().get("data", [])
                    for asset in page:
                        if asset.get("type") == "table":
                            name = trino_table_name(asset.get("fullyQualifiedName", ""))
                            if name:
                                tables.append(name)
                    if len(page) < 500:
                        break
                    offset += 500
                products[fqn] = tables
        return products

    async def create_request(self, *, requester: str, about: str, reason: str, expires_ms: int) -> dict[str, Any]:
        body = {
            "type": "DataAccessRequest",
            "category": "DataAccess",
            "about": about,
            "reviewers": [self.bot_name],
            "payload": {
                "accessType": "FullAccess",
                "requestedAccess": "Read",
                "reason": reason,
                "expirationDate": expires_ms,
            },
        }
        async with self._client(as_user=requester) as c:
            r = await c.post("/tasks", json=body)
        if r.status_code >= 300:
            try:
                message = r.json().get("message", r.text)
            except ValueError:
                message = r.text
            if "non-existent user" in message:
                raise HTTPException(status_code=409, detail=(
                    f"You have no OpenMetadata account yet. Sign in to OpenMetadata once ({OM_UI_URL}), "
                    "or wait for the nightly user sync, then submit the request again."))
            raise HTTPException(status_code=r.status_code if r.status_code < 500 else 502,
                                detail=f"OpenMetadata: {message[:300]}")
        return r.json()


# ---------------------------------------------------------------------------
# Keycloak
# ---------------------------------------------------------------------------


class Keycloak:
    def __init__(self) -> None:
        self.admin = f"{KEYCLOAK_URL}/admin/realms/{KEYCLOAK_REALM}"
        self._jwks: jwt.PyJWKClient | None = None

    async def _token(self, c: httpx.AsyncClient) -> str:
        r = await c.post(f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token", data={
            "grant_type": "client_credentials", "client_id": KEYCLOAK_CLIENT_ID,
            "client_secret": KEYCLOAK_CLIENT_SECRET})
        r.raise_for_status()
        return r.json()["access_token"]

    async def _roles(self, c: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, dict]:
        r = await c.get(f"{self.admin}/roles", params={"briefRepresentation": "false", "max": 5000},
                        headers=headers)
        r.raise_for_status()
        return {x["name"]: x for x in r.json() if x["name"].startswith(("data_product:", "data_access:"))}

    async def _members(self, c: httpx.AsyncClient, headers: dict[str, str], role: str) -> dict[str, str]:
        r = await c.get(f"{self.admin}/roles/{quote(role, safe='')}/users", params={"max": 5000},
                        headers=headers)
        r.raise_for_status()
        return {u["username"]: u["id"] for u in r.json()}

    async def _user_id(self, c: httpx.AsyncClient, headers: dict[str, str], username: str) -> str | None:
        r = await c.get(f"{self.admin}/users", params={"username": username, "exact": "true"}, headers=headers)
        r.raise_for_status()
        return r.json()[0]["id"] if r.json() else None

    async def sync(self, keep: set[tuple[str, str]], revoke: set[tuple[str, str]]) -> set[str]:
        """Make Keycloak match the live grants; return usernames Keycloak does not know.

        keep:   (user, role) pairs that must exist; missing roles are created.
        revoke: pairs to remove from roles the bridge does not manage (roles an
                administrator created); managed roles are reconciled in full.
        """
        missing: set[str] = set()
        async with httpx.AsyncClient(timeout=15.0) as c:
            headers = {"Authorization": f"Bearer {await self._token(c)}"}
            roles = await self._roles(c, headers)
            wanted: dict[str, set[str]] = {}
            for user, role in keep:
                wanted.setdefault(role, set()).add(user)
            for role in wanted.keys() - roles.keys():
                cr = await c.post(f"{self.admin}/roles", headers=headers, json={
                    "name": role,
                    "description": "Granted through approved OpenMetadata Data Access Requests. "
                                   "Members are managed by om-access-bridge: do not edit by hand.",
                    "attributes": {"managedBy": [MANAGED_BY]}})
                if cr.status_code not in (201, 409):
                    cr.raise_for_status()
                LOG.info("Created Keycloak realm role %s", role)
            if wanted.keys() - roles.keys():
                roles = await self._roles(c, headers)
            managed = {n for n, r in roles.items() if MANAGED_BY in (r.get("attributes") or {}).get("managedBy", [])}
            for role in sorted(managed | wanted.keys()):
                rep = roles.get(role)
                if not rep:
                    continue
                ref = [{"id": rep["id"], "name": rep["name"]}]
                members = await self._members(c, headers, role)
                for user in sorted(wanted.get(role, set()) - members.keys()):
                    uid = await self._user_id(c, headers, user)
                    if not uid:
                        missing.add(user)
                        continue
                    r = await c.post(f"{self.admin}/users/{uid}/role-mappings/realm", json=ref, headers=headers)
                    r.raise_for_status()
                    LOG.info("Keycloak: granted %s to %s", role, user)
                drop = set(members) - wanted.get(role, set()) if role in managed else {
                    u for u, rl in revoke if rl == role and u in members and u not in wanted.get(role, set())}
                for user in sorted(drop):
                    r = await c.request("DELETE", f"{self.admin}/users/{members[user]}/role-mappings/realm",
                                        json=ref, headers=headers)
                    r.raise_for_status()
                    LOG.info("Keycloak: removed %s from %s", role, user)
        return missing

    def verify_user_token(self, token: str) -> str:
        """Verify a Keycloak access token from the portal session; return the username."""
        if self._jwks is None:
            self._jwks = jwt.PyJWKClient(
                f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/certs", cache_keys=True)
        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], options={"verify_aud": False},
                                leeway=30)
        except jwt.PyJWTError as e:
            raise HTTPException(status_code=401, detail=f"Invalid session token: {e}") from e
        if KEYCLOAK_ISSUERS and claims.get("iss") not in KEYCLOAK_ISSUERS:
            raise HTTPException(status_code=401, detail="Session token from an unexpected issuer")
        if KEYCLOAK_ALLOWED_AZP and claims.get("azp") not in KEYCLOAK_ALLOWED_AZP:
            raise HTTPException(status_code=401, detail="Session token from an unexpected client")
        username = claims.get("preferred_username")
        if not username:
            raise HTTPException(status_code=401, detail="Session token has no preferred_username")
        return username


# ---------------------------------------------------------------------------
# OPA grants ConfigMap (Kubernetes API, in-cluster service account)
# ---------------------------------------------------------------------------


class GrantsConfigMap:
    """Writes key data.json of a ConfigMap the OPA bundle builder picks up
    (label opa.stackable.tech/bundle=true): OPA sees it as
    data.configmap["opa-access-grants"]["<namespace>"]."""

    SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")

    async def publish(self, document: dict[str, Any]) -> bool:
        payload = json.dumps(document, indent=2, sort_keys=True)
        url = (f"https://kubernetes.default.svc/api/v1/namespaces/{OPA_GRANTS_NAMESPACE}"
               f"/configmaps/{OPA_GRANTS_CONFIGMAP}")
        headers = {"Authorization": f"Bearer {(self.SA / 'token').read_text()}"}
        async with httpx.AsyncClient(verify=str(self.SA / "ca.crt"), timeout=15.0) as c:
            r = await c.get(url, headers=headers)
            r.raise_for_status()
            if (r.json().get("data") or {}).get("data.json") == payload:
                return False
            r = await c.patch(url, content=json.dumps({"data": {"data.json": payload}}),
                              headers={**headers, "Content-Type": "application/merge-patch+json"})
            r.raise_for_status()
        LOG.info("Published OPA grants: %d user(s), %d data product(s)",
                 len(document["users"]), len(document["data_products"]))
        return True


# ---------------------------------------------------------------------------
# Reconciler
# ---------------------------------------------------------------------------

openmetadata = OpenMetadata(OM_BASE_URL, OM_BOT_TOKEN)
keycloak = Keycloak()
grants_cm = GrantsConfigMap()
_reconcile_lock = asyncio.Lock()
_wake = asyncio.Event()
_state: dict[str, Any] = {"last_run": None, "last_error": None, "runs": 0}
_warned: set[str] = set()

_COMMENTS = {
    "markAsGranted": "Access granted by om-access-bridge ({reason}): Keycloak realm role {role}; "
                     "Trino through OPA.",
    "expire": "The access period ended; om-access-bridge removes the grant.",
    "markAsRevoked": "om-access-bridge removed Keycloak realm role {role} and the OPA grant.",
    "markAsExpired": "om-access-bridge removed Keycloak realm role {role} and the OPA grant.",
}


async def reconcile() -> dict[str, Any]:
    async with _reconcile_lock:
        tasks = await openmetadata.list_active_requests()
        p = plan(tasks, int(time.time() * 1000), openmetadata.bot_name)
        for a in p.actions:
            if a.kind == "skip" and a.task_id not in _warned:
                LOG.warning("%s skipped: %s", a.task_key, a.reason)
                _warned.add(a.task_id)
        revoke = {(a.user, a.role) for a in p.actions if a.kind == "revoke"}
        missing = await keycloak.sync(p.keep, revoke)
        for a in p.actions:
            if a.user in missing and a.kind == "grant":
                if a.task_id not in _warned:
                    LOG.error("%s: Keycloak has no user %s; not granting", a.task_key, a.user)
                    _warned.add(a.task_id)
                a.transition = None
        keep = {(u, r) for u, r in p.keep if u not in missing}
        # Publish before moving any task on, so that Granted means enforced.
        products = await openmetadata.data_product_tables()
        await grants_cm.publish(grants_document(keep, products))
        done: list[str] = []
        for a in p.actions:
            if not a.transition:
                continue
            try:
                await openmetadata.resolve(a.task_id, a.transition,
                                           _COMMENTS[a.transition].format(reason=a.reason, role=a.role))
                done.append(f"{a.task_key} {a.kind} {a.role} ({a.user}) -> {a.transition}")
            except Exception as e:  # one bad task must not block the others
                LOG.error("%s: %s", a.task_key, e)
        for line in done:
            LOG.info(line)
        _state.update(last_run=time.time(), last_error=None, runs=_state["runs"] + 1)
        return {"active_requests": len(tasks), "done": done}


async def _reconcile_loop() -> None:
    while True:
        try:
            await reconcile()
        except httpx.TransportError as e:  # OpenMetadata or Keycloak restarting
            _state["last_error"] = str(e)[:300]
            LOG.error("reconcile failed, will retry: %s", e)
        except Exception as e:
            _state["last_error"] = str(e)[:300]
            LOG.exception("reconcile failed: %s", e)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=RECONCILE_INTERVAL_SECONDS)
        except asyncio.TimeoutError:
            pass
        _wake.clear()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

app = FastAPI(title="OM access bridge")


@app.on_event("startup")
async def _startup() -> None:
    if not OM_BOT_TOKEN:
        LOG.error("OM_BOT_TOKEN is not set; the bridge cannot work")
        return
    for attempt in range(30):
        try:
            await openmetadata.ensure_workflow()
            break
        except Exception as e:
            LOG.warning("OpenMetadata not ready (%s); retry %d", e, attempt + 1)
            await asyncio.sleep(10)
    asyncio.create_task(_reconcile_loop())


def _requester(token: str) -> str:
    if not token:
        raise HTTPException(status_code=401, detail="Not logged in (no portal session)")
    return keycloak.verify_user_token(token)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "realm": KEYCLOAK_REALM, "bot": openmetadata.bot_name, "om": OM_BASE_URL,
            "reconcile": {**_state, "interval_seconds": RECONCILE_INTERVAL_SECONDS}}


@app.get("/")
async def index() -> FileResponse:
    # The portal embeds this page at /access-request/ (same host); no other
    # site may frame it, so a click on "Request access" cannot be hijacked.
    return FileResponse(HERE / "static" / "index.html", headers={
        "Content-Security-Policy": "frame-ancestors 'self'",
        "X-Frame-Options": "SAMEORIGIN",
    })


@app.get("/api/me")
async def me(x_auth_request_access_token: str = Header(default="")) -> dict[str, Any]:
    return {"user": _requester(x_auth_request_access_token), "om_ui": OM_UI_URL,
            "default_days": DEFAULT_ACCESS_DAYS, "max_days": MAX_ACCESS_DAYS}


@app.get("/api/data-products")
async def data_products(x_auth_request_access_token: str = Header(default="")) -> list[dict[str, Any]]:
    _requester(x_auth_request_access_token)
    tables = await openmetadata.data_product_tables()
    data = await openmetadata.get("/dataProducts", limit=1000, fields="owners,domains,experts")
    out = []
    for dp in data.get("data", []):
        out.append({
            "fqn": dp["fullyQualifiedName"],
            "name": dp.get("displayName") or dp["name"],
            "description": (dp.get("description") or "").strip(),
            "domains": [d.get("displayName") or d.get("name") for d in dp.get("domains") or []],
            "owners": [o.get("displayName") or o.get("name") for o in dp.get("owners") or []],
            "tables": tables.get(dp["fullyQualifiedName"], []),
            "url": f"{OM_UI_URL}/dataProduct/{dp['fullyQualifiedName']}",
        })
    return out


def _summary(t: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_about(t.get("about")) or ("", "")
    return {
        "task": t.get("taskId"),
        "status": t.get("status"),
        "about_type": parsed[0],
        "about": parsed[1],
        "role": role_for_about(t.get("about")),
        "created_at": t.get("createdAt"),
        "approved_by": _name(t.get("approvedBy")),
        "expires_at": (t.get("payload") or {}).get("expirationDate"),
        "reason": (t.get("payload") or {}).get("reason"),
        "comment": (t.get("resolution") or {}).get("comment"),
    }


@app.get("/api/requests")
async def my_requests(x_auth_request_access_token: str = Header(default="")) -> list[dict[str, Any]]:
    user = _requester(x_auth_request_access_token)
    return [_summary(t) for t in await openmetadata.list_requests_of(user)]


class NewRequest(BaseModel):
    data_product: str | None = Field(None, description="Data product FQN")
    table: str | None = Field(None, description="Trino table FQN: trino.<catalog>.<schema>.<table>")
    purpose: str = Field(..., min_length=3, max_length=200)
    reason: str = Field(..., min_length=10, max_length=1500)
    days: int = Field(DEFAULT_ACCESS_DAYS, ge=1)


@app.post("/api/requests", status_code=201)
async def create_request(body: NewRequest, x_auth_request_access_token: str = Header(default="")) -> dict[str, Any]:
    user = _requester(x_auth_request_access_token)
    if bool(body.data_product) == bool(body.table):
        raise HTTPException(status_code=400, detail="Give either data_product or table")
    about = (f"<#E::dataProduct::{body.data_product}>" if body.data_product
             else f"<#E::table::{body.table}>")
    if not role_for_about(about):
        raise HTTPException(status_code=400, detail=f"Access to {about} cannot be granted on this platform")
    days = min(body.days, MAX_ACCESS_DAYS)
    expires_ms = int((time.time() + days * 86400) * 1000)
    reason = f"Purpose: {body.purpose.strip()}\n\n{body.reason.strip()}"
    task = await openmetadata.create_request(requester=user, about=about, reason=reason, expires_ms=expires_ms)
    LOG.info("%s filed by %s about %s", task.get("taskId"), user, about)
    return _summary(task)


@app.post("/webhooks/om", status_code=202)
async def webhook(request: Request, x_om_signature: str = Header(default="")) -> dict[str, str]:
    """OpenMetadata event subscription. The body is only a wake-up call."""
    body = await request.body()
    if not verify_signature(OM_WEBHOOK_SECRET, body, x_om_signature):
        raise HTTPException(status_code=401, detail="Invalid X-OM-Signature")
    _wake.set()
    return {"status": "reconcile scheduled"}
