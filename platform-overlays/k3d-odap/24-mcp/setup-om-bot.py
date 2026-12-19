#!/usr/bin/env python3
"""Create (or update) the read-only OpenMetadata bot of the platform MCP server.

Needs a token of an OpenMetadata *admin* (bots cannot create bots; README,
"OpenMetadata bot"). The bot `mcpcatalogbot` gets role McpCatalogReaderRole:

- allow ViewAll on everything (catalog metadata is visible to every platform
  user in OpenMetadata anyway);
- deny every operation that is not a view, computed from OpenMetadata's own
  operation list, so no team policy (Organization lets members claim unowned
  assets) or later role can let it change the catalog;
- deny the views that show data rather than metadata: sample rows, failed-row
  samples of tests, column profiles (min/max values), query logs. Those were
  collected with the ingestion's rights; the MCP server reads data only in
  Trino, as the person, under their policies.

    OM_URL=https://openmetadata.eu-sovereigndataplatform.com \\
    OM_ADMIN_TOKEN_FILE=/path/admin.jwt python3 setup-om-bot.py --token-file /path/bot.jwt

Then store the token and restart the server:

    OM_TOKEN_FILE=/path/bot.jwt ./setup-secrets.sh
    kubectl -n odap-platform rollout restart deploy/platform-mcp
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from urllib.parse import quote

BOT = "mcpcatalogbot"
POLICY = "McpCatalogReaderPolicy"
ROLE = "McpCatalogReaderRole"
CHECK_TABLE = "trino.gold.dfu_opensource_usage_gold.mart_oss_country_quarter"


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
            with urllib.request.urlopen(req, timeout=60, context=self.ctx) as r:
                raw = r.read().decode()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if e.code == 404 and ok404:
                return None
            sys.exit(f"{method} {path} -> HTTP {e.code}: {e.read().decode()[:400]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--token-file", required=True, help="where to write the bot's JWT (mode 600)")
    ap.add_argument("--email-domain", default="odap.local")
    ap.add_argument("--insecure", action="store_true", help="do not verify OpenMetadata's TLS certificate")
    args = ap.parse_args()
    admin_token = open(os.environ["OM_ADMIN_TOKEN_FILE"]).read().strip()
    om = OM(os.environ["OM_URL"], admin_token, args.insecure)

    resources = om.call("GET", "/policies/resources")
    resources = resources.get("data", resources) if isinstance(resources, dict) else resources
    operations = sorted({op for r in resources for op in r.get("operations") or []})
    data_views = {"ViewSampleData", "ViewTestCaseFailedRowsSample", "ViewDataProfile", "ViewQueries", "ViewScim",
                  "ViewProfilerGlobalConfiguration"}
    # "All" is the umbrella operation (it includes the views): never deny it.
    deny = [op for op in operations if op != "All" and (not op.startswith("View") or op in data_views)]
    print(f"{len(operations)} operations known; denying {len(deny)} (all changes and the data views)")

    policy = om.call("PUT", "/policies", {
        "name": POLICY, "displayName": "MCP catalog reader",
        "description": "Platform MCP server (FS ADR-0015): read the whole catalog, change nothing.",
        "rules": [
            {"name": "McpCatalogReader-ViewAll", "effect": "allow", "operations": ["ViewAll"], "resources": ["All"],
             "description": "Read all catalog metadata."},
            {"name": "McpCatalogReader-DenyEverythingElse", "effect": "deny", "operations": deny, "resources": ["All"],
             "description": "Every change, and every view of data (samples, profiles, queries), whatever other policy applies."},
        ]})
    role = om.call("PUT", "/roles", {
        "name": ROLE, "displayName": "MCP catalog reader",
        "description": "Role of the platform MCP server's bot (FS ADR-0015).",
        "policies": [policy["fullyQualifiedName"]]})
    user = om.call("PUT", "/users", {
        "name": BOT, "email": f"{BOT}@{args.email_domain}", "displayName": "Platform MCP server (read-only)",
        "description": "Read-only catalog identity of the platform MCP server (FS platform-overlays/k3d-odap/24-mcp).",
        "isBot": True, "botName": BOT, "roles": [role["id"]],
        "authenticationMechanism": {"authType": "JWT", "config": {"JWTTokenExpiry": "Unlimited"}}})
    om.call("PUT", "/bots", {
        "name": BOT, "botUser": BOT, "displayName": "Platform MCP server (read-only)",
        "description": "Catalog reads of the platform MCP server (FS ADR-0015)."})
    mech = om.call("GET", f"/users/auth-mechanism/{user['id']}")
    token = (mech.get("config") or {}).get("JWTToken")
    if not token:
        sys.exit("OpenMetadata returned no JWT for the bot")
    fd = os.open(args.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)

    # Check with the bot's own token, without changing anything: it may view, nothing else.
    bot = OM(os.environ["OM_URL"], token, args.insecure)
    perms = bot.call("GET", f"/permissions/table/name/{quote(CHECK_TABLE, safe='')}", ok404=True)
    if perms:
        allowed = sorted(p["operation"] for p in perms.get("permissions", []) if p.get("access") == "allow")
        bad = [op for op in allowed if not op.startswith("View") or op in data_views]
        print(f"bot may on {CHECK_TABLE}: {', '.join(allowed) or 'nothing'}")
        if bad:
            sys.exit(f"bot has rights it must not have: {bad}")
        if "ViewBasic" not in allowed:
            sys.exit("bot cannot view the catalog: check the policies")
    print(f"bot {BOT} ready (role {ROLE}); token written to {args.token_file}")


if __name__ == "__main__":
    main()
