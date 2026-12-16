#!/usr/bin/env python3
"""Create (or update) the OpenMetadata bot of om-access-bridge, with least privilege.

Needs a token of an OpenMetadata *admin* (bots cannot create bots). The bot
gets role AccessBridgeBotRole, which allows only what the bridge does:

  - impersonate a user, to file a request as that user (the request itself is
    then authorised as that user);
  - read data products, their tables, domains, teams and tasks;
  - install its governance workflow;
  - resolve tasks on which it is a reviewer (the bridge adds itself as
    reviewer when it files a request).

Plus OpenMetadata's DefaultBotPolicy (a bot cannot create bots).

    OM_URL=https://openmetadata.uwv-platform.local:8443 OM_ADMIN_TOKEN=... \\
      python3 setup-bot.py --token-file /path/to/bot.jwt

Then put the token in Secret om-access-bridge-secret, key OM_BOT_TOKEN, and
restart the bridge.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

BOT = "accessbridgebot"
POLICY = "AccessBridgeBotPolicy"
ROLE = "AccessBridgeBotRole"

RULES = [
    {"name": "AccessBridge-Impersonate", "effect": "allow", "operations": ["Impersonate"], "resources": ["All"],
     "description": "File access requests on behalf of the signed-in user."},
    {"name": "AccessBridge-Read", "effect": "allow", "operations": ["ViewAll"],
     "resources": ["dataProduct", "domain", "table", "team", "task", "workflowDefinition"],
     "description": "Read data products, their tables and the access-request tasks."},
    {"name": "AccessBridge-Workflow", "effect": "allow", "operations": ["Create", "EditAll"],
     "resources": ["workflowDefinition"],
     "description": "Install DataAccessRequestTaskWorkflow."},
    {"name": "AccessBridge-ResolveReviewedTasks", "effect": "allow", "operations": ["ResolveTask"],
     "resources": ["task"], "condition": "isTaskReviewer()",
     "description": "Move requests it reviews to Granted, Revoked or Expired."},
]


class OM:
    def __init__(self, url: str, token: str, insecure: bool) -> None:
        self.base = url.rstrip("/") + "/api/v1"
        self.token = token
        self.ctx = ssl._create_unverified_context() if insecure else None

    def call(self, method: str, path: str, body=None, ok404: bool = False):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=30) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            if ok404 and e.code == 404:
                return None
            sys.exit(f"{method} {path}: HTTP {e.code} {e.read()[:400].decode(errors='replace')}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--token-file", required=True, help="where to write the bot's JWT (mode 600)")
    ap.add_argument("--email-domain", default="uwv-platform.local")
    ap.add_argument("--insecure", action="store_true", help="skip TLS verification (self-signed CA)")
    args = ap.parse_args()
    om = OM(os.environ["OM_URL"], os.environ["OM_ADMIN_TOKEN"], args.insecure)

    me = om.call("GET", "/users/loggedInUser")
    if not me.get("isAdmin"):
        sys.exit(f"{me.get('name')} is not an OpenMetadata admin")

    policy = om.call("PUT", "/policies", {
        "name": POLICY, "displayName": "Access bridge bot",
        "description": "Least privilege of om-access-bridge (ADR-0012).", "rules": RULES})
    default_bot = om.call("GET", "/policies/name/DefaultBotPolicy")
    role = om.call("PUT", "/roles", {
        "name": ROLE, "displayName": "Access bridge bot",
        "description": "Role of the om-access-bridge bot (ADR-0012).",
        "policies": [policy["fullyQualifiedName"], default_bot["fullyQualifiedName"]]})
    print(f"policy {policy['name']} and role {role['name']} ready")

    user = om.call("PUT", "/users", {
        "name": BOT, "email": f"{BOT}@{args.email_domain}", "isBot": True, "botName": BOT,
        "displayName": "Access bridge", "roles": [role["id"]],
        "description": "om-access-bridge: files Data Access Requests for users and carries out grants.",
        "authenticationMechanism": {"authType": "JWT", "config": {"JWTTokenExpiry": "Unlimited"}}})
    om.call("PUT", "/bots", {
        "name": BOT, "botUser": BOT, "displayName": "Access bridge", "allowImpersonation": True,
        "description": "om-access-bridge (ADR-0012)."})
    mech = om.call("GET", f"/users/auth-mechanism/{user['id']}")
    token = (mech.get("config") or {}).get("JWTToken")
    if not token:
        sys.exit("OpenMetadata returned no JWT for the bot")
    fd = os.open(args.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    print(f"bot {BOT} ready; token written to {args.token_file}")


if __name__ == "__main__":
    main()
