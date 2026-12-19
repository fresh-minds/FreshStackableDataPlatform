"""OpenMetadata, read with the server's own read-only bot (role ReadOnly).

Catalog metadata (descriptions, owners, tags, lineage, tests, glossary,
ontology) is visible to every platform user in OpenMetadata, so one
read-only identity serves everyone. Data itself is never read here: that is
Trino, as the person (warehouse.py).
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote

import httpx

from .config import Settings

LOG = logging.getLogger("platform_mcp.catalog")

SEARCH_INDEXES = {
    "any": "all",
    "table": "table_search_index",
    "column": "column_search_index",
    "data_product": "data_product_search_index",
    "glossary_term": "glossary_term_search_index",
    "dashboard": "dashboard_search_index",
    "pipeline": "pipeline_search_index",
}
TABLE_FIELDS = "columns,owners,tags,domains,dataProducts,extension,testSuite,usageSummary,tableConstraints,followers,votes"


class CatalogError(Exception):
    pass


class Catalog:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._client: httpx.AsyncClient | None = None
        self._cache: dict[str, tuple[float, Any]] = {}

    @property
    def configured(self) -> bool:
        return bool(self.s.om_token)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=f"{self.s.om_url}/api/v1",
                headers={"Authorization": f"Bearer {self.s.om_token}", "Accept": "application/json"},
                timeout=httpx.Timeout(20.0, connect=5.0),
            )
        return self._client

    async def get(self, path: str, *, ttl: float = 0, ok404: bool = False, **params: Any) -> Any:
        if not self.configured:
            raise CatalogError("the catalog is not connected (no OpenMetadata token configured)")
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        if ttl:
            hit = self._cache.get(key)
            if hit and hit[0] > time.monotonic():
                return hit[1]
        try:
            r = await self._http().get(path, params={k: v for k, v in params.items() if v is not None})
        except httpx.HTTPError as e:
            LOG.warning("OpenMetadata unreachable: %s", e)
            raise CatalogError("the catalog (OpenMetadata) is not reachable right now") from None
        if r.status_code == 404 and ok404:
            return None
        if r.status_code >= 400:
            LOG.warning("OpenMetadata %s %s -> %s %s", "GET", path, r.status_code, r.text[:200])
            if r.status_code == 404:
                raise CatalogError("not found in the catalog")
            raise CatalogError(f"the catalog answered HTTP {r.status_code}")
        data = r.json()
        if ttl:
            if len(self._cache) > 500:
                self._cache.clear()
            self._cache[key] = (time.monotonic() + ttl, data)
        return data

    # -------------------------------------------------------------- naming
    def table_fqn(self, trino_parts: list[str]) -> str:
        return ".".join([self.s.om_trino_service, *trino_parts])

    def trino_parts(self, fqn: str) -> list[str] | None:
        parts = fqn.split(".")
        if len(parts) == 4 and parts[0] == self.s.om_trino_service:
            return parts[1:]
        return None

    def ui_url(self, kind: str, fqn: str) -> str:
        return f"{self.s.om_ui_url}/{kind}/{quote(fqn, safe='')}"

    # ------------------------------------------------------------- queries
    async def search(self, query: str, entity_type: str = "any", limit: int = 10) -> dict:
        index = SEARCH_INDEXES.get(entity_type, "all")
        return await self.get("/search/query", q=query or "*", index=index, size=limit, deleted="false", ttl=30)

    async def table(self, fqn: str) -> dict | None:
        return await self.get(f"/tables/name/{quote(fqn, safe='')}", fields=TABLE_FIELDS, ok404=True, ttl=60)

    async def lineage(self, fqn: str, upstream: int, downstream: int) -> dict:
        return await self.get(f"/lineage/table/name/{quote(fqn, safe='')}",
                              upstreamDepth=upstream, downstreamDepth=downstream, ttl=60)

    async def tests(self, fqn: str) -> list[dict]:
        link = f"<#E::table::{fqn}>"
        data = await self.get("/dataQuality/testCases/search/list", entityLink=link, includeAllTests="true",
                              fields="testCaseResult,testDefinition", limit=200, ttl=60)
        return data.get("data") or []

    async def data_products(self) -> list[dict]:
        data = await self.get("/dataProducts", limit=100, fields="owners,domains,experts", ttl=120)
        return data.get("data") or []

    async def data_product_tables(self, fqn: str) -> list[str]:
        out, offset = [], 0
        while True:
            page = await self.get(f"/dataProducts/name/{quote(fqn, safe='')}/assets", limit=500, offset=offset, ttl=120)
            items = page.get("data") or []
            out += [a["fullyQualifiedName"] for a in items if a.get("type") == "table"]
            if len(items) < 500:
                return out
            offset += 500

    async def glossary_term(self, fqn: str) -> dict | None:
        return await self.get(f"/glossaryTerms/name/{quote(fqn, safe='')}", fields="synonyms,relatedTerms",
                              ok404=True, ttl=300)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
