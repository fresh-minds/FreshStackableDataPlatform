#!/usr/bin/env python3
"""Smoke test of the platform MCP server with a real access token (from oauth_token.py).

Lists tools, resources and prompts, calls every tool and checks the expected
refusals (write SQL, two statements, a metric query that would add up
quarterly snapshots). Exits non-zero when something is off.

    python3 smoke.py /path/token.jwt
    python3 smoke.py /path/token.jwt --url=https://platform.eu-sovereigndataplatform.com/mcp --show

The token is for one person: results follow that person's access. As demo
(the public demo account) every DFU table is readable; for a person without
grants, the data calls are expected to be denied (use --expect-denied).
Mind the demo fair-use limit (30 calls a minute per AI client).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TABLE = "gold.dfu_opensource_usage_gold.mart_oss_country_quarter"
# (tool, arguments, expected: "ok" | "error" | "data" = ok unless --expect-denied)
CALLS = [
    ("whoami", {}, "ok"),
    ("list_metrics", {}, "ok"),
    ("query_metrics", {"metrics": ["developers_per_1000_inhabitants"], "dimensions": ["country_name"],
                       "order_by": ["-developers_per_1000_inhabitants"], "limit": 3}, "data"),
    ("query_metrics", {"metrics": ["eu27_developers"], "dimensions": ["quarter_start_date__year"]}, "data"),
    ("query_metrics", {"metrics": ["git_pushes", "developers"], "dimensions": ["region"]}, "error"),
    ("get_dimension_values", {"dimension": "license_family"}, "data"),
    ("search_catalog", {"query": "license", "limit": 3}, "ok"),
    ("describe_table", {"table": TABLE}, "ok"),
    ("get_lineage", {"table": TABLE, "upstream_depth": 2, "downstream_depth": 1}, "ok"),
    ("data_trust_report", {"table": TABLE}, "ok"),
    ("explore_ontology", {}, "ok"),
    ("explore_ontology", {"concept": "EconomyQuarter"}, "ok"),
    ("list_data_products", {}, "ok"),
    ("run_sql", {"sql": f"SELECT country_name, developers FROM {TABLE} ORDER BY developers DESC", "limit": 3}, "data"),
    ("run_sql", {"sql": f"DROP TABLE {TABLE}"}, "error"),
    ("run_sql", {"sql": "SELECT 1; SELECT 2"}, "error"),
]


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("token_file")
    ap.add_argument("--url", default="https://platform.eu-sovereigndataplatform.com/mcp")
    ap.add_argument("--expect-denied", action="store_true", help="the person has no access to the DFU data")
    ap.add_argument("--show", action="store_true", help="print the start of every answer")
    a = ap.parse_args()
    token = open(a.token_file).read().strip()
    failures = 0
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=120)
    async with Client(streamable_http_client(a.url, http_client=http)) as c:
        tools = {t.name for t in (await c.list_tools()).tools}
        resources = [str(r.uri) for r in (await c.list_resources()).resources]
        prompts = [p.name for p in (await c.list_prompts()).prompts]
        print(f"{len(tools)} tools, resources {resources}, prompts {prompts}")
        untested = tools - {name for name, _, _ in CALLS}
        if untested:
            print(f"  note: no smoke call for {sorted(untested)}")
        for name, args, expected in CALLS:
            if expected == "data":
                expected = "error" if a.expect_denied else "ok"
            t0 = time.monotonic()
            r = await c.call_tool(name, args)
            got = "error" if r.is_error else "ok"
            text = r.content[0].text if r.content else ""
            ok = got == expected
            failures += not ok
            print(f"{'PASS' if ok else 'FAIL'} {name} {json.dumps(args)[:80]} -> {got} ({time.monotonic() - t0:.1f}s)")
            if a.show or not ok:
                print("    " + text[:400].replace("\n", "\n    "))
        guide = await c.read_resource("platform://guide")
        prompt = await c.get_prompt("platform_tour", {})
        print(f"PASS resource platform://guide ({len(guide.contents[0].text)} chars), prompt platform_tour "
              f"({len(prompt.messages)} message)")
    print("all passed" if not failures else f"{failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
