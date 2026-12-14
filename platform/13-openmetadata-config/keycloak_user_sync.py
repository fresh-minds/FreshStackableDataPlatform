"""Sync Keycloak realm-users → OpenMetadata Users.

OM 1.5 heeft geen SCIM-provisioner; nieuwe Keycloak-users verschijnen pas in
OM zodra ze inloggen. Dat breekt:
  - Owner-toewijzing aan users die nog niet zijn ingelogd.
  - DQ-Test-Suite reviewer-mailings.
  - Lineage-attributie aan "wie heeft die DAG getriggerd".

Dit script:
  1. Logt in op Keycloak admin-API met password-flow (kcadmin service-account
     uit Bitnami Keycloak chart).
  2. Lijst alle users in realm `uwv` (paginated).
  3. POSTet elke user naar OM /api/v1/users (idempotent — 409 = bestaat al).
  4. PATCH /users/{id} update voor display-name/email wijzigingen.

Wordt door een CronJob aangeroepen (dagelijks). Sla onbekende velden over.

Env-vars:
  OM_URL              http://openmetadata.uwv-meta.svc.cluster.local:8585
  OM_JWT_TOKEN        admin/bot JWT met user-create-recht
  KEYCLOAK_URL        http://keycloak.uwv-auth.svc.cluster.local
  KEYCLOAK_REALM      uwv (default)
  KEYCLOAK_CLIENT_ID  admin-cli (default — public client)
  KEYCLOAK_ADMIN_USER kcadmin (Bitnami chart default)
  KEYCLOAK_ADMIN_PW   <secret>
"""
from __future__ import annotations

import json
import os
import sys

import requests

OM_URL = os.environ.get(
    "OM_URL", "http://openmetadata.uwv-meta.svc.cluster.local:8585"
).rstrip("/")
OM_TOKEN = os.environ["OM_JWT_TOKEN"]

KC_URL = os.environ.get(
    "KEYCLOAK_URL", "http://keycloak.uwv-auth.svc.cluster.local"
).rstrip("/")
KC_REALM = os.environ.get("KEYCLOAK_REALM", "uwv")
KC_CLIENT = os.environ.get("KEYCLOAK_CLIENT_ID", "admin-cli")
KC_USER = os.environ["KEYCLOAK_ADMIN_USER"]
KC_PASS = os.environ["KEYCLOAK_ADMIN_PW"]

OM_HEADERS = {
    "Authorization": f"Bearer {OM_TOKEN}",
    "Content-Type": "application/json",
}

# Truststore voor zelf-ondertekende ingress-CA in dev.
CA_BUNDLE = os.environ.get("REQUESTS_CA_BUNDLE")


def log(msg: str) -> None:
    print(f"[kc-sync] {msg}", flush=True)


def get_kc_token() -> str:
    """Krijgt admin-token via password-flow op master-realm. Keycloak's
    admin-API draait altijd op master, niet op het uwv-realm."""
    r = requests.post(
        f"{KC_URL}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": KC_CLIENT,
            "username": KC_USER,
            "password": KC_PASS,
        },
        timeout=15,
        verify=CA_BUNDLE or True,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def list_kc_users(token: str) -> list[dict]:
    """Paginate over /admin/realms/<realm>/users."""
    out: list[dict] = []
    first = 0
    page = 100
    while True:
        r = requests.get(
            f"{KC_URL}/admin/realms/{KC_REALM}/users",
            headers={"Authorization": f"Bearer {token}"},
            params={"first": first, "max": page, "briefRepresentation": "true"},
            timeout=20,
            verify=CA_BUNDLE or True,
        )
        r.raise_for_status()
        batch = r.json()
        if not batch:
            break
        out.extend(batch)
        if len(batch) < page:
            break
        first += page
    return out


def list_kc_role_usernames(token: str, role_name: str) -> set[str]:
    """Return usernames carrying a specific Keycloak realm role."""
    r = requests.get(
        f"{KC_URL}/admin/realms/{KC_REALM}/roles/{role_name}/users",
        headers={"Authorization": f"Bearer {token}"},
        params={"max": 500},
        timeout=20,
        verify=CA_BUNDLE or True,
    )
    if r.status_code == 404:
        return set()
    r.raise_for_status()
    return {u.get("username") for u in r.json() if u.get("username")}


def ensure_om_readonly_role() -> str | None:
    """Ensure ReadOnlyPolicy (Deny mutations > Allow ViewAll) + ReadOnly role exist in OM."""
    policy_payload = {
        "name": "ReadOnlyPolicy",
        "displayName": "Read-Only Policy",
        "description": "Allows viewing all metadata and explicitly denies all mutations, triggers, and deployments.",
        "rules": [
            {
                "name": "ReadOnly-AllowViewAll",
                "effect": "allow",
                "resources": ["All"],
                "operations": ["ViewAll"],
            },
            {
                "name": "ReadOnly-DenyMutations",
                "effect": "deny",
                "resources": ["All"],
                "operations": ["Create", "Delete", "EditAll", "Trigger", "Deploy", "Kill"],
            },
        ],
    }
    rp = requests.put(
        f"{OM_URL}/api/v1/policies",
        headers=OM_HEADERS,
        data=json.dumps(policy_payload),
        timeout=15,
    )
    if rp.status_code not in (200, 201):
        log(f"  ! ensure ReadOnlyPolicy failed: {rp.status_code} {rp.text[:200]}")
        return None
    role_payload = {
        "name": "ReadOnly",
        "displayName": "Read-Only Reader",
        "description": "Platform reader role — can view everything, cannot modify or trigger anything.",
        "policies": ["ReadOnlyPolicy"],
    }
    rr = requests.put(
        f"{OM_URL}/api/v1/roles",
        headers=OM_HEADERS,
        data=json.dumps(role_payload),
        timeout=15,
    )
    if rr.status_code not in (200, 201):
        log(f"  ! ensure ReadOnly role failed: {rr.status_code} {rr.text[:200]}")
        return None
    return rr.json().get("id")


def upsert_om_user(
    user: dict,
    readonly_usernames: set[str] | None = None,
    readonly_role_id: str | None = None,
) -> None:
    username = user.get("username")
    if not username:
        return
    email = user.get("email") or f"{username}@uwv-platform.local"
    display = (
        " ".join(filter(None, [user.get("firstName"), user.get("lastName")]))
        or username
    )
    is_readonly = bool(readonly_role_id) and (
        username == "demo" or username in (readonly_usernames or set())
    )

    body: dict = {
        "name": username,
        "displayName": display,
        "email": email,
        "isBot": False,
        "isAdmin": False,
    }
    if is_readonly and readonly_role_id:
        body["roles"] = [readonly_role_id]
    r = requests.post(
        f"{OM_URL}/api/v1/users",
        headers=OM_HEADERS,
        data=json.dumps(body),
        timeout=15,
    )
    if r.status_code in (200, 201):
        log(f"  + {username}" + (" [ReadOnly]" if is_readonly else ""))
        return
    if r.status_code in (409, 422):
        # Bestaat al — check of email/displayName/roles moeten worden bijgewerkt.
        rr = requests.get(
            f"{OM_URL}/api/v1/users/name/{username}?fields=roles",
            headers=OM_HEADERS,
            timeout=10,
        )
        if rr.status_code != 200:
            return
        existing = rr.json()
        existing_role_ids = [role["id"] for role in (existing.get("roles") or []) if role.get("id")]
        needs_readonly_role = is_readonly and readonly_role_id not in existing_role_ids
        if (
            existing.get("displayName") == display
            and existing.get("email") == email
            and not needs_readonly_role
        ):
            log(f"  = {username}")
            return
        # JSON-Patch update — alleen de gewijzigde velden vervangen.
        ops = []
        if existing.get("displayName") != display:
            ops.append(
                {
                    "op": "replace" if existing.get("displayName") else "add",
                    "path": "/displayName",
                    "value": display,
                }
            )
        if existing.get("email") != email:
            ops.append(
                {
                    "op": "replace" if existing.get("email") else "add",
                    "path": "/email",
                    "value": email,
                }
            )
        if needs_readonly_role and readonly_role_id:
            ops.append(
                {
                    "op": "replace" if existing_role_ids else "add",
                    "path": "/roles",
                    "value": [{"id": readonly_role_id, "type": "role"}],
                }
            )
        if not ops:
            log(f"  = {username}")
            return
        upd = requests.patch(
            f"{OM_URL}/api/v1/users/{existing['id']}",
            headers={
                **OM_HEADERS,
                "Content-Type": "application/json-patch+json",
            },
            data=json.dumps(ops),
            timeout=15,
        )
        if upd.status_code in (200, 201):
            log(f"  ~ {username} (geupdate)")
        else:
            log(
                f"  ! update {username} status={upd.status_code} "
                f"body={upd.text[:150]}"
            )
        return
    log(f"  ! {username} status={r.status_code} body={r.text[:200]}")


def main() -> int:
    log(f"Sync Keycloak realm={KC_REALM} → OM {OM_URL}")
    token = get_kc_token()
    users = list_kc_users(token)
    readonly_usernames = list_kc_role_usernames(token, "platform_reader")
    readonly_role_id = ensure_om_readonly_role()
    log(f"  Keycloak users in {KC_REALM}: {len(users)} (platform_reader: {len(readonly_usernames)})")
    for u in users:
        upsert_om_user(u, readonly_usernames=readonly_usernames, readonly_role_id=readonly_role_id)
    log("Sync voltooid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
