"""nao SSO bridge: a Keycloak session in the portal makes a nao session.

nao OSS has only email/password login (its OIDC login needs an Enterprise
license). Everyone who reaches nao.eu-sovereigndataplatform.com has already
signed in with Keycloak: the front door gates the domain with the portal's
oauth2-proxy, whose `_portal` cookie is scoped to the parent domain and so
arrives here too.

The ingress sends only `/` and `/login` (plus a few blocked auth paths) here;
everything else goes straight to nao, which enforces its own session.

On `/` and `/login`:
  1. Ask the portal oauth2-proxy who the `_portal` cookie belongs to
     (/oauth2/userinfo). We never trust a forwarded identity header.
  2. Ask nao whose session the browser holds (/api/auth/get-session).
  3. Same person → serve nao's page. Otherwise sign the Keycloak user into
     nao server-side with a password derived from BRIDGE_SECRET (HMAC of the
     email), creating the account on first visit and adding it to the
     default organization + project, then redirect back with nao's
     Set-Cookie. Public sign-up stays disabled in nao.

No portal session (e.g. the .local hostname, which has its own
oauth2-proxy) → fall through to nao's normal login page.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import uuid
from urllib.parse import urlsplit

import httpx
import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

log = logging.getLogger("nao-sso-bridge")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

NAO_URL = os.environ.get("NAO_URL", "http://nao.odap-platform.svc.cluster.local")
NAO_PUBLIC_ORIGIN = os.environ["NAO_PUBLIC_ORIGIN"]  # must equal nao's BETTER_AUTH_URL
PORTAL_USERINFO_URL = os.environ.get(
    "PORTAL_USERINFO_URL", "http://portal.odap-platform.svc.cluster.local/oauth2/userinfo"
)
PORTAL_COOKIE_PREFIX = os.environ.get("PORTAL_COOKIE_PREFIX", "_portal")
BRIDGE_SECRET = os.environ["BRIDGE_SECRET"].encode()
DB_URI = os.environ["DB_URI"]
DEFAULT_ROLE = os.environ.get("DEFAULT_USER_ROLE", "user")
PROJECT_PATH = os.environ.get("NAO_DEFAULT_PROJECT_PATH", "/app/context")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
client = httpx.AsyncClient(timeout=15.0, follow_redirects=False)

# Response headers we must not copy from nao when re-serving its page.
HOP_HEADERS = {
    "connection", "keep-alive", "transfer-encoding", "content-encoding",
    "content-length", "upgrade", "te", "trailer", "proxy-authenticate",
}


def derived_password(email: str) -> str:
    return hmac.new(BRIDGE_SECRET, email.encode(), hashlib.sha256).hexdigest()


def scrypt_hash(password: str) -> str:
    """Same format as @better-auth/utils/password: hex salt (used as text) : hex key."""
    salt = secrets.token_hex(16)
    key = hashlib.scrypt(
        password.encode(), salt=salt.encode(), n=16384, r=16, p=1, dklen=64,
        maxmem=128 * 16384 * 16 * 2,
    )
    return f"{salt}:{key.hex()}"


def portal_cookies(cookie_header: str) -> str:
    """Only the portal's own cookies go to the portal's oauth2-proxy."""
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
    return {"email": email, "name": info.get("preferredUsername") or info.get("user") or email}


async def nao_session_email(request: Request) -> str | None:
    cookie = request.headers.get("cookie", "")
    if not cookie:
        return None
    r = await client.get(f"{NAO_URL}/api/auth/get-session", headers={"cookie": cookie})
    if r.status_code != 200:
        return None
    data = r.json() or {}
    return ((data.get("user") or {}).get("email") or "").lower() or None


async def nao_auth_post(path: str, body: dict, request: Request) -> httpx.Response:
    # better-auth checks Origin against BETTER_AUTH_URL on POSTs. Pass the
    # browser's user agent and address so nao's session list shows them.
    headers = {"origin": NAO_PUBLIC_ORIGIN, "content-type": "application/json"}
    for h in ("user-agent", "x-forwarded-for", "x-real-ip"):
        if h in request.headers:
            headers[h] = request.headers[h]
    return await client.post(f"{NAO_URL}/api/auth/{path}", json=body, headers=headers)


def db_provision(email: str, name: str, password: str | None) -> None:
    """Make sure the nao user exists, is a member of the default org + project
    and (when `password` is given) has a credential with that password.

    Users are created here rather than through nao's sign-up endpoint, so
    public sign-up stays disabled in nao.
    """
    with psycopg.connect(DB_URI, autocommit=False) as conn, conn.cursor() as cur:
        cur.execute('SELECT id FROM "user" WHERE lower(email) = %s', (email,))
        row = cur.fetchone()
        if row:
            user_id = row[0]
        else:
            user_id = uuid.uuid4().hex
            cur.execute(
                'INSERT INTO "user" (id, name, email, email_verified, created_at, updated_at) '
                "VALUES (%s, %s, %s, true, now(), now())",
                (user_id, name, email),
            )
            log.info("created nao account for %s", email)

        if password is not None:
            new_hash = scrypt_hash(password)
            cur.execute(
                "UPDATE account SET password = %s, updated_at = now() "
                "WHERE user_id = %s AND provider_id = 'credential'",
                (new_hash, user_id),
            )
            if cur.rowcount == 0:
                cur.execute(
                    "INSERT INTO account (id, account_id, provider_id, user_id, password, created_at, updated_at) "
                    "VALUES (%s, %s, 'credential', %s, %s, now(), now())",
                    (uuid.uuid4().hex, user_id, user_id, new_hash),
                )

        cur.execute("SELECT id FROM organization ORDER BY created_at LIMIT 1")
        org = cur.fetchone()
        if org:
            cur.execute(
                "INSERT INTO org_member (org_id, user_id, role) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                (org[0], user_id, DEFAULT_ROLE),
            )
        cur.execute(
            "SELECT id FROM project WHERE path = %s UNION ALL "
            "(SELECT id FROM project ORDER BY created_at LIMIT 1) LIMIT 1",
            (PROJECT_PATH,),
        )
        project = cur.fetchone()
        if project:
            cur.execute(
                "INSERT INTO project_member (project_id, user_id, role) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                (project[0], user_id, DEFAULT_ROLE),
            )
        conn.commit()


async def sign_in(identity: dict, request: Request) -> httpx.Response | None:
    email, password = identity["email"], derived_password(identity["email"])
    body = {"email": email, "password": password, "rememberMe": True}

    r = await nao_auth_post("sign-in/email", body, request)
    if r.status_code != 200:
        # New user, or the password no longer matches (an admin reset it in
        # nao): (re)provision with the derived password and try again.
        db_provision(email, identity["name"], password)
        r = await nao_auth_post("sign-in/email", body, request)
        if r.status_code != 200:
            log.error("sign-in failed for %s: %s %s", email, r.status_code, r.text[:300])
            return None
    else:
        db_provision(email, identity["name"], None)
    return r


def safe_return_path(request: Request) -> str:
    path = request.url.path
    if path == "/login":
        # nao's own ?redirect / ?callbackURL, same-origin paths only.
        for key in ("redirect", "redirectTo", "callbackURL"):
            target = request.query_params.get(key)
            if target:
                parts = urlsplit(target)
                if not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//"):
                    return target
        return "/"
    return path + (f"?{request.url.query}" if request.url.query else "")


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
        if k.lower() == "location" and v.startswith(NAO_URL):
            v = v[len(NAO_URL):] or "/"  # never leak the in-cluster URL
        out.headers.append(k, v)


async def proxy_page(request: Request) -> Response:
    headers = upstream_headers(request)
    r = await client.get(f"{NAO_URL}{request.url.path}", params=request.query_params, headers=headers)
    out = Response(content=r.content, status_code=r.status_code)
    copy_response_headers(r, out)
    return out


@app.head("/")
@app.head("/login")
async def head(request: Request) -> Response:
    # Reachability checks (the UI sends HEAD requests): no sign-in, just pass through.
    headers = upstream_headers(request)
    upstream = NAO_URL
    r = await client.head(f"{upstream}{request.url.path}", params=request.query_params, headers=headers)
    out = Response(status_code=r.status_code)
    copy_response_headers(r, out)
    return out


@app.get("/healthz")
async def healthz() -> PlainTextResponse:
    return PlainTextResponse("ok")


@app.api_route("/api/auth/{blocked:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def blocked(blocked: str) -> JSONResponse:
    # The ingress routes only /api/auth/change-email here: an email is the
    # Keycloak identity, so users must not be able to change it in nao.
    return JSONResponse({"message": "Managed by Keycloak single sign-on."}, status_code=403)


@app.get("/")
@app.get("/login")
async def entry(request: Request) -> Response:
    try:
        identity = await portal_identity(request)
    except httpx.HTTPError as e:
        log.error("portal userinfo unreachable: %s", e)
        identity = None
    if identity is None:
        return await proxy_page(request)

    current = await nao_session_email(request)
    if current == identity["email"]:
        if request.url.path == "/login":
            return RedirectResponse(safe_return_path(request), status_code=302)
        return await proxy_page(request)

    result = await sign_in(identity, request)
    if result is None:
        return PlainTextResponse(
            "nao single sign-on failed. Please contact the platform team.", status_code=502
        )
    log.info("signed %s into nao (previous session: %s)", identity["email"], current or "none")
    resp = RedirectResponse(safe_return_path(request), status_code=302)
    resp.headers["cache-control"] = "no-store"
    for v in result.headers.get_list("set-cookie"):
        resp.headers.append("set-cookie", v)
    return resp
