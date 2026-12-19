#!/usr/bin/env python3
"""Get an access token for the MCP server the way an AI assistant does, and check the OAuth setup.

1. Dynamic client registration (anonymous, like Claude or VS Code), scope mcp.
2. PKCE is enforced: an authorization request without S256 PKCE is refused.
3. Browser sign-in at Keycloak (Playwright), consent screen accepted.
4. Code exchange with the PKCE verifier; the token must carry the MCP audience.
5. The registered client is deleted again (unless --keep-client).

    python3 oauth_token.py /path/token.jwt                       # as demo/demo
    python3 oauth_token.py /path/token.jwt --user=jane --password-file=/path/pw
    python3 oauth_token.py /path/token.jwt --local-ingress=127.0.0.1:8443   # bypass the edge

Writes the access token (mode 600) and prints only non-secret claims. Needs
Playwright with Chromium (`pip install playwright && playwright install chromium`).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import secrets
import ssl
import sys
import urllib.parse

from playwright.sync_api import sync_playwright

KEYCLOAK = "keycloak.eu-sovereigndataplatform.com"
REALM = "odap"
RESOURCE = "https://platform.eu-sovereigndataplatform.com/mcp"
REDIRECT = "http://127.0.0.1:48123/callback"


class Http:
    def __init__(self, local_ingress: str | None) -> None:
        self.local = local_ingress
        # The local ingress serves the platform's own certificate; the public edge a public one.
        self.ctx = ssl._create_unverified_context() if local_ingress else ssl.create_default_context()

    def __call__(self, method: str, path: str, body=None, headers=None, form=None):
        host, port = (self.local.split(":")[0], int(self.local.split(":")[1])) if self.local else (KEYCLOAK, 443)
        conn = http.client.HTTPSConnection(host, port, context=self.ctx, timeout=30)
        h = {"Host": KEYCLOAK, **(headers or {})}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read().decode()
        return r.status, (json.loads(raw) if raw and raw[0] in "{[" else raw), dict(r.getheaders())


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("token_file")
    ap.add_argument("--user", default="demo")
    ap.add_argument("--password-file", help="file with the password (default: demo)")
    ap.add_argument("--local-ingress", help="host:port of the cluster ingress, to bypass the edge")
    ap.add_argument("--keep-client", action="store_true")
    ap.add_argument("--chrome", help="Chromium executable (default: Playwright's)")
    a = ap.parse_args()
    password = open(a.password_file).read().strip() if a.password_file else "demo"
    req = Http(a.local_ingress)
    base = f"/realms/{REALM}"

    st, client, _ = req("POST", f"{base}/clients-registrations/openid-connect", {
        "client_name": "MCP e2e test", "redirect_uris": [REDIRECT], "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none", "scope": "mcp"})
    assert st == 201, f"registration failed: {st} {client}"
    cid, rat = client["client_id"], client["registration_access_token"]
    reg_path = urllib.parse.urlparse(client["registration_client_uri"]).path
    print("registered client", cid)
    try:
        def auth_error(extra: dict) -> str:
            q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": REDIRECT,
                                        "scope": "openid mcp", "state": "x", **extra})
            st, _, headers = req("GET", f"{base}/protocol/openid-connect/auth?{q}")
            loc = urllib.parse.parse_qs(urllib.parse.urlparse(headers.get("Location", "")).query)
            return (loc.get("error") or [f"HTTP {st}, no error"])[0]

        assert auth_error({}) == "invalid_request", "authorization without PKCE was not refused"
        assert auth_error({"code_challenge": "x" * 43, "code_challenge_method": "plain"}) == "invalid_request", \
            "plain PKCE was not refused"
        print("PKCE enforced: requests without S256 are refused")

        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(16)
        q = urllib.parse.urlencode({
            "response_type": "code", "client_id": cid, "redirect_uri": REDIRECT, "scope": "openid mcp", "state": state,
            "code_challenge": b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
            "resource": RESOURCE})
        captured: dict[str, str] = {}
        with sync_playwright() as p:
            args = ([f"--host-resolver-rules=MAP *.eu-sovereigndataplatform.com {a.local_ingress}",
                     "--ignore-certificate-errors"] if a.local_ingress else [])
            browser = p.chromium.launch(executable_path=a.chrome, args=args)
            page = browser.new_page()
            # The redirect goes to a port nobody listens on: read the code from the request itself.
            page.on("request", lambda r: captured.setdefault("url", r.url) if r.url.startswith(REDIRECT) else None)
            page.goto(f"https://{KEYCLOAK}{base}/protocol/openid-connect/auth?{q}")
            page.fill("#username", a.user)
            page.fill("#password", password)
            page.click("#kc-login")
            page.wait_for_load_state()
            if "url" not in captured and page.locator("[name=accept]").count():
                print("consent screen:", " ".join(page.inner_text("body").split())[:200])
                page.click("[name=accept]")
            for _ in range(60):
                if "url" in captured:
                    break
                page.wait_for_timeout(250)
            browser.close()
        assert "url" in captured, "no redirect with an authorization code (wrong password?)"
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(captured["url"]).query))
        assert params.get("state") == state, "state mismatch"
        st, tok, _ = req("POST", f"{base}/protocol/openid-connect/token", form={
            "grant_type": "authorization_code", "code": params["code"], "redirect_uri": REDIRECT,
            "client_id": cid, "code_verifier": verifier, "resource": RESOURCE})
        assert st == 200, f"token request failed: {st} {tok}"
        at = tok["access_token"]
        claims = json.loads(base64.urlsafe_b64decode(at.split(".")[1] + "=="))
        aud = claims.get("aud")
        assert RESOURCE in (aud if isinstance(aud, list) else [aud]), f"token lacks the MCP audience: {aud}"
        print("token:", {k: claims.get(k) for k in ("iss", "aud", "scope", "preferred_username", "exp")},
              "| refresh token:", "refresh_token" in tok, "| expires_in:", tok.get("expires_in"))
        fd = os.open(a.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(at)
    finally:
        if not a.keep_client:
            st, _, _ = req("DELETE", reg_path, headers={"Authorization": "Bearer " + rat})
            print("client deleted:", st)


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        sys.exit(f"FAIL: {e}")
