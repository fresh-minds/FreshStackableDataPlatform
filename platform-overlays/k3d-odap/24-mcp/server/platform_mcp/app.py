"""The platform's MCP server: tools, resources and prompts (FS ADR-0015).

Run: uvicorn platform_mcp.app:app --host 0.0.0.0 --port 8000
"""

import asyncio
import json
import logging
import re
import sys
from typing import Annotated, Any, Literal

import yaml
from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, Icon, TextContent, ToolAnnotations
from pydantic import BaseModel, Field
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__, render
from .auth import Caller, KeycloakTokenVerifier, current_caller
from .catalog import Catalog, CatalogError
from .config import Settings
from .semantic import (Filter, SemanticError, SemanticModel, concept_locations, load_mappings, load_models,
                       load_ontologies)
from .sqlguard import UnsafeSQL, check_read_only, quote_identifier, split_table_name
from .telemetry import Telemetry
from .warehouse import QueryError, QueryResult, Warehouse

logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
LOG = logging.getLogger("platform_mcp")

settings = Settings.from_env()
warehouse = Warehouse(settings)
catalog = Catalog(settings)
telemetry = Telemetry(settings)
MODELS: list[SemanticModel] = load_models(settings.semantic_dir)
ONTOLOGIES: dict[str, dict] = load_ontologies(settings.semantic_dir)
MAPPINGS: dict[str, dict] = load_mappings(settings.semantic_dir)
LOG.info("semantic models: %s; ontologies: %s; mappings: %s", [m.name for m in MODELS], list(ONTOLOGIES), list(MAPPINGS))

ACCESS_REQUEST_URL = f"{settings.portal_url}/access-request/"
DOCS_URL = f"{settings.site_url}/ai/"

INSTRUCTIONS = f"""\
EU Sovereign Data Platform: governed, read-only access to the platform's data (Trino), \
catalog (OpenMetadata) and semantic layer (Apache Ossie metrics and ontology).

Everything runs as the signed-in person. Trino asks the policy engine (OPA) about every table \
and column for them, so another person can get different results, masked columns or "access \
denied". Never try to work around a denial: explain it and point to {ACCESS_REQUEST_URL}.

How to answer questions:
- Business figures (KPIs, trends, comparisons): list_metrics, then query_metrics. These \
definitions are governed and match the dashboards. Use run_sql only when no metric fits.
- Quarterly counts (developers, repositories, organizations, pushers) are snapshots: never add \
them up over quarters. query_metrics handles this (latest quarter without a time dimension, \
last quarter of each year at year grain).
- Finding data: search_catalog, then describe_table. data_trust_report and get_lineage show \
whether and why to trust a table; explore_ontology explains the business concepts.
- SQL is Trino SQL; name tables catalog.schema.table, for example \
gold.dfu_opensource_usage_gold.mart_oss_country_quarter.
- When you present numbers, say which quarter they are for and show the SQL the tool returned.
"""

mcp = MCPServer(
    name="eu-sovereign-data-platform",
    title="EU Sovereign Data Platform",
    description="Governed access to the platform's data, catalog and semantic layer, as the signed-in person.",
    instructions=INSTRUCTIONS,
    website_url=DOCS_URL,
    icons=[Icon(src=f"{settings.site_url}/assets/favicon.svg", mime_type="image/svg+xml")],
    version=__version__,
    token_verifier=KeycloakTokenVerifier(settings.jwks_url, settings.issuers, settings.resource_url),
    auth=AuthSettings(
        issuer_url=settings.authorization_server,
        resource_server_url=settings.resource_url,
        required_scopes=[settings.required_scope],
        validate_token_resource=True,
        service_documentation_url=DOCS_URL,
    ),
)

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def caller() -> Caller:
    try:
        return current_caller()
    except PermissionError:
        raise ToolError("not signed in") from None


def max_rows_for(c: Caller) -> int:
    return settings.demo_max_rows if c.username in settings.demo_users else settings.max_rows


def result(text: str, data: dict[str, Any]) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=data)


def denied(c: Caller, message: str) -> str:
    return (f"Access denied for {c.username}: {message}\n\n"
            "This is the platform's governance at work: Trino asks the policy engine (OPA) about every "
            "table and column, as you. To get access, request it for the data product at "
            f"{ACCESS_REQUEST_URL} (its owners approve or reject the request in OpenMetadata).")


async def run_query(call, c: Caller, sql: str, purpose: str | None = None, max_rows: int | None = None) -> QueryResult:
    call.sql = sql
    try:
        res = await warehouse.query(sql, user=c.username, client_id=c.client_id, purpose=purpose,
                                    max_rows=max_rows if max_rows is not None else max_rows_for(c))
    except QueryError as e:
        call.query_id = e.query_id
        if e.kind == "PERMISSION_DENIED":
            raise ToolError(denied(c, e.message)) from None
        if e.kind == "TIMEOUT":
            raise ToolError(f"the query ran longer than {settings.query_timeout_seconds} s and was stopped; "
                            "narrow it down (filters, fewer columns, a LIMIT)") from None
        raise ToolError(f"Trino: {e.message}") from None
    call.query_id, call.rows = res.query_id, res.row_count
    return res


def stats_line(res: QueryResult, user: str) -> str:
    parts = [f"ran in Trino as **{user}**"]
    if res.elapsed_ms is not None:
        parts.append(f"{res.elapsed_ms:,} ms")
    if res.processed_rows:
        parts.append(f"{res.processed_rows:,} rows scanned")
    if res.query_id:
        parts.append(f"query id `{res.query_id}`")
    return ", ".join(parts)


async def check_access(c: Caller, parts: list[str]) -> tuple[bool | None, str]:
    """(True, "") readable, (False, reason) denied, (None, reason) unknown (engine unreachable)."""
    try:
        return await warehouse.can_read(parts, user=c.username, client_id=c.client_id)
    except QueryError as e:
        return None, e.message


def catalog_error(e: CatalogError) -> ToolError:
    return ToolError(f"catalog: {e}")


def model_for(metrics: list[str]) -> SemanticModel:
    if not MODELS:
        raise ToolError("no semantic model is loaded on this server")
    for m in MODELS:
        if all(x in m.metrics for x in metrics):
            return m
    known = ", ".join(sorted({x for m in MODELS for x in m.metrics}))
    raise ToolError(f"unknown metric(s) or metrics from different models; known metrics: {known}")


def norm_source(source: str) -> list[str]:
    return [p.strip().strip('"').lower() for p in source.split(".")]


def datasets_for_table(parts: list[str]) -> list[tuple[SemanticModel, str, list[str]]]:
    wanted = [p.lower() for p in parts]
    out = []
    for m in MODELS:
        for ds in m.datasets.values():
            if norm_source(ds.source) == wanted:
                out.append((m, ds.name, [x.name for x in m.metrics.values() if ds.name in x.datasets]))
    return out


async def resolve_table(name: str) -> tuple[list[str], str]:
    """(Trino parts, OpenMetadata FQN) for catalog.schema.table, an OpenMetadata FQN or a bare table name."""
    try:
        parts = split_table_name(name.strip().strip("`"))
    except ValueError as e:
        raise ToolError(str(e)) from None
    if len(parts) == 4 and parts[0] == settings.om_trino_service:
        parts = parts[1:]
    if len(parts) == 3:
        return parts, catalog.table_fqn(parts)
    if len(parts) <= 2 and catalog.configured:
        try:
            hits = (await catalog.search(parts[-1], "table", 25))["hits"]["hits"]
        except CatalogError as e:
            raise catalog_error(e) from None
        exact = []
        for h in hits:
            fqn = h["_source"].get("fullyQualifiedName", "")
            tp = catalog.trino_parts(fqn)
            if tp and tp[-1] == parts[-1] and (len(parts) == 1 or tp[1] == parts[0]):
                exact.append((tp, fqn))
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            raise ToolError(f"{name} is ambiguous: {', '.join('.'.join(t) for t, _ in exact)}; "
                            "give catalog.schema.table")
    raise ToolError(f"table {name!r} not found; give it as catalog.schema.table, for example "
                    "gold.dfu_opensource_usage_gold.mart_oss_country_quarter (search_catalog finds tables)")


def tag_groups(tags: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"classification": [], "glossary": [], "tier": [], "other": []}
    for t in tags or []:
        fqn = t.get("tagFQN", "")
        if fqn.startswith("Tier."):
            out["tier"].append(fqn)
        elif t.get("source") == "Glossary":
            out["glossary"].append(fqn)
        elif fqn.split(".")[0] in ("PII", "Confidentiality", "PersonalData", "Sensitivity"):
            out["classification"].append(fqn)
        else:
            out["other"].append(fqn)
    return out


def names(refs: list[dict] | None) -> list[str]:
    return [r.get("displayName") or r.get("name") or "?" for r in refs or []]


# ---------------------------------------------------------------------------
# tools
# ---------------------------------------------------------------------------


@mcp.tool(title="Who am I? Identity, access and limits", annotations=READ_ONLY)
async def whoami() -> CallToolResult:
    """Show who you are signed in as, which data catalogs the platform lets you see, your
    fair-use limits and how your access is governed. Good first call in a conversation."""
    c = caller()
    async with telemetry.call("whoami", c.username, c.client_id, {}) as call:
        catalogs: list[str] = []
        note = ""
        try:
            res = await run_query(call, c, "SHOW CATALOGS", max_rows=100)
            catalogs = [str(r[0]) for r in res.rows]
        except ToolError as e:
            note = str(e)
        limit = telemetry.limiter.limit_for(c.username)
        lines = [
            f"**Signed in as {c.username}**" + (f" ({c.name})" if c.name != c.username else "")
            + f" through AI client `{c.client_id}`.",
            "",
            f"- Every query runs in Trino **as {c.username}**: the policy engine (OPA) decides per table and "
            "column (roles, approved data-product requests, purpose binding, column masks).",
            f"- Catalogs you can see: {', '.join(catalogs) if catalogs else '(none)'}" + (f" ({note})" if note else ""),
            *([f"- Platform roles in your sign-in: {', '.join(c.realm_roles)}"] if c.realm_roles else []),
            f"- Fair use: {limit} calls per minute, at most {max_rows_for(c):,} rows per result, "
            f"queries stop after {settings.query_timeout_seconds} s.",
            "- Every call is audited (who, which tool, which query) and traced in Langfuse; this server only reads.",
            "",
            f"Portal: {settings.portal_url} · Catalog: {settings.om_ui_url} · Access requests: {ACCESS_REQUEST_URL}",
        ]
        return result("\n".join(lines), {
            "username": c.username, "name": c.name, "client_id": c.client_id, "realm_roles": list(c.realm_roles),
            "catalogs": catalogs, "calls_per_minute": limit, "max_rows": max_rows_for(c),
            "query_timeout_seconds": settings.query_timeout_seconds,
            "links": {"portal": settings.portal_url, "catalog": settings.om_ui_url, "access_requests": ACCESS_REQUEST_URL},
        })


@mcp.tool(title="Search the data catalog", annotations=READ_ONLY)
async def search_catalog(
    query: Annotated[str, Field(description="What to look for: a business term, table, column or dashboard name, "
                                            "e.g. 'developers', 'license', 'country quarter'.", max_length=200)],
    entity_type: Annotated[Literal["any", "table", "column", "data_product", "glossary_term", "dashboard", "pipeline"],
                           Field(description="Restrict to one kind of asset.")] = "any",
    limit: Annotated[int, Field(ge=1, le=25, description="Maximum number of results.")] = 10,
) -> CallToolResult:
    """Search the OpenMetadata catalog for tables, columns, data products, glossary terms,
    dashboards and pipelines. Returns names, descriptions, owners, tier and tags, and for tables
    the Trino name to query (catalog.schema.table)."""
    c = caller()
    async with telemetry.call("search_catalog", c.username, c.client_id,
                              {"query": query, "entity_type": entity_type, "limit": limit}) as call:
        try:
            data = await catalog.search(query, entity_type, min(limit * 3, 50))
        except CatalogError as e:
            raise catalog_error(e) from None
        noise = {"testCase", "testSuite", "testCaseResolutionStatus", "testCaseResult", "query", "tag", "classification"}
        hits = [h for h in data.get("hits", {}).get("hits", [])
                if h.get("_source", {}).get("entityType") not in noise][:limit]
        items, rows = [], []
        for h in hits:
            s = h.get("_source", {})
            kind = s.get("entityType", "?")
            fqn = s.get("fullyQualifiedName", "")
            table_fqn = fqn.rsplit(".", 1)[0] if kind == "tableColumn" else fqn
            tp = catalog.trino_parts(table_fqn) if kind in ("table", "tableColumn") else None
            ui_kind = {"table": "table", "tableColumn": "table", "glossaryTerm": "glossary", "dashboard": "dashboard",
                       "dataProduct": "dataProduct", "pipeline": "pipeline", "container": "container",
                       "dashboardDataModel": "dashboardDataModel", "chart": "chart"}.get(kind, kind)
            tags = tag_groups(s.get("tags") or [])
            item = {
                "type": kind, "fqn": fqn, "name": s.get("displayName") or s.get("name"),
                "description": render.short_text(s.get("description"), 300),
                "owners": names(s.get("owners")), "tier": (s.get("tier") or {}).get("tagFQN"),
                "classification": tags["classification"], "glossary_terms": tags["glossary"],
                "trino_table": ".".join(tp) if tp else None,
                "column": fqn.rsplit(".", 1)[1] if kind == "tableColumn" else None,
                "url": catalog.ui_url(ui_kind, table_fqn),
            }
            items.append(item)
            where = item["trino_table"] + (f" → column `{item['column']}`" if item["column"] else "") if tp else fqn
            rows.append([kind, where, item["description"][:140], ", ".join(item["owners"]) or "–"])
        call.rows = len(items)
        total = data.get("hits", {}).get("total", {}).get("value", len(items))
        text = (f"**{total} catalog matches for “{query}”** ({entity_type}); showing {len(items)}.\n\n"
                + render.table(["type", "asset (Trino name for tables)", "description", "owners"], rows)
                + "\n\nNext: describe_table for a table, explore_ontology for business concepts.")
        return result(text, {"query": query, "total": total, "results": items})


@mcp.tool(title="Describe a table", annotations=READ_ONLY)
async def describe_table(
    table: Annotated[str, Field(description="catalog.schema.table, e.g. gold.dfu_opensource_usage_gold.mart_oss_country_quarter "
                                            "(a bare table name works when it is unique).", max_length=300)],
) -> CallToolResult:
    """Everything about one table: description, owners, domain, data product, tier, classification,
    every column with type, description and business terms, data-quality tests, which semantic-layer
    metrics it backs, and whether YOU may query it (checked in Trino as you)."""
    c = caller()
    async with telemetry.call("describe_table", c.username, c.client_id, {"table": table}) as call:
        parts, fqn = await resolve_table(table)
        trino_name = ".".join(parts)
        lookups = (asyncio.gather(catalog.table(fqn), catalog.tests(fqn), return_exceptions=True)
                   if catalog.configured else None)
        access_ok, access_msg = await check_access(c, parts)
        entity, tests = None, []
        if lookups is not None:
            found, found_tests = await lookups
            entity = None if isinstance(found, BaseException) else found
            tests = [] if isinstance(found_tests, BaseException) else found_tests
            if isinstance(found, BaseException):
                LOG.info("catalog lookup for %s failed: %s", fqn, found)
        lines = [f"## {trino_name}"]
        data: dict[str, Any] = {"trino_table": trino_name, "om_fqn": fqn, "can_query": access_ok}
        if entity:
            tags = tag_groups(entity.get("tags") or [])
            data.update({
                "description": entity.get("description") or "", "owners": names(entity.get("owners")),
                "domains": names(entity.get("domains")), "data_products": names(entity.get("dataProducts")),
                "tier": tags["tier"], "classification": tags["classification"], "glossary_terms": tags["glossary"],
                "custom_properties": entity.get("extension") or {}, "url": catalog.ui_url("table", fqn),
            })
            lines += [render.short_text(entity.get("description"), 900), "",
                      f"- Owners: {', '.join(data['owners']) or '⚠️ none'} · Domain: {', '.join(data['domains']) or '–'}"
                      f" · Data product: {', '.join(data['data_products']) or '–'}",
                      f"- Tier: {', '.join(tags['tier']) or '–'} · Classification: {', '.join(tags['classification']) or '–'}",
                      f"- Open in OpenMetadata: {data['url']}"]
            cols = []
            for col in entity.get("columns") or []:
                ctags = tag_groups(col.get("tags") or [])
                cols.append({"name": col.get("name"), "type": col.get("dataTypeDisplay") or col.get("dataType"),
                             "description": render.short_text(col.get("description"), 200),
                             "glossary_terms": ctags["glossary"], "classification": ctags["classification"]})
            data["columns"] = cols
            lines += ["", f"### Columns ({len(cols)})",
                      render.table(["column", "type", "description", "terms / tags"],
                                   [[x["name"], x["type"], x["description"][:110],
                                     ", ".join(x["glossary_terms"] + x["classification"]) or ""] for x in cols], 80)]
        else:
            lines.append("_Not in the catalog (or the catalog is unreachable); Trino access was still checked._")
        if tests:
            status = [((t.get("testCaseResult") or {}).get("testCaseStatus") or "NotRun") for t in tests]
            failed = [t["name"] for t, s in zip(tests, status) if s not in ("Success",)]
            last = max(((t.get("testCaseResult") or {}).get("timestamp") or 0) for t in tests)
            data["tests"] = {"total": len(tests), "passed": status.count("Success"), "failing_or_not_run": failed,
                             "last_run": render.ms_to_date(last) if last else None}
            lines += ["", f"### Data quality: {status.count('Success')}/{len(tests)} tests pass"
                      + (f" (last run {render.ms_to_date(last)})" if last else "")]
            if failed:
                lines.append("Failing or not run: " + ", ".join(failed))
        sem = datasets_for_table(parts)
        if sem:
            data["semantic_layer"] = [{"model": m.name, "dataset": d, "metrics": ms} for m, d, ms in sem]
            lines += ["", "### Semantic layer"] + [
                f"- Dataset **{d}** of model {m.name}; metrics: {', '.join(ms) or '–'}. "
                "Prefer query_metrics for these figures." for m, d, ms in sem]
        lines += ["", "### Your access"]
        if access_ok:
            lines.append(f"✅ {c.username} may query this table (checked just now in Trino, as you). "
                         "Masked columns, if any, show masked values.")
        elif access_ok is None:
            lines.append(f"⚠️ Could not check: {access_msg}")
        else:
            data["access_denied_reason"] = access_msg
            lines.append(f"❌ {c.username} may not query this table: {access_msg}\n"
                         f"Request access for its data product at {ACCESS_REQUEST_URL}.")
        call.rows = len(data.get("columns") or [])
        return result("\n".join(lines), data)


@mcp.tool(title="Trace lineage", annotations=READ_ONLY)
async def get_lineage(
    table: Annotated[str, Field(description="catalog.schema.table of the table to trace.", max_length=300)],
    upstream_depth: Annotated[int, Field(ge=0, le=5, description="Steps back towards the sources.")] = 3,
    downstream_depth: Annotated[int, Field(ge=0, le=5, description="Steps forward towards consumers.")] = 2,
) -> CallToolResult:
    """Where a table's data comes from and where it goes: source tables, the pipelines that
    transform it (bronze → silver → gold), and the dashboards that use it. Returns a Mermaid
    flowchart you can render, plus the edges as data."""
    c = caller()
    async with telemetry.call("get_lineage", c.username, c.client_id,
                              {"table": table, "upstream_depth": upstream_depth,
                               "downstream_depth": downstream_depth}) as call:
        parts, fqn = await resolve_table(table)
        try:
            lin = await catalog.lineage(fqn, upstream_depth, downstream_depth)
        except CatalogError as e:
            raise catalog_error(e) from None
        by_id: dict[str, dict] = {}
        for n in [lin.get("entity") or {}] + (lin.get("nodes") or []):
            if n.get("id"):
                by_id[n["id"]] = n
        nodes: dict[str, dict] = {}
        for n in by_id.values():
            f = n.get("fullyQualifiedName", "")
            tp = catalog.trino_parts(f) if n.get("type") == "table" else None
            nodes[f] = {"type": n.get("type"), "label": ".".join(tp[1:]) if tp else (n.get("displayName") or n.get("name") or f),
                        "layer": tp[0] if tp else ("Superset" if f.startswith("superset") else n.get("type")),
                        "trino_table": ".".join(tp) if tp else None}
        edges, pipelines = [], set()
        for direction in ("upstreamEdges", "downstreamEdges"):
            for e in lin.get(direction) or []:
                a = by_id.get(e.get("fromEntity"), {}).get("fullyQualifiedName")
                b = by_id.get(e.get("toEntity"), {}).get("fullyQualifiedName")
                pipe = ((e.get("lineageDetails") or {}).get("pipeline") or {})
                via = pipe.get("displayName") or pipe.get("name") or (pipe.get("fullyQualifiedName") or "").split(".")[-1] or None
                if via:
                    pipelines.add(pipe.get("fullyQualifiedName") or via)
                if a and b and (a, b, via) not in edges:
                    edges.append((a, b, via))
        targets = {b for _, b, _ in edges}
        sources = [n["trino_table"] or f for f, n in nodes.items() if f not in targets and f != fqn and n["type"] == "table"]
        consumers = [n["label"] for f, n in nodes.items() if n["type"] == "dashboard"]
        mermaid = render.lineage_mermaid(fqn, nodes, edges)
        call.rows = len(edges)
        text = "\n".join([
            f"## Lineage of {'.'.join(parts)}",
            f"{len(nodes)} assets, {len(edges)} edges. Sources: {', '.join(sources) or '–'}. "
            f"Pipelines: {', '.join(sorted(pipelines)) or '–'}. Dashboards: {', '.join(consumers) or '–'}.",
            "", "```mermaid", mermaid, "```",
            f"\nInteractive view: {catalog.ui_url('table', fqn)}/lineage",
        ])
        return result(text, {"table": ".".join(parts), "nodes": nodes,
                             "edges": [{"from": a, "to": b, "pipeline": v} for a, b, v in edges],
                             "sources": sources, "pipelines": sorted(pipelines), "dashboards": consumers,
                             "mermaid": mermaid})


@mcp.tool(title="Can I trust this table?", annotations=READ_ONLY)
async def data_trust_report(
    table: Annotated[str, Field(description="catalog.schema.table to assess.", max_length=300)],
) -> CallToolResult:
    """A trust checklist for one table, from the catalog and the data itself: owner, description,
    column documentation, classification, tier, data-quality test results, lineage to its sources,
    business-glossary links, data product, how recent the data is, and your own access."""
    c = caller()
    async with telemetry.call("data_trust_report", c.username, c.client_id, {"table": table}) as call:
        parts, fqn = await resolve_table(table)
        try:
            entity, tests, lin = await asyncio.gather(catalog.table(fqn), catalog.tests(fqn), catalog.lineage(fqn, 3, 0))
        except CatalogError as e:
            raise catalog_error(e) from None
        if not entity:
            raise ToolError(f"{'.'.join(parts)} is not in the catalog, so its trust cannot be assessed")
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool | None, detail: str) -> None:
            checks.append({"check": name, "status": "pass" if ok else ("warn" if ok is None else "fail"), "detail": detail})

        owners = names(entity.get("owners"))
        check("Owner", bool(owners), ", ".join(owners) or "no owner: nobody is accountable")
        check("Description", bool((entity.get("description") or "").strip()),
              "documented" if entity.get("description") else "no description")
        cols = entity.get("columns") or []
        described = sum(1 for x in cols if (x.get("description") or "").strip())
        check("Column documentation", bool(cols) and described / len(cols) >= 0.8, f"{described}/{len(cols)} columns described")
        tags = tag_groups(entity.get("tags") or [])
        check("Classification", bool(tags["classification"]) or None,
              ", ".join(tags["classification"]) or "not classified (PII, confidentiality)")
        check("Tier", bool(tags["tier"]) or None, ", ".join(tags["tier"]) or "no tier (business importance)")
        if tests:
            statuses = [((t.get("testCaseResult") or {}).get("testCaseStatus") or "NotRun") for t in tests]
            last = max(((t.get("testCaseResult") or {}).get("timestamp") or 0) for t in tests)
            failed = [t["name"] for t, s in zip(tests, statuses) if s == "Failed"]
            tests_ok = False if failed else (True if statuses.count("Success") == len(tests) else None)
            check("Data quality tests", tests_ok,
                  f"{statuses.count('Success')}/{len(tests)} pass" + (f", last run {render.ms_to_date(last)}" if last else "")
                  + (f"; failing: {', '.join(failed)}" if failed else ""))
        else:
            check("Data quality tests", None, "no tests")
        ups = lin.get("upstreamEdges") or []
        pipes = sorted({(((e.get("lineageDetails") or {}).get("pipeline") or {}).get("fullyQualifiedName") or "")
                        for e in ups} - {""})
        check("Lineage", bool(ups), f"{len(ups)} upstream edges" + (f" through {', '.join(pipes)}" if pipes else "")
              if ups else "no lineage: origin unknown")
        glossary_cols = sum(1 for x in cols if tag_groups(x.get("tags") or [])["glossary"])
        check("Business glossary", bool(glossary_cols or tags["glossary"]) or None,
              f"{glossary_cols} columns linked to glossary terms" if glossary_cols else "no glossary links")
        dps = names(entity.get("dataProducts"))
        check("Data product", bool(dps) or None, ", ".join(dps) or "not part of a data product")
        sem = datasets_for_table(parts)
        if sem:
            m, ds_name, _ = sem[0]
            tfield = m.datasets[ds_name].time_field
            if tfield:
                expr = m.datasets[ds_name].fields[tfield].expr
                tbl = ".".join(quote_identifier(p) for p in parts)
                try:
                    res = await run_query(call, c, f"SELECT max({expr}) AS latest FROM {tbl}", max_rows=1)
                    latest = res.rows[0][0] if res.rows else None
                    check("Recency", latest is not None, f"latest period in the data: {latest}")
                except ToolError as e:
                    check("Recency", None, f"could not read the data as {c.username}: {str(e).splitlines()[0]}")
        ok, msg = await check_access(c, parts)
        check("Your access", ok, f"{c.username} may query it" if ok else (
            f"could not check: {msg}" if ok is None else f"denied: {msg}; request access at {ACCESS_REQUEST_URL}"))
        passed = sum(1 for x in checks if x["status"] == "pass")
        icon = {"pass": "✅", "warn": "⚠️", "fail": "❌"}
        call.rows = len(checks)
        text = "\n".join([f"## Trust report: {'.'.join(parts)}", f"**{passed}/{len(checks)} checks pass.**", ""]
                         + [f"- {icon[x['status']]} **{x['check']}**: {x['detail']}" for x in checks]
                         + ["", f"Details: {catalog.ui_url('table', fqn)}"])
        return result(text, {"table": ".".join(parts), "passed": passed, "total": len(checks), "checks": checks})


@mcp.tool(title="List business metrics", annotations=READ_ONLY)
async def list_metrics() -> CallToolResult:
    """The governed business metrics of the semantic layer (Apache Ossie), with definitions,
    whether they are quarterly snapshots, and the dimensions each can be grouped and filtered by.
    Use the names with query_metrics."""
    c = caller()
    async with telemetry.call("list_metrics", c.username, c.client_id, {}) as call:
        if not MODELS:
            raise ToolError("no semantic model is loaded on this server")
        out, lines = [], []
        for m in MODELS:
            lines += [f"## Model {m.name}", render.short_text(m.ai_context, 700), ""]
            rows = []
            for x in m.metrics.values():
                base = m.base_for([x])
                dims = [f.name for f in m.dimensions_for(base)]
                out.append({"model": m.name, "metric": x.name, "description": x.description,
                            "snapshot": x.semi_additive, "dataset": base, "dimensions": dims,
                            "guidance": x.ai_context})
                rows.append([x.name, render.short_text(x.description, 120), "snapshot" if x.semi_additive else "additive",
                             ", ".join(dims)])
            lines.append(render.table(["metric", "definition", "over time", "dimensions"], rows, 50))
            lines.append("\nTime dimension `quarter_start_date` also works per year as `quarter_start_date__year`.")
        call.rows = len(out)
        return result("\n".join(lines), {"metrics": out})


class MetricFilter(BaseModel):
    field: str = Field(description="A dimension (e.g. region, eu_member, country_name, quarter_start_date) or a metric name (filters groups, like SQL HAVING).")
    op: Literal["=", "!=", "<", "<=", ">", ">=", "in", "not in", "between", "like", "not like", "contains",
                "is null", "is not null"] = Field("=", description="Comparison.")
    value: str | int | float | bool | None = Field(None, description="Value for =, !=, <, >, like, contains.")
    values: list[str | int | float | bool] | None = Field(None, description="Values for in / not in, or [low, high] for between.")


@mcp.tool(title="Query business metrics (semantic layer)", annotations=READ_ONLY)
async def query_metrics(
    metrics: Annotated[list[str], Field(min_length=1, max_length=8, description="Metric names from list_metrics, e.g. ['developers', 'developers_per_1000_inhabitants'].")],
    dimensions: Annotated[list[str], Field(max_length=4, description="Group by these, e.g. ['region'], ['quarter_start_date'] for a trend, ['quarter_start_date__year'] per year.")] = [],
    filters: Annotated[list[MetricFilter], Field(max_length=10, description="Conditions, e.g. [{'field': 'eu_member', 'op': '=', 'value': true}].")] = [],
    start_date: Annotated[str | None, Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="First day of the period (YYYY-MM-DD).")] = None,
    end_date: Annotated[str | None, Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last day of the period (YYYY-MM-DD).")] = None,
    order_by: Annotated[list[str], Field(max_length=4, description="Output columns to sort by; prefix - for descending, e.g. ['-developers'].")] = [],
    limit: Annotated[int, Field(ge=1, le=1000, description="Maximum rows.")] = 100,
    purpose: Annotated[str | None, Field(description="Optional processing purpose (GDPR purpose limitation), passed to the policy engine.", max_length=40)] = None,
) -> CallToolResult:
    """Answer a business question with governed metric definitions: the semantic layer compiles
    metrics, dimensions and filters into one SQL query and runs it in Trino as you. Snapshot
    metrics are handled correctly (never summed over quarters). Returns the rows, notes, and the
    SQL that ran, so the answer is auditable."""
    c = caller()
    args = {"metrics": metrics, "dimensions": dimensions, "filters": [f.model_dump(exclude_none=True) for f in filters],
            "start_date": start_date, "end_date": end_date, "order_by": order_by, "limit": limit, "purpose": purpose}
    async with telemetry.call("query_metrics", c.username, c.client_id, args) as call:
        model = model_for(metrics)
        limit = min(limit, max_rows_for(c))
        try:
            q = model.compile(metrics, dimensions, [Filter(f.field, f.op, f.value, f.values) for f in filters],
                              start_date, end_date, order_by, limit)
        except SemanticError as e:
            raise ToolError(str(e)) from None
        res = await run_query(call, c, q.sql, purpose=purpose, max_rows=limit)
        as_of = None
        if q.as_of and res.rows and "as_of" in res.columns:
            as_of = res.rows[0][res.columns.index("as_of")]
        head = f"**{', '.join(metrics)}**" + (f" by {', '.join(q.dimensions)}" if q.dimensions else "")
        if as_of:
            head += f" — quarter starting {as_of}"
        text = "\n".join(
            [head, "", render.table(res.columns, res.rows, 100)]
            + ([""] + [f"> {n}" for n in q.notes] if q.notes else [])
            + ["", f"_{stats_line(res, c.username)}; model {model.name}, base dataset {q.base}._",
               "", "```sql", q.sql, "```"])
        return result(text, {"columns": res.columns, "rows": res.rows, "row_count": res.row_count,
                             "truncated": res.truncated, "as_of": as_of, "notes": q.notes, "sql": q.sql,
                             "model": model.name, "trino_query_id": res.query_id})


@mcp.tool(title="Look up dimension values", annotations=READ_ONLY)
async def get_dimension_values(
    dimension: Annotated[str, Field(description="A dimension from list_metrics, e.g. country_name, region, license_family, language, economy_name.", max_length=100)],
    search: Annotated[str | None, Field(description="Only values containing this text (case-insensitive).", max_length=100)] = None,
    limit: Annotated[int, Field(ge=1, le=500, description="Maximum values.")] = 100,
) -> CallToolResult:
    """The distinct values of a dimension (read in Trino as you), to get filter values exactly right,
    e.g. the spelling of a country or the license families."""
    c = caller()
    async with telemetry.call("get_dimension_values", c.username, c.client_id,
                              {"dimension": dimension, "search": search, "limit": limit}) as call:
        if not MODELS:
            raise ToolError("no semantic model is loaded on this server")
        last: Exception | None = None
        for model in MODELS:
            try:
                sql, ref = model.compile_values(dimension, search, min(limit, max_rows_for(c)))
                break
            except SemanticError as e:
                last = e
        else:
            raise ToolError(str(last)) from None
        res = await run_query(call, c, sql, max_rows=limit)
        values = [r[0] for r in res.rows]
        text = (f"**{len(values)} values of {ref.alias}**" + (f" containing “{search}”" if search else "") + ":\n\n"
                + ", ".join(render.cell(v) for v in values))
        return result(text, {"dimension": ref.alias, "values": values, "truncated": res.truncated, "sql": sql})


@mcp.tool(title="Run a read-only SQL query", annotations=READ_ONLY)
async def run_sql(
    sql: Annotated[str, Field(description="One Trino SQL statement: SELECT, WITH, SHOW, DESCRIBE, EXPLAIN, VALUES or TABLE. "
                                          "Name tables catalog.schema.table.", max_length=20000)],
    limit: Annotated[int, Field(ge=1, le=1000, description="Maximum rows returned.")] = 100,
    purpose: Annotated[str | None, Field(description="Optional processing purpose (GDPR purpose limitation), passed to the policy engine.", max_length=40)] = None,
) -> CallToolResult:
    """Run one read-only Trino SQL statement as you. The policy engine applies your access, row
    filters and column masks. Prefer query_metrics for business figures; use this for exploration,
    detail rows and questions the metrics do not cover. Statements that change anything are refused."""
    c = caller()
    async with telemetry.call("run_sql", c.username, c.client_id, {"sql": sql, "limit": limit, "purpose": purpose}) as call:
        try:
            kind = check_read_only(sql)
        except UnsafeSQL as e:
            raise ToolError(f"refused: {e}") from None
        limit = min(limit, max_rows_for(c))
        res = await run_query(call, c, sql.strip().rstrip(";"), purpose=purpose, max_rows=limit)
        more = f"\n\n_Only the first {limit} rows are shown; add filters or aggregate for the rest._" if res.truncated else ""
        text = (f"**{res.row_count} row{'s' if res.row_count != 1 else ''}** ({kind}){more}\n\n"
                + render.table(res.columns, res.rows, 100) + f"\n\n_{stats_line(res, c.username)}._")
        return result(text, {"columns": res.columns, "types": res.types, "rows": res.rows, "row_count": res.row_count,
                             "truncated": res.truncated, "trino_query_id": res.query_id})


def _ontology_mermaid(doc: dict) -> str:
    concepts = doc.get("concepts") or []
    entity = {x["name"] for x in concepts if x.get("type") == "EntityType"}
    lines = ["classDiagram"]
    for x in concepts:
        if x.get("type") != "EntityType":
            continue
        attrs = []
        for r in x.get("relationships") or []:
            roles = [ro.get("concept") for ro in r.get("roles") or [] if isinstance(ro, dict)]
            if not roles:
                attrs.append(f"    +{r['name']} : flag")
            elif roles[0] not in entity:
                attrs.append(f"    +{r['name']} : {roles[0]}")
        lines.append(f"  class {x['name']} {{" if attrs else f"  class {x['name']}")
        if attrs:
            lines += attrs + ["  }"]
        for parent in x.get("extends") or []:
            if parent in entity:
                lines.append(f"  {parent} <|-- {x['name']}")
        for r in x.get("relationships") or []:
            roles = [ro.get("concept") for ro in r.get("roles") or [] if isinstance(ro, dict)]
            if roles and roles[0] in entity:
                lines.append(f"  {x['name']} --> {roles[0]} : {r['name']}")
    return "\n".join(lines)


@mcp.tool(title="Explore the business ontology", annotations=READ_ONLY)
async def explore_ontology(
    concept: Annotated[str | None, Field(description="A concept name (e.g. EconomyQuarter, EuropeanCountry, LicenseFamily); leave empty for the overview.", max_length=100)] = None,
) -> CallToolResult:
    """The business concepts behind the data (Apache Ossie ontology, also published as OWL and in
    OpenMetadata): what each concept means, how concepts relate (in plain sentences), the glossary
    term it maps to, and which tables and columns hold it."""
    c = caller()
    async with telemetry.call("explore_ontology", c.username, c.client_id, {"concept": concept}) as call:
        if not ONTOLOGIES:
            raise ToolError("no ontology is loaded on this server")
        name, onto = next(iter(ONTOLOGIES.items()))
        doc = onto["doc"]
        concepts = {x["name"]: x for x in doc.get("concepts") or []}
        if not concept:
            rows = [[x["name"], x.get("type", ""), render.short_text(x.get("description"), 120)]
                    for x in concepts.values() if x.get("type") == "EntityType"]
            mermaid = _ontology_mermaid(doc)
            call.rows = len(rows)
            text = "\n".join([f"## Ontology {name}", render.short_text(doc.get("description"), 500), "",
                              render.table(["concept", "kind", "meaning"], rows, 50), "", "```mermaid", mermaid, "```",
                              "", "Ask for one concept to see its relationships, glossary term and where it lives in the data."])
            return result(text, {"ontology": name, "concepts": [
                {"name": x["name"], "type": x.get("type"), "description": x.get("description", "")} for x in concepts.values()],
                "mermaid": mermaid})
        match = next((k for k in concepts if k.lower() == concept.strip().lower()), None)
        if not match:
            raise ToolError(f"unknown concept {concept}; concepts: {', '.join(concepts)}")
        x = concepts[match]
        rels = []
        for r in x.get("relationships") or []:
            roles = [ro.get("concept") for ro in r.get("roles") or [] if isinstance(ro, dict)]
            rels.append({"name": r["name"], "target": roles[0] if roles else None,
                         "multiplicity": r.get("multiplicity"), "sentence": (r.get("verbalizes") or [""])[0],
                         "description": r.get("description", ""),
                         "glossary_term": (r.get("annotations") or {}).get("om:glossaryTerm")})
        data: dict[str, Any] = {"ontology": name, "concept": match, "type": x.get("type"),
                                "description": x.get("description", ""), "extends": x.get("extends") or [],
                                "identified_by": x.get("identify_by") or [], "relationships": rels,
                                "annotations": x.get("annotations") or {}}
        lines = [f"## {match} ({x.get('type')})", render.short_text(x.get("description"), 600)]
        if x.get("extends"):
            lines.append(f"Is a kind of: {', '.join(x['extends'])}.")
        if x.get("identify_by"):
            lines.append(f"Identified by: {', '.join(x['identify_by'])}.")
        if rels:
            lines += ["", "### Facts"] + [f"- {r['sentence'] or r['name']}"
                                          + (f" (glossary {r['glossary_term']})" if r["glossary_term"] else "") for r in rels]
        term_fqn = (x.get("annotations") or {}).get("om:glossaryTerm")
        if term_fqn and catalog.configured:
            try:
                term = await catalog.glossary_term(term_fqn)
                if term:
                    data["glossary"] = {"fqn": term_fqn, "description": term.get("description", ""),
                                        "synonyms": term.get("synonyms") or []}
                    lines += ["", f"### Glossary {term_fqn}", render.short_text(term.get("description"), 500)]
            except CatalogError:
                pass
        others = {k: v for k, v in (x.get("annotations") or {}).items() if k != "om:glossaryTerm"}
        if others:
            lines.append("Matches public vocabularies: " + ", ".join(f"{k} {v}" for k, v in others.items()))
        # From the Ossie mapping, the file that also binds the concepts in OpenMetadata (whose
        # ontology API wants edit rights even to list concepts, which this server's bot has not).
        where = concept_locations(MAPPINGS.get(name) or {}, match, MODELS)
        if where:
            data["bindings"] = where
            lines += ["", "### Where it lives in the data"] + [
                f"- `{w['table']}`: " + ", ".join(f"{k['column']} ({k['relationship']})" for k in w["columns"])
                for w in where]
        call.rows = len(rels)
        return result("\n".join(lines), data)


@mcp.tool(title="List data products", annotations=READ_ONLY)
async def list_data_products() -> CallToolResult:
    """The platform's data products (curated, owned sets of tables), with owners and domain, their
    tables, whether YOU may query each table (checked in Trino as you) and how to request access."""
    c = caller()
    async with telemetry.call("list_data_products", c.username, c.client_id, {}) as call:
        try:
            products = await catalog.data_products()
            tables = await asyncio.gather(*(catalog.data_product_tables(p["fullyQualifiedName"]) for p in products))
        except CatalogError as e:
            raise catalog_error(e) from None
        sem = asyncio.Semaphore(3)

        async def access(fqn: str) -> tuple[str, bool]:
            tp = catalog.trino_parts(fqn)
            if not tp:
                return fqn, False
            async with sem:
                ok, _ = await check_access(c, tp)
            return ".".join(tp), bool(ok)

        out, lines = [], [f"## Data products ({len(products)})"]
        for p, tfqns in zip(products, tables):
            checked = await asyncio.gather(*(access(t) for t in tfqns))
            readable = sum(1 for _, ok in checked if ok)
            item = {"fqn": p["fullyQualifiedName"], "name": p.get("displayName") or p["name"],
                    "description": render.short_text(p.get("description"), 400), "owners": names(p.get("owners")),
                    "domains": names(p.get("domains")), "tables": [{"table": t, "you_can_query": ok} for t, ok in checked],
                    "url": catalog.ui_url("dataProduct", p["fullyQualifiedName"])}
            out.append(item)
            lines += ["", f"### {item['name']}", item["description"],
                      f"Owners: {', '.join(item['owners']) or '–'} · Domain: {', '.join(item['domains']) or '–'} · {item['url']}",
                      f"You can query **{readable}/{len(checked)}** tables"
                      + ("" if readable == len(checked) else f"; request access at {ACCESS_REQUEST_URL}") + ":"]
            lines += [f"- {'✅' if ok else '🔒'} `{t}`" for t, ok in checked]
        call.rows = len(out)
        return result("\n".join(lines), {"data_products": out, "access_request_url": ACCESS_REQUEST_URL})


# ---------------------------------------------------------------------------
# resources
# ---------------------------------------------------------------------------

GUIDE = f"""# EU Sovereign Data Platform: MCP server guide

This server gives AI assistants governed, read-only access to the platform.

## Governance
- You sign in with the platform's own identity provider (Keycloak, OAuth 2.1 with PKCE). The AI
  client never sees your password; it gets a short-lived token for this server only.
- Queries run in Trino **as you**. The policy engine (Open Policy Agent) checks every table and
  column: roles, approved data-product access requests, purpose binding, column masks.
- The server never writes, never passes your token on, and logs every call (audit + Langfuse).

## Tools
- whoami: your identity, visible catalogs and limits.
- search_catalog, describe_table, get_lineage, data_trust_report: the OpenMetadata catalog.
- list_metrics, query_metrics, get_dimension_values: the semantic layer (Apache Ossie).
- explore_ontology: business concepts, their relations and where they live in the data.
- list_data_products: curated data products and your access.
- run_sql: one read-only Trino statement.

## Data
The demo data is the GitHub Innovation Graph (CC0): open-source activity per European economy
per quarter. Counts are quarterly snapshots; never add them up over quarters.

More: {DOCS_URL}
"""


@mcp.resource("platform://guide", name="guide", title="How to use this server", mime_type="text/markdown",
              description="Governance, tools and data of the EU Sovereign Data Platform MCP server.")
def guide_resource() -> str:
    return GUIDE


@mcp.resource("platform://semantic-model", name="semantic-model", title="Semantic model (Apache Ossie)",
              mime_type="application/yaml", description="The governed metric definitions behind query_metrics.")
def semantic_model_resource() -> str:
    return "\n---\n".join(m.source_text for m in MODELS) or "# no semantic model loaded\n"


@mcp.resource("platform://ontology", name="ontology", title="Business ontology (Apache Ossie)",
              mime_type="application/yaml", description="Concepts and relations behind the data, as used by explore_ontology.")
def ontology_resource() -> str:
    return "\n---\n".join(o["text"] for o in ONTOLOGIES.values()) or "# no ontology loaded\n"


# ---------------------------------------------------------------------------
# prompts
# ---------------------------------------------------------------------------


@mcp.prompt(title="Quarterly briefing on open source in Europe",
            description="A management briefing from the governed metrics, with the SQL behind every figure.")
def quarterly_briefing(focus: str = "Europe as a whole") -> str:
    return (f"Write a one-page quarterly briefing on open-source activity on GitHub, focused on {focus}. "
            "Use the platform tools: list_metrics first, then query_metrics for (1) developers and "
            "developers_per_1000_inhabitants in the latest quarter by country (top 10), (2) the trend of "
            "eu27_developers by quarter_start_date__year, (3) permissive_license_share_pct by quarter, and "
            "(4) the EU versus other economies with economy_developers. State the quarter of every figure, "
            "explain snapshot metrics correctly, and end with the SQL of each query in an appendix.")


@mcp.prompt(title="Explain a dataset", description="Explain a table for a business user, and whether to trust it.")
def explain_table(table: str = "gold.dfu_opensource_usage_gold.mart_oss_country_quarter") -> str:
    return (f"Explain the table {table} to a business user. Use describe_table, data_trust_report and get_lineage "
            "(render its Mermaid diagram). Cover: what one row means, the most important columns and their "
            "business terms, who owns it, where the data comes from, whether it can be trusted and why, and "
            "whether I can query it. Finish with three questions it can answer, each with a query_metrics or run_sql call.")


@mcp.prompt(title="Tour of the platform", description="What this governed data platform offers, shown live.")
def platform_tour() -> str:
    return ("Give me a short, live tour of this data platform. Call whoami, list_data_products, list_metrics and "
            "explore_ontology (render its Mermaid diagram), then answer one real question with query_metrics: which "
            "five European countries have the most open-source developers per 1,000 inhabitants in the latest quarter? "
            "Explain along the way how governance works (sign-in, policies as me, audit).")


# ---------------------------------------------------------------------------
# HTTP app
# ---------------------------------------------------------------------------


@mcp.custom_route("/healthz", methods=["GET"], include_in_schema=False)
async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "version": __version__, "models": [m.name for m in MODELS],
                         "ontologies": list(ONTOLOGIES), "mappings": list(MAPPINGS), "catalog": catalog.configured})


@mcp.custom_route("/.well-known/oauth-protected-resource", methods=["GET"], include_in_schema=False)
async def protected_resource_root(request: Request) -> JSONResponse:
    """RFC 9728 metadata at the host root too, for clients that look there first."""
    return JSONResponse({
        "resource": settings.resource_url,
        "authorization_servers": [settings.authorization_server],
        "scopes_supported": [settings.required_scope],
        "bearer_methods_supported": ["header"],
        "resource_name": "EU Sovereign Data Platform",
        "resource_documentation": DOCS_URL,
    }, headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=300"})


class ScopeChallenge:
    """Add scope="mcp" to the 401/403 challenge (WWW-Authenticate). MCP clients request the
    scopes the challenge names, else those of the resource metadata; Keycloak puts the MCP
    audience in the token only when scope mcp is requested."""

    def __init__(self, app: Any, scope: str) -> None:
        self.app = app
        self.hint = f', scope="{scope}"'.encode()

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_scope(message: dict) -> None:
            if message["type"] == "http.response.start" and message["status"] in (401, 403):
                message = {**message, "headers": [
                    (k, v + self.hint if k.lower() == b"www-authenticate" and v.startswith(b"Bearer ")
                     and b"scope=" not in v else v) for k, v in message.get("headers") or []]}
            await send(message)

        await self.app(scope, receive, send_with_scope)


app = mcp.streamable_http_app(
    json_response=True,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(settings.allowed_hosts),
        allowed_origins=list(settings.allowed_origins),
    ),
)
# Bearer tokens, no cookies: any origin may call (browser-based MCP clients need CORS).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id", "Mcp-Protocol-Version", "WWW-Authenticate"],
    max_age=600,
)
app.add_middleware(ScopeChallenge, scope=settings.required_scope)
