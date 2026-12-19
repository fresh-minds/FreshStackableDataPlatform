"""Trino access as the person behind the MCP call.

The server signs in to Trino with its own password account (`mcp-server`)
and sets the session user to the caller (X-Trino-User). Trino asks OPA
whether `mcp-server` may impersonate that user (opa/trino-mcp-impersonation.rego:
people yes, service accounts never); every later check (roles, data-product
grants, purpose binding, column masks) is then made for the person, exactly
as for their own notebook or SQL client. The account itself has no role and
reads nothing on its own.
"""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import logging
import math
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

import anyio
import trino
from trino.auth import BasicAuthentication

from .config import Settings

LOG = logging.getLogger("platform_mcp.trino")

_TAG_SAFE = re.compile(r"[^A-Za-z0-9_.:\-]")
_PURPOSE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


class QueryError(Exception):
    def __init__(self, kind: str, message: str, query_id: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind  # PERMISSION_DENIED, USER_ERROR, TIMEOUT, UNAVAILABLE
        self.message = message
        self.query_id = query_id


@dataclass
class QueryResult:
    columns: list[str]
    types: list[str]
    rows: list[list[Any]]
    truncated: bool
    query_id: str | None
    elapsed_ms: int | None = None
    processed_rows: int | None = None
    processed_bytes: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def row_count(self) -> int:
        return len(self.rows)


def jsonable(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, decimal.Decimal):
        f = float(v)
        return int(v) if v == v.to_integral_value() and abs(v) < 2**53 else (f if math.isfinite(f) else str(v))
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return "base64:" + base64.b64encode(bytes(v)).decode()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, dict):
        return {str(jsonable(k)): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [jsonable(x) for x in v]
    return str(v)


class Warehouse:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._global = anyio.Semaphore(8)

    def _connect(self, user: str, client_id: str, purpose: str | None):
        verify: bool | str = (self.s.trino_ca_file or True) if self.s.trino_tls_verify else False
        extra = [("purpose", purpose)] if purpose else None
        return trino.dbapi.connect(
            host=self.s.trino_host,
            port=self.s.trino_port,
            http_scheme="https",
            verify=verify,
            auth=BasicAuthentication(self.s.trino_user, self.s.trino_password),
            user=user,
            source="platform-mcp",
            client_tags=["mcp", "client:" + _TAG_SAFE.sub("_", client_id or "unknown")[:60]],
            extra_credential=extra,
            # No session properties: people may not set them (OPA), so the
            # time limit is enforced here (watchdog in _run).
            request_timeout=self.s.query_timeout_seconds + 30,
        )

    def _run(self, sql: str, user: str, client_id: str, purpose: str | None, max_rows: int) -> QueryResult:
        conn = self._connect(user, client_id, purpose)
        cur = conn.cursor()
        timed_out = threading.Event()

        def stop() -> None:  # cancels the query in Trino, not just the wait for it
            timed_out.set()
            try:
                cur.cancel()
            except Exception:
                pass

        watchdog = threading.Timer(self.s.query_timeout_seconds, stop)
        watchdog.daemon = True
        watchdog.start()
        try:
            cur.execute(sql)
            rows = cur.fetchmany(max_rows + 1)
            truncated = len(rows) > max_rows
            if truncated:
                rows = rows[:max_rows]
                try:
                    cur.cancel()
                except Exception:  # the query may already be finished
                    pass
            desc = cur.description or []
            stats = getattr(cur, "stats", None) or {}
            return QueryResult(
                columns=[d[0] for d in desc],
                types=[str(d[1]) for d in desc],
                rows=[[jsonable(v) for v in r] for r in rows],
                truncated=truncated,
                query_id=getattr(cur, "query_id", None),
                elapsed_ms=stats.get("elapsedTimeMillis"),
                processed_rows=stats.get("processedRows"),
                processed_bytes=stats.get("processedBytes"),
            )
        except trino.exceptions.TrinoUserError as e:
            if timed_out.is_set() or e.error_name == "EXCEEDED_TIME_LIMIT":
                raise QueryError("TIMEOUT", e.message or str(e), e.query_id) from None
            kind = "PERMISSION_DENIED" if e.error_name == "PERMISSION_DENIED" else "USER_ERROR"
            raise QueryError(kind, e.message or str(e), e.query_id) from None
        except trino.exceptions.TrinoQueryError as e:
            raise QueryError("QUERY_FAILED", e.message or str(e), e.query_id) from None
        except trino.exceptions.TrinoAuthError as e:
            LOG.error("trino refused the server's own credentials: %s", str(e)[:300])
            raise QueryError("UNAVAILABLE", "the server could not sign in to the query engine") from None
        except trino.exceptions.HttpError as e:
            text = str(e)
            if "Access Denied" in text or "403" in text:
                raise QueryError("PERMISSION_DENIED", text) from None
            LOG.warning("trino http error: %s", text[:300])
            raise QueryError("UNAVAILABLE", "the query engine did not answer; try again shortly") from None
        except (OSError, trino.exceptions.TrinoConnectionError) as e:
            LOG.warning("trino unavailable: %s", e)
            raise QueryError("UNAVAILABLE", "the query engine is not reachable right now") from None
        finally:
            watchdog.cancel()
            try:
                conn.close()
            except Exception:
                pass

    async def query(self, sql: str, *, user: str, client_id: str, purpose: str | None = None,
                    max_rows: int = 100) -> QueryResult:
        if purpose is not None and not _PURPOSE.match(purpose):
            raise QueryError("USER_ERROR", "purpose must be a lower-case word such as sturingsinfo")
        async with self._global:
            return await anyio.to_thread.run_sync(
                self._run, sql, user, client_id, purpose, max_rows, abandon_on_cancel=True)

    async def can_read(self, table_parts: list[str], *, user: str, client_id: str) -> tuple[bool, str]:
        """Whether the person may read the table: a SELECT that returns no rows."""
        from .sqlguard import quote_identifier

        sql = f"SELECT * FROM {'.'.join(quote_identifier(p) for p in table_parts)} LIMIT 0"
        try:
            await self.query(sql, user=user, client_id=client_id, max_rows=0)
            return True, ""
        except QueryError as e:
            if e.kind == "UNAVAILABLE":
                raise
            return False, e.message
