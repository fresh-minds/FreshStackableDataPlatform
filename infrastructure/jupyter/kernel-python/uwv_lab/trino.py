"""Pre-configured Trino client for the UWV Lab notebook image.

Uses the trino-python-client. Trino authenticates every caller (since
2026-12-17): notebooks send the user's Keycloak access token, which the
JupyterHub spawner injects as ``KEYCLOAK_ACCESS_TOKEN`` (audience ``trino``,
valid for the length of the login session). Trino takes the user name from
the token's ``preferred_username``; ``TRINO_USER`` must match it, because
acting as another user is denied. OPA then applies the row filters, column
masks and grants of that user.

If the token has expired (after a login session of 8 hours), restart the
server from the Hub (File > Hub Control Panel) to get a fresh one.
``TRINO_PASSWORD`` is still honoured for scripts that run as a service
account.
"""
from __future__ import annotations

import os
from typing import Any

# Lazy imports so `import uwv_lab` doesn't pull pandas/trino on every kernel.
_DEFAULTS = {
    "host": "uwv-trino-coordinator.uwv-platform.svc.cluster.local",
    "port": 8443,
    "scheme": "https",
    "user": "lab-user",
    "catalog": "silver",
    "schema": "default",
}


def _conf(**overrides: Any) -> dict[str, Any]:
    return {
        "host": overrides.get("host") or os.environ.get("TRINO_HOST") or _DEFAULTS["host"],
        "port": int(overrides.get("port") or os.environ.get("TRINO_PORT") or _DEFAULTS["port"]),
        "scheme": overrides.get("scheme") or os.environ.get("TRINO_SCHEME") or _DEFAULTS["scheme"],
        "user": overrides.get("user") or os.environ.get("TRINO_USER") or _DEFAULTS["user"],
        "catalog": overrides.get("catalog") or os.environ.get("TRINO_CATALOG") or _DEFAULTS["catalog"],
        "schema": overrides.get("schema") or _DEFAULTS["schema"],
    }


def _auth(user: str):
    """Keycloak token if the spawner provided one, else a password if set."""
    token = os.environ.get("KEYCLOAK_ACCESS_TOKEN")
    if token:
        from trino.auth import JWTAuthentication

        return JWTAuthentication(token)
    password = os.environ.get("TRINO_PASSWORD")
    if password:
        from trino.auth import BasicAuthentication

        return BasicAuthentication(user, password)
    return None


def connect(**overrides: Any):
    """Return a trino.dbapi.Connection ready to use.

    Notebook idiom::

        with trino.connect() as cx:
            cur = cx.cursor()
            cur.execute("SHOW CATALOGS")
            print(cur.fetchall())
    """
    from trino.dbapi import connect as _connect

    c = _conf(**overrides)
    return _connect(
        host=c["host"],
        port=c["port"],
        user=c["user"],
        catalog=c["catalog"],
        schema=c["schema"],
        http_scheme=c["scheme"],
        auth=_auth(c["user"]),
        # In-cluster TLS is signed by the UWV CA bundle if mounted, otherwise
        # accept self-signed (dev cluster only).
        verify=os.environ.get("UWV_CA_BUNDLE") or False,
    )


def query(sql: str, **overrides: Any):
    """Execute *sql* and return a pandas DataFrame.

    This is the convenience entrypoint most notebooks will reach for. It opens
    a fresh connection per call so the spawner-supplied identity (and any
    notebook-level overrides) is always re-evaluated.
    """
    import pandas as pd

    with connect(**overrides) as cx:
        cur = cx.cursor()
        cur.execute(sql)
        rows = cur.fetchall()
        columns = [d[0] for d in cur.description] if cur.description else []
    return pd.DataFrame(rows, columns=columns)


def sqlalchemy_engine(**overrides: Any):
    """Return a SQLAlchemy engine for ``pd.read_sql`` / ``df.to_sql`` ergonomics."""
    from sqlalchemy import create_engine

    c = _conf(**overrides)
    connect_args: dict[str, Any] = {
        "http_scheme": c["scheme"],
        "verify": os.environ.get("CA_BUNDLE") or False,
    }
    auth = _auth(c["user"])
    if auth is not None:
        connect_args["auth"] = auth
    return create_engine(
        f"trino://{c['user']}@{c['host']}:{c['port']}/{c['catalog']}/{c['schema']}",
        connect_args=connect_args,
    )
