"""Settings, read once from the environment (see ../../deployment.yaml)."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _list(name: str, default: str = "") -> tuple[str, ...]:
    return tuple(x.strip() for x in _env(name, default).split(",") if x.strip())


def _int(name: str, default: int) -> int:
    value = _env(name)
    return int(value) if value else default


@dataclass(frozen=True)
class Settings:
    # OAuth 2.1 resource server (MCP authorization spec).
    resource_url: str
    authorization_server: str
    issuers: tuple[str, ...]
    jwks_url: str
    required_scope: str
    allowed_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]
    # Trino: the server's own password account, which may act for a person (OPA rule).
    trino_host: str
    trino_port: int
    trino_ca_file: str
    trino_tls_verify: bool
    trino_user: str
    trino_password: str
    # OpenMetadata: a read-only bot.
    om_url: str
    om_token: str
    om_trino_service: str
    om_ui_url: str
    portal_url: str
    site_url: str
    semantic_dir: str
    # Langfuse (optional): one trace per tool call.
    langfuse_host: str
    langfuse_public_key: str
    langfuse_secret_key: str
    # Limits.
    demo_users: tuple[str, ...]
    calls_per_minute: int
    demo_calls_per_minute: int
    demo_total_calls_per_minute: int
    max_rows: int
    demo_max_rows: int
    query_timeout_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        public = "https://platform.eu-sovereigndataplatform.com"
        issuer = "https://keycloak.eu-sovereigndataplatform.com/realms/odap"
        return cls(
            resource_url=_env("MCP_RESOURCE_URL", f"{public}/mcp"),
            authorization_server=_env("MCP_AUTHORIZATION_SERVER", issuer),
            issuers=_list("MCP_ISSUERS", issuer),
            jwks_url=_env(
                "KEYCLOAK_JWKS_URL",
                "http://keycloak.odap-auth.svc.cluster.local/realms/odap/protocol/openid-connect/certs",
            ),
            required_scope=_env("MCP_REQUIRED_SCOPE", "mcp"),
            allowed_hosts=_list("MCP_ALLOWED_HOSTS", "platform.eu-sovereigndataplatform.com"),
            allowed_origins=_list("MCP_ALLOWED_ORIGINS", ""),
            trino_host=_env("TRINO_HOST", "trino-coordinator.odap-platform.svc.cluster.local"),
            trino_port=_int("TRINO_PORT", 8443),
            trino_ca_file=_env("TRINO_CA_FILE", "/stackable/trino-ca/ca.crt"),
            # Development only (port-forward to localhost, where the certificate name cannot match).
            trino_tls_verify=_env("TRINO_TLS_VERIFY", "true").lower() != "false",
            trino_user=_env("TRINO_USER", "mcp-server"),
            trino_password=_env("TRINO_PASSWORD"),
            om_url=_env("OM_URL", "http://openmetadata.odap-meta.svc.cluster.local:8585").rstrip("/"),
            om_token=_env("OM_TOKEN"),
            om_trino_service=_env("OM_TRINO_SERVICE", "trino"),
            om_ui_url=_env("OM_UI_URL", "https://openmetadata.eu-sovereigndataplatform.com").rstrip("/"),
            portal_url=_env("PORTAL_URL", public).rstrip("/"),
            site_url=_env("SITE_URL", "https://eu-sovereigndataplatform.com").rstrip("/"),
            semantic_dir=_env("SEMANTIC_DIR", "/app/semantic"),
            langfuse_host=_env("LANGFUSE_HOST").rstrip("/"),
            langfuse_public_key=_env("LANGFUSE_PUBLIC_KEY"),
            langfuse_secret_key=_env("LANGFUSE_SECRET_KEY"),
            demo_users=_list("DEMO_USERS", "demo"),
            calls_per_minute=_int("CALLS_PER_MINUTE", 60),
            demo_calls_per_minute=_int("DEMO_CALLS_PER_MINUTE", 30),
            demo_total_calls_per_minute=_int("DEMO_TOTAL_CALLS_PER_MINUTE", 180),
            max_rows=_int("MAX_ROWS", 1000),
            demo_max_rows=_int("DEMO_MAX_ROWS", 200),
            query_timeout_seconds=_int("QUERY_TIMEOUT_SECONDS", 60),
        )
