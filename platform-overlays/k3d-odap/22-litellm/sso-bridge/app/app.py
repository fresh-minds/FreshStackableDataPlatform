"""LiteLLM SSO bridge: a Keycloak session in the portal makes a LiteLLM UI session.

LiteLLM's own OIDC login is free for at most 5 users (more needs an
Enterprise license). Everyone who reaches litellm.eu-sovereigndataplatform.com
has already signed in with Keycloak: the front door gates the domain with the
portal's oauth2-proxy, whose `_portal` cookie is scoped to the parent domain
and so arrives here too.

The ingress sends only the UI entry points here (`/ui`, `/ui/`, `/ui/login`,
`/ui/login/`, `/sso/key/generate`, `/fallback/login`); the API and the rest
of the UI go straight to LiteLLM, which checks its own keys.

On an entry point:
  1. Ask the portal oauth2-proxy who the `_portal` cookie belongs to
     (/oauth2/userinfo). We never trust a forwarded identity header.
  2. If the browser's LiteLLM `token` cookie (a JWT signed with the master
     key) belongs to that user and its UI key still works, serve the page.
  3. Otherwise make sure a LiteLLM internal user exists for the Keycloak
     user (role from Keycloak roles), log in through LiteLLM's /v2/login with
     a password derived from BRIDGE_SECRET, set the `token` cookie the UI
     expects and redirect to the UI.

No portal session (e.g. the .local hostname, which has its own
oauth2-proxy) → fall through to LiteLLM's normal pages.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import FastAPI, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse

log = logging.getLogger("litellm-sso-bridge")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

LITELLM_URL = os.environ.get("LITELLM_URL", "http://litellm.odap-platform.svc.cluster.local:4000")
PORTAL_USERINFO_URL = os.environ.get(
    "PORTAL_USERINFO_URL", "http://portal.odap-platform.svc.cluster.local/oauth2/userinfo"
)
PORTAL_COOKIE_PREFIX = os.environ.get("PORTAL_COOKIE_PREFIX", "_portal")
MASTER_KEY = os.environ["LITELLM_MASTER_KEY"]
BRIDGE_SECRET = os.environ["BRIDGE_SECRET"].encode()
# Keycloak realm roles that make someone a LiteLLM proxy admin.
ADMIN_ROLES = {r.strip() for r in os.environ.get("ADMIN_ROLES", "platform_admin").split(",") if r.strip()}
DEFAULT_ROLE = os.environ.get("DEFAULT_USER_ROLE", "internal_user")

UI_HOME = "/ui/"
ADMIN_HEADERS = {"authorization": f"Bearer {MASTER_KEY}", "content-type": "application/json"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
client = httpx.AsyncClient(timeout=20.0, follow_redirects=False)

HOP_HEADERS = {
    "connection", "keep-alive", "transfer-encoding", "content-encoding",
    "content-length", "upgrade", "te", "trailer", "proxy-authenticate",
}


def derived_password(email: str) -> str:
    return hmac.new(BRIDGE_SECRET, email.encode(), hashlib.sha256).hexdigest()


def portal_cookies(cookie_header: str) -> str:
    parts = [c.strip() for c in cookie_header.split(";")]
    return "; ".join(p for p in parts if p.split("=", 1)[0].startswith(PORTAL_COOKIE_PREFIX))


async def portal_identity(request: Request) -> dict | None:
    cookies = portal_cookies(request.headers.get("cookie", ""))
    if not cookies:
        return None
    r = await client.get(PORTAL_USERINFO_URL, headers={"cookie": cookies, "accept": "application/json"})
    if r.status_code != 200:
        return None
    info = r.json()
    email = (info.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return None
    groups = set(info.get("groups") or [])
    role = "proxy_admin" if groups & ADMIN_ROLES else DEFAULT_ROLE
    return {"email": email, "role": role}


async def current_ui_user(request: Request) -> str | None:
    """Email of the browser's LiteLLM UI session, if it is still usable."""
    token = request.cookies.get("token")
    if not token:
        return None
    try:
        claims = jwt.decode(token, MASTER_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    email = (claims.get("user_email") or "").lower()
    key = claims.get("key")
    if not email or not key:
        return None
    # The UI key expires (LITELLM_UI_SESSION_DURATION, 24h by default).
    r = await client.get(f"{LITELLM_URL}/key/info", headers={"authorization": f"Bearer {key}"})
    return email if r.status_code == 200 else None


async def ensure_user(identity: dict, password: str, reset: bool) -> None:
    email, role = identity["email"], identity["role"]
    r = await client.get(f"{LITELLM_URL}/user/info", params={"user_id": email}, headers=ADMIN_HEADERS)
    exists = r.status_code == 200 and (r.json().get("user_info") or {}).get("user_id") == email
    if not exists:
        r = await client.post(
            f"{LITELLM_URL}/user/new",
            headers=ADMIN_HEADERS,
            json={"user_id": email, "user_email": email, "user_role": role, "auto_create_key": False},
        )
        r.raise_for_status()
        log.info("created LiteLLM user %s (%s)", email, role)
        # /user/new does not store a usable login password; /user/update does.
        r = await client.post(f"{LITELLM_URL}/user/update", headers=ADMIN_HEADERS,
                              json={"user_id": email, "password": password})
        r.raise_for_status()
        return
    current_role = (r.json().get("user_info") or {}).get("user_role")
    body: dict = {"user_id": email}
    if current_role != role:
        body["user_role"] = role
    if reset:
        body["password"] = password
    if len(body) > 1:
        r = await client.post(f"{LITELLM_URL}/user/update", headers=ADMIN_HEADERS, json=body)
        r.raise_for_status()
        log.info("updated LiteLLM user %s: %s", email, ", ".join(k for k in body if k != "user_id"))


async def login(identity: dict) -> str | None:
    email = identity["email"]
    password = derived_password(email)

    async def v2_login() -> httpx.Response:
        return await client.post(f"{LITELLM_URL}/v2/login", json={"username": email, "password": password})

    await ensure_user(identity, password, reset=False)
    r = await v2_login()
    if r.status_code != 200:
        # Password changed in LiteLLM, or the user predates the bridge.
        log.warning("login for %s failed (%s); resetting to the derived password", email, r.status_code)
        await ensure_user(identity, password, reset=True)
        r = await v2_login()
    if r.status_code != 200:
        log.error("login failed for %s: %s %s", email, r.status_code, r.text[:300])
        return None
    return r.json().get("token")


def safe_return_path(request: Request) -> str:
    for key in ("redirect_to", "return_to"):
        target = request.query_params.get(key)
        if not target:
            continue
        parts = urlsplit(target)
        # Same-origin only: a path, or a full URL on this host.
        if parts.netloc and parts.netloc != request.headers.get("host"):
            continue
        path = parts.path or "/"
        if path.startswith("/") and not path.startswith("//") and not path.startswith("/ui/login"):
            return path + (f"?{parts.query}" if parts.query else "")
    return UI_HOME


def upstream_headers(request: Request) -> dict:
    """Browser headers for an upstream call. Keep the public Host so the app
    builds public URLs (redirects, links) rather than in-cluster ones."""
    headers = {k: v for k, v in request.headers.items() if k.lower() != "accept-encoding"}
    headers.setdefault("x-forwarded-proto", "https")
    return headers


def copy_response_headers(r: httpx.Response, out: Response) -> None:
    for k, v in r.headers.multi_items():
        if k.lower() in HOP_HEADERS:
            continue
        if k.lower() == "location" and v.startswith(LITELLM_URL):
            v = v[len(LITELLM_URL):] or "/"  # never leak the in-cluster URL
        out.headers.append(k, v)


async def proxy_page(request: Request) -> Response:
    headers = upstream_headers(request)
    r = await client.get(f"{LITELLM_URL}{request.url.path}", params=request.query_params, headers=headers)
    out = Response(content=r.content, status_code=r.status_code)
    copy_response_headers(r, out)
    return out


@app.head("/ui")
@app.head("/ui/")
@app.head("/ui/login")
@app.head("/ui/login/")
@app.head("/sso/key/generate")
@app.head("/fallback/login")
async def head(request: Request) -> Response:
    # Reachability checks (the UI sends HEAD requests): no sign-in, just pass through.
    headers = upstream_headers(request)
    upstream = LITELLM_URL
    r = await client.head(f"{upstream}{request.url.path}", params=request.query_params, headers=headers)
    out = Response(status_code=r.status_code)
    copy_response_headers(r, out)
    return out


@app.get("/healthz")
async def healthz() -> PlainTextResponse:
    return PlainTextResponse("ok")


@app.get("/ui")
@app.get("/ui/")
@app.get("/ui/login")
@app.get("/ui/login/")
@app.get("/sso/key/generate")
@app.get("/fallback/login")
async def entry(request: Request) -> Response:
    path = request.url.path
    try:
        identity = await portal_identity(request)
    except httpx.HTTPError as e:
        log.error("portal userinfo unreachable: %s", e)
        identity = None
    if identity is None:
        return await proxy_page(request)

    if await current_ui_user(request) == identity["email"]:
        if path in ("/ui", "/ui/"):
            return await proxy_page(request)
        return RedirectResponse(safe_return_path(request), status_code=302)

    try:
        token = await login(identity)
    except httpx.HTTPError as e:
        log.error("LiteLLM user provisioning failed for %s: %s", identity["email"], e)
        token = None
    if token is None:
        return PlainTextResponse("LiteLLM single sign-on failed. Please contact the platform team.", status_code=502)

    log.info("signed %s into LiteLLM as %s", identity["email"], identity["role"])
    target = UI_HOME if path in ("/ui", "/ui/") else safe_return_path(request)
    resp = RedirectResponse(target, status_code=302)
    resp.headers["cache-control"] = "no-store"
    # Read by the UI's JavaScript, so not HttpOnly (same as LiteLLM's own login).
    resp.set_cookie("token", token, path="/", secure=True, samesite="lax")
    return resp
