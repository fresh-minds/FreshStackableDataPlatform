"""Audit, tracing and fair use.

- Audit: one JSON line per tool call on stdout (who, which AI client, which
  tool, arguments, outcome, rows, Trino query id, duration). The platform's
  log pipeline keeps it.
- Langfuse (optional): the same call as a trace, next to the platform's LLM
  traces, so AI usage of the platform is visible in one place. Data rows are
  never sent; only arguments, row counts, the SQL and the outcome.
- Fair use: calls per minute per person (stricter for the public demo
  account), so one client cannot monopolise the shared query engine.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import contextlib
import datetime as dt
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from .config import Settings

LOG = logging.getLogger("platform_mcp.audit")


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _short(v: Any, n: int = 2000) -> Any:
    text = v if isinstance(v, str) else json.dumps(v, default=str)
    return text if len(text) <= n else text[:n] + "…"


class RateLimited(ToolError):
    """Shown to the model as a normal tool error, so it can tell the person."""


class RateLimiter:
    """Sliding one-minute windows. A named account gets its own budget. The
    shared public demo account gets a budget per AI client registration (each
    visitor's connector registers its own client) plus one cap for all demo
    traffic together, so one visitor cannot use up the demo for the others."""

    def __init__(self, per_minute: int, demo_per_minute: int, demo_users: tuple[str, ...],
                 demo_total_per_minute: int | None = None) -> None:
        self.per_minute = per_minute
        self.demo_per_minute = demo_per_minute
        self.demo_total_per_minute = demo_total_per_minute or demo_per_minute * 6
        self.demo_users = set(demo_users)
        self.calls: dict[str, collections.deque[float]] = collections.defaultdict(collections.deque)

    def limit_for(self, user: str) -> int:
        return self.demo_per_minute if user in self.demo_users else self.per_minute

    def _take(self, key: str, limit: int, now: float, what: str) -> None:
        q = self.calls[key]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= limit:
            wait = int(60 - (now - q[0])) + 1
            raise RateLimited(f"fair use: at most {limit} calls per minute {what}; try again in {wait} s")

    def check(self, user: str, client_id: str = "") -> None:
        now = time.monotonic()
        if user in self.demo_users:
            key = f"{user}|{client_id}"
            self._take(key, self.demo_per_minute, now, "per AI client on the shared demo account")
            self._take("*demo*", self.demo_total_per_minute, now,
                       "for the shared demo account as a whole (others are trying it too)")
            self.calls[key].append(now)
            self.calls["*demo*"].append(now)
        else:
            self._take(user, self.per_minute, now, "for this account")
            self.calls[user].append(now)
        if len(self.calls) > 10_000:  # forget idle keys
            for k in [k for k, q in self.calls.items() if not q or q[-1] < now - 60]:
                del self.calls[k]


class Langfuse:
    """Minimal async client for the Langfuse ingestion API (batched, best effort)."""

    def __init__(self, settings: Settings) -> None:
        self.enabled = bool(settings.langfuse_host and settings.langfuse_public_key and settings.langfuse_secret_key)
        self.url = f"{settings.langfuse_host}/api/public/ingestion"
        auth = f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()
        self.headers = {"Authorization": "Basic " + base64.b64encode(auth).decode()}
        self.queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=2000)
        self._task: asyncio.Task | None = None
        self._warned = False

    def emit(self, events: list[dict]) -> None:
        if not self.enabled:
            return
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._flush_loop())
        for e in events:
            try:
                self.queue.put_nowait(e)
            except asyncio.QueueFull:
                return

    async def _flush_loop(self) -> None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            while True:
                batch = [await self.queue.get()]
                await asyncio.sleep(1.0)
                while not self.queue.empty() and len(batch) < 100:
                    batch.append(self.queue.get_nowait())
                try:
                    r = await client.post(self.url, json={"batch": batch}, headers=self.headers)
                    # 207 is Langfuse's normal answer: one status per event, failures in "errors".
                    errors = (r.json().get("errors") if r.status_code == 207 else None) or []
                    if (errors or (r.status_code >= 300 and r.status_code != 207)) and not self._warned:
                        self._warned = True
                        LOG.warning("langfuse ingestion answered %s: %s", r.status_code,
                                    str(errors[0])[:200] if errors else r.text[:200])
                except (httpx.HTTPError, ValueError) as e:  # ValueError: a 207 without a JSON body
                    if not self._warned:
                        self._warned = True
                        LOG.warning("langfuse not reachable: %s", e)


@dataclass
class Call:
    tool: str
    user: str
    client_id: str
    args: dict[str, Any]
    started: float = field(default_factory=time.monotonic)
    start_ts: str = field(default_factory=_now)
    rows: int | None = None
    query_id: str | None = None
    sql: str | None = None
    outcome: str = "ok"
    detail: str = ""


class Telemetry:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.limiter = RateLimiter(settings.calls_per_minute, settings.demo_calls_per_minute, settings.demo_users,
                                   settings.demo_total_calls_per_minute)
        self.langfuse = Langfuse(settings)

    @contextlib.asynccontextmanager
    async def call(self, tool: str, user: str, client_id: str, args: dict[str, Any]) -> AsyncIterator[Call]:
        c = Call(tool=tool, user=user, client_id=client_id, args=args)
        try:
            self.limiter.check(user, client_id)
            yield c
        except BaseException as e:
            c.outcome = "refused" if isinstance(e, RateLimited) else "error"
            c.detail = str(e)[:500]
            raise
        finally:
            self._record(c)

    def _record(self, c: Call) -> None:
        ms = int((time.monotonic() - c.started) * 1000)
        entry = {"ts": _now(), "event": "mcp_tool_call", "tool": c.tool, "user": c.user, "client": c.client_id,
                 "outcome": c.outcome, "ms": ms, "rows": c.rows, "trino_query_id": c.query_id,
                 "args": _short(c.args, 1000), "detail": c.detail or None}
        LOG.info(json.dumps(entry, default=str))
        trace_id = str(uuid.uuid4())
        end = _now()
        output = {"outcome": c.outcome, "rows": c.rows, "trino_query_id": c.query_id}
        if c.detail:
            output["detail"] = c.detail
        self.langfuse.emit([
            {"id": str(uuid.uuid4()), "type": "trace-create", "timestamp": c.start_ts,
             "body": {"id": trace_id, "timestamp": c.start_ts, "name": f"mcp:{c.tool}", "userId": c.user,
                      "input": c.args, "output": output,
                      "metadata": {"client_id": c.client_id, "duration_ms": ms, "server": "platform-mcp"},
                      "tags": ["mcp", f"tool:{c.tool}"]}},
            {"id": str(uuid.uuid4()), "type": "span-create", "timestamp": c.start_ts,
             "body": {"id": str(uuid.uuid4()), "traceId": trace_id, "name": c.tool, "startTime": c.start_ts,
                      "endTime": end, "input": {"args": c.args, **({"sql": c.sql} if c.sql else {})},
                      "output": output, "level": "DEFAULT" if c.outcome == "ok" else "ERROR",
                      "statusMessage": c.detail or None}},
        ])
