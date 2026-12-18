"""Bearer-token verification: the MCP server is an OAuth 2.1 resource server.

Keycloak (realm odap) is the authorization server. MCP clients register
themselves (dynamic client registration), sign the person in with PKCE and
ask for scope `mcp`; Keycloak then adds this server's URL to the token's
audience (client scope `mcp`, keycloak/setup-keycloak.sh). A token is
accepted only if

- Keycloak signed it (JWKS) and it comes from an expected issuer,
- it is an access token (typ Bearer), not expired, for this audience,
- it carries scope `mcp` (checked by the SDK: AuthSettings.required_scopes),
- it belongs to a person: service-account tokens (client credentials) are
  refused, so a registered client can never act on its own.

The token is never passed on (no token passthrough): Trino and OpenMetadata
are called with this server's own credentials, Trino as the person.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import anyio
import jwt
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

LOG = logging.getLogger("platform_mcp.auth")

ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "ES256"]


class KeycloakTokenVerifier:
    def __init__(self, jwks_url: str, issuers: tuple[str, ...], audience: str, leeway: int = 30) -> None:
        self.issuers = set(issuers)
        self.audience = audience
        self.leeway = leeway
        self._jwks = jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=900, timeout=10)

    def _decode(self, token: str) -> dict:
        key = self._jwks.get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=self.audience,
            leeway=self.leeway,
            options={"require": ["exp", "iat", "iss", "sub", "aud"]},
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            claims = await anyio.to_thread.run_sync(self._decode, token)
        except jwt.PyJWTError as e:
            LOG.info("token refused: %s", e)
            return None
        except Exception:  # JWKS endpoint down, malformed key set, ...
            LOG.exception("token verification failed")
            return None
        if claims.get("iss") not in self.issuers:
            LOG.info("token refused: issuer %s", claims.get("iss"))
            return None
        if claims.get("typ", "Bearer") != "Bearer":
            LOG.info("token refused: typ %s", claims.get("typ"))
            return None
        username = claims.get("preferred_username") or ""
        if not username or username.startswith("service-account-"):
            LOG.info("token refused: not a person (%r)", username)
            return None
        return AccessToken(
            token=token,
            client_id=str(claims.get("azp") or claims.get("client_id") or ""),
            scopes=str(claims.get("scope", "")).split(),
            expires_at=int(claims["exp"]),
            resource=self.audience,  # verified above (audience=)
            subject=str(claims["sub"]),
            claims=claims,
        )


@dataclass(frozen=True)
class Caller:
    username: str
    client_id: str
    name: str
    email: str
    realm_roles: tuple[str, ...]
    scopes: tuple[str, ...]
    expires_at: int | None


def current_caller() -> Caller:
    """The person behind the current MCP request (set by the SDK's bearer middleware)."""
    token = get_access_token()
    if token is None or not token.claims:
        raise PermissionError("no authenticated caller")
    c = token.claims
    roles = (c.get("realm_access") or {}).get("roles") or []
    return Caller(
        username=str(c["preferred_username"]),
        client_id=token.client_id,
        name=str(c.get("name") or c["preferred_username"]),
        email=str(c.get("email") or ""),
        realm_roles=tuple(sorted(r for r in roles if not r.startswith("default-roles-") and r not in {"offline_access", "uma_authorization"})),
        scopes=tuple(token.scopes),
        expires_at=token.expires_at,
    )
