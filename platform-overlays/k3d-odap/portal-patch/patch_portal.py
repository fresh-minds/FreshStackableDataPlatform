#!/usr/bin/env python3
"""Surgically adds nao, LiteLLM, and Langfuse embed pages, sidebar rail links,
+New shortcut, and homepage tiles to the live ODAP Portal static bundle, and
removes the Trino tile, the Multica/Nanitics pages, the business personas and
Power BI, points /access-request/ at the data-product request page of
om-access-bridge, adds /semantic-layer/ (the DFU ontology and metrics page),
and removes the UWV branding left over from the original project."""

import json
import os
import pathlib
import re
import shutil

ROOT = pathlib.Path("/html")

# 1. Generate /embed/{nao,litellm,langfuse}/index.html from /embed/superset/index.html
superset_html = (ROOT / "embed" / "superset" / "index.html").read_text(encoding="utf-8")

EMBEDS = [
    {
        "id": "nao",
        "title": "nao Analytics Agent",
        "subtitle": "Natural-language → SQL chat over Trino gold & silver",
        "type": "query",
        "public_url": "https://nao.eu-sovereigndataplatform.com/",
        "local_url": "https://nao.odap.local:8443/",
    },
    {
        "id": "litellm",
        "title": "LiteLLM AI Gateway",
        "subtitle": "OpenAI-compatible LLM router & Admin UI connected to Ollama + Langfuse",
        "type": "pipeline",
        "public_url": "https://litellm.eu-sovereigndataplatform.com/ui",
        "local_url": "https://litellm.odap.local:8443/ui",
    },
    {
        "id": "langfuse",
        "title": "Langfuse LLM Observability",
        "subtitle": "Traces, generations, latency & token analytics for LiteLLM and agents",
        "type": "dashboard",
        "public_url": "https://langfuse.eu-sovereigndataplatform.com/",
        "local_url": "https://langfuse.odap.local:8443/",
    },
]

def deactivate_superset(page):
    """The template is Superset's own page: its rail marks Dashboarding and the
    Superset link as the current page."""
    # The Dashboarding link still points at Power BI here; step 6 re-points it.
    page = re.sub(r'<a class="rail-link rail-link--active"(?=[^>]*data-section="dashboarding")',
                  '<a class="rail-link"', page)
    return page.replace('class="rail-sublink rail-sublink--active" href="/embed/superset/"',
                        'class="rail-sublink" href="/embed/superset/"')


for e in EMBEDS:
    out_dir = ROOT / "embed" / e["id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    page = superset_html
    page = page.replace("Apache Superset", e["title"])
    page = page.replace("https://superset.eu-sovereigndataplatform.com/", e["public_url"])
    page = page.replace("https://superset.eu-sovereigndataplatform.com", e["public_url"].rstrip("/"))
    page = page.replace('"key":"embed:superset"', f'"key":"embed:{e["id"]}"')
    page = page.replace('"service":"superset"', f'"service":"{e["id"]}"')
    page = page.replace('"type":"dashboard"', f'"type":"{e["type"]}"')
    page = page.replace(
        '"subtitle":"Dashboards and SQL Lab — primary UI for most end users."',
        f'"subtitle":"{e["subtitle"]}"',
    )
    # Only the page's own record: a bare '"/embed/superset/"' also matched the
    # rail, which then sent "Superset" to this page (fixed 2026-12-16).
    page = page.replace('"href":"/embed/superset/"', f'"href":"/embed/{e["id"]}/"')
    page = page.replace('class="embed-service-icon" src="/icons/brand/superset.svg"',
                        f'class="embed-service-icon" src="/icons/brand/{e["id"]}.svg"')
    page = deactivate_superset(page)

    # Auto-switch iframe src + fallback link when accessed on *.odap.local
    host_switch = f"""<script>
(function(){{
  if (window.location.hostname.endsWith('.odap.local')) {{
    var f = document.getElementById('embed-frame');
    if (f) f.src = {e["local_url"]!r};
    var btns = document.querySelectorAll('a[href*=".eu-sovereigndataplatform.com"]');
    for (var i = 0; i < btns.length; i++) {{
      if (btns[i].href.indexOf('{e["id"]}.eu-sovereigndataplatform.com') !== -1) {{
        btns[i].href = {e["local_url"]!r};
      }}
    }}
  }}
}})();
</script></body>"""
    page = page.replace("</body>", host_switch, 1)
    (out_dir / "index.html").write_text(page, encoding="utf-8")

    # Also create /go/<id>/index.html redirect fallback
    go_dir = ROOT / "go" / e["id"]
    go_dir.mkdir(parents=True, exist_ok=True)
    (go_dir / "index.html").write_text(
        f'<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=/embed/{e["id"]}/"></head><body><a href="/embed/{e["id"]}/">Open {e["title"]}</a></body></html>',
        encoding="utf-8",
    )

# 2. Inject simple SVG icons for nao, litellm, langfuse under /icons/brand/
ICONS_DIR = ROOT / "icons" / "brand"
ICONS_DIR.mkdir(parents=True, exist_ok=True)
(ICONS_DIR / "nao.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 10h.01M12 10h.01M16 10h.01"/></svg>',
    encoding="utf-8",
)
(ICONS_DIR / "litellm.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#6366f1" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
    encoding="utf-8",
)
(ICONS_DIR / "langfuse.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>',
    encoding="utf-8",
)

# 3. Patch navigation rail, +New menu, and EMBED_MAP across all HTML files
AI_RAIL = (
    ' <a class="rail-link" href="/embed/nao/" title="AI &amp; Agents" data-section="ai-agents">'
    ' <span class="rail-icon" aria-hidden="true">'
    ' <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 10h.01M12 10h.01M16 10h.01"/></svg>'
    ' </span> <span class="rail-label">AI &amp; Agents</span> </a>'
    ' <div class="rail-sublist" data-parent="ai-agents">'
    ' <a class="rail-sublink" href="/embed/nao/" title="nao Analytics Chat" data-subsection="nao">'
    ' <span class="rail-sublink-bullet" aria-hidden="true"></span> <span class="rail-label"> nao Chat </span> </a>'
    '<a class="rail-sublink" href="/embed/litellm/" title="LiteLLM Gateway" data-subsection="litellm">'
    ' <span class="rail-sublink-bullet" aria-hidden="true"></span> <span class="rail-label"> LiteLLM </span> </a>'
    '<a class="rail-sublink" href="/embed/langfuse/" title="Langfuse Observability" data-subsection="langfuse">'
    ' <span class="rail-sublink-bullet" aria-hidden="true"></span> <span class="rail-label"> Langfuse </span> </a>'
    ' </div>'
)

NEW_MENU_ITEM = (
    '<a class="topbarv2-item" href="/embed/nao/">'
    ' <span class="topbarv2-item-icon" data-color="query">AI</span>'
    ' <span class="topbarv2-item-text"><b>Ask nao</b><em>Natural-language → SQL chat</em></span> </a> '
)

DASH_END_ANCHOR = '<span class="rail-label"> Superset  </span> </a> </div>'
CREATE_PANEL_ANCHOR = '<div class="topbarv2-panel topbarv2-panel--right" role="menu"> '

patched_count = 0
for html_path in ROOT.rglob("*.html"):
    if html_path.name == "dbt-docs.html":
        continue
    txt = html_path.read_text(encoding="utf-8")
    orig = txt
    if DASH_END_ANCHOR in txt and 'data-section="ai-agents"' not in txt:
        rail = AI_RAIL
        page_id = html_path.parent.name if html_path.parent.parent == ROOT / "embed" else None
        if page_id in ("nao", "litellm", "langfuse"):  # highlight the current page
            rail = rail.replace('class="rail-link" href="/embed/nao/"', 'class="rail-link rail-link--active" href="/embed/nao/"', 1)
            rail = rail.replace(f'class="rail-sublink" href="/embed/{page_id}/"',
                                f'class="rail-sublink rail-sublink--active" href="/embed/{page_id}/"', 1)
        txt = txt.replace(DASH_END_ANCHOR, DASH_END_ANCHOR + rail, 1)
    if CREATE_PANEL_ANCHOR in txt and '<b>Ask nao</b>' not in txt:
        txt = txt.replace(CREATE_PANEL_ANCHOR, CREATE_PANEL_ANCHOR + NEW_MENU_ITEM, 1)
    if "'spark': 'spark'" in txt and "'nao': 'nao'" not in txt:
        txt = txt.replace(
            "'spark': 'spark'",
            "'spark': 'spark',\n          'nao': 'nao',\n          'litellm': 'litellm',\n          'langfuse': 'langfuse'",
        )
    if txt != orig:
        html_path.write_text(txt, encoding="utf-8")
        patched_count += 1

# 4. Add AI & Agents category section to homepage (/index.html)
idx_path = ROOT / "index.html"
idx_txt = idx_path.read_text(encoding="utf-8")
BI_ANCHOR = '<article class="v2-cat" data-astro-cid-4ncuyada> <header class="v2-cat-head" data-astro-cid-4ncuyada> <h3 data-astro-cid-4ncuyada>BI &amp; Analytics</h3>'
AI_CAT = (
    '<article class="v2-cat" data-astro-cid-4ncuyada>'
    ' <header class="v2-cat-head" data-astro-cid-4ncuyada>'
    ' <h3 data-astro-cid-4ncuyada>AI &amp; Agents</h3>'
    ' <span data-astro-cid-4ncuyada>Agentic BI chat, LLM gateway, and trace observability</span>'
    ' </header>'
    ' <div class="v2-cat-grid" data-astro-cid-4ncuyada>'
    ' <a class="v2-tile" href="/embed/nao/" data-type="query" data-astro-cid-kv2muwof>'
    ' <span class="v2-tile-brand" aria-hidden="true" data-astro-cid-kv2muwof><img src="/icons/brand/nao.svg" alt="" width="24" height="24" loading="lazy" data-astro-cid-kv2muwof></span>'
    ' <span class="v2-tile-body" data-astro-cid-kv2muwof><span class="v2-tile-row" data-astro-cid-kv2muwof><span class="v2-tile-title" data-astro-cid-kv2muwof>nao</span></span>'
    ' <span class="v2-tile-subtitle" data-astro-cid-kv2muwof>Natural-language → SQL chat (Trino)</span>'
    ' <span class="v2-tile-meta" data-astro-cid-kv2muwof><span class="v2-type-chip" data-type="query" data-astro-cid-kv2muwof>agent</span></span></span></a>'
    ' <a class="v2-tile" href="/embed/litellm/" data-type="pipeline" data-astro-cid-kv2muwof>'
    ' <span class="v2-tile-brand" aria-hidden="true" data-astro-cid-kv2muwof><img src="/icons/brand/litellm.svg" alt="" width="24" height="24" loading="lazy" data-astro-cid-kv2muwof></span>'
    ' <span class="v2-tile-body" data-astro-cid-kv2muwof><span class="v2-tile-row" data-astro-cid-kv2muwof><span class="v2-tile-title" data-astro-cid-kv2muwof>LiteLLM</span></span>'
    ' <span class="v2-tile-subtitle" data-astro-cid-kv2muwof>Local Ollama (GB10 GPU) AI Gateway</span>'
    ' <span class="v2-tile-meta" data-astro-cid-kv2muwof><span class="v2-type-chip" data-type="pipeline" data-astro-cid-kv2muwof>gateway</span></span></span></a>'
    ' <a class="v2-tile" href="/embed/langfuse/" data-type="dashboard" data-astro-cid-kv2muwof>'
    ' <span class="v2-tile-brand" aria-hidden="true" data-astro-cid-kv2muwof><img src="/icons/brand/langfuse.svg" alt="" width="24" height="24" loading="lazy" data-astro-cid-kv2muwof></span>'
    ' <span class="v2-tile-body" data-astro-cid-kv2muwof><span class="v2-tile-row" data-astro-cid-kv2muwof><span class="v2-tile-title" data-astro-cid-kv2muwof>Langfuse</span></span>'
    ' <span class="v2-tile-subtitle" data-astro-cid-kv2muwof>LLM trace &amp; agent observability</span>'
    ' <span class="v2-tile-meta" data-astro-cid-kv2muwof><span class="v2-type-chip" data-type="dashboard" data-astro-cid-kv2muwof>traces</span></span></span></a>'
    ' </div> </article> '
)
if BI_ANCHOR in idx_txt and '>AI &amp; Agents</h3>' not in idx_txt:
    idx_txt = idx_txt.replace(BI_ANCHOR, AI_CAT + BI_ANCHOR, 1)
    idx_path.write_text(idx_txt, encoding="utf-8")

# 5. Remove Trino from the homepage and drop Multica + Nanitics (2026-12-13).
#    Trino has no public host behind Caddy, so its tile and pages led to a TLS
#    error. The learning labs still say "Open Trino": /go/trino/ and
#    /embed/trino/ now open Superset, whose SQL Lab queries the same Trino.
#    Multica and Nanitics were removed from the platform altogether.

TRINO_TILE = re.compile(r'<a class="v2-tile" href="/embed/trino/".*?</a>', re.S)
idx_txt = idx_path.read_text(encoding="utf-8")
idx_txt, n_tiles = TRINO_TILE.subn("", idx_txt)
assert n_tiles == 1, f"expected one Trino tile on the homepage, found {n_tiles}"
idx_path.write_text(idx_txt, encoding="utf-8")

REDIRECT = ('<!doctype html><html><head><meta charset="utf-8"><title>ODAP Portal</title>'
            '<meta http-equiv="refresh" content="0;url={to}"></head>'
            '<body><a href="{to}">{label}</a></body></html>')
for d in ("embed/trino", "go/trino"):
    (ROOT / d / "index.html").write_text(
        REDIRECT.format(to="/embed/superset/", label="Open Superset SQL Lab"), encoding="utf-8")

for d in ("embed/multica", "embed/nanitics", "go/multica", "go/nanitics"):
    shutil.rmtree(ROOT / d, ignore_errors=True)
for f in ("icons/brand/multica.svg", "icons/brand/nanitics.svg"):
    (ROOT / f).unlink(missing_ok=True)

for path in list(ROOT.rglob("*.html")) + list(ROOT.rglob("*.js")):
    txt = path.read_text(encoding="utf-8")
    orig = txt
    txt = re.sub(r"\n\s*'(multica|nanitics)': '(multica|nanitics)',", "", txt)      # EMBED_MAP
    txt = txt.replace("var KEEP_LOCAL = ['multica', 'nanitics'];", "var KEEP_LOCAL = [];")
    txt = txt.replace('const m=["multica","nanitics"]', "const m=[]")                 # same, minified
    txt = txt.replace('"minio","multica","nifi"', '"minio","nifi"')                   # CommandPalette services
    if txt != orig:
        path.write_text(txt, encoding="utf-8")


# 6. Remove the business personas and Power BI (2026-12-15).
#    The platform keeps only the technical roles (data_steward, data_engineer,
#    platform_admin); the UWV example use cases and their personas are gone,
#    and Power BI was only used by those use cases. Mirrors the ODAP source
#    cleanup on branch chore/remove-use-cases.
PERSONAS = {"claims_analyst", "fraud_analyst", "marketing_analyst",
            "finance_analyst", "operations_manager", "researcher"}

for role in PERSONAS:
    shutil.rmtree(ROOT / "handbooks" / role, ignore_errors=True)
    shutil.rmtree(ROOT / "learn" / role, ignore_errors=True)
shutil.rmtree(ROOT / "embed" / "powerbi", ignore_errors=True)
(ROOT / "icons/brand/powerbi.svg").unlink(missing_ok=True)
for d in ("embed/powerbi", "go/powerbi"):
    (ROOT / d).mkdir(parents=True, exist_ok=True)
    (ROOT / d / "index.html").write_text(
        REDIRECT.format(to="/embed/superset/", label="Open Superset"), encoding="utf-8")


def rewrite_json_script(path, script_id, fn):
    """Parse the JSON in <script id=...>, transform it, and write it back."""
    txt = path.read_text(encoding="utf-8")
    m = re.search(r'(<script[^>]*id="%s"[^>]*>)(.*?)(</script>)' % script_id, txt, re.S)
    assert m, f"{script_id} not found in {path}"
    data = fn(json.loads(m.group(2)))
    body = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    path.write_text(txt[:m.start(2)] + body + txt[m.end(2):], encoding="utf-8")


rewrite_json_script(ROOT / "learn/me/index.html", "learn-me-data",
                    lambda d: [x for x in d if x.get("role") not in PERSONAS])
rewrite_json_script(ROOT / "learn/cert/index.html", "cert-roles",
                    lambda d: [x for x in d if x.get("id") not in PERSONAS])

UC_SHORTCUTS = ("slug:dq-overview", "slug:dq-violations-detail")


def clean_me_data(d):
    d["roles"] = [r for r in d["roles"] if r["id"] not in PERSONAS]
    d["components"] = [c for c in d["components"] if c["id"] != "powerbi"]
    for c in d["components"]:
        if isinstance(c.get("rolesUsing"), list):
            c["rolesUsing"] = [r for r in c["rolesUsing"] if r not in PERSONAS]
    d["shortcuts"] = {k: [s for s in v if not any(u in s.get("href", "") for u in UC_SHORTCUTS)]
                      for k, v in d["shortcuts"].items() if k not in PERSONAS}
    d["capabilities"] = {k: v for k, v in d["capabilities"].items() if k not in PERSONAS}
    return d


rewrite_json_script(ROOT / "me/index.html", "me-data", clean_me_data)

# Academy index: the "End users" section only held the business tracks.
learn_idx = ROOT / "learn/index.html"
txt = learn_idx.read_text(encoding="utf-8")
END_USERS = re.compile(
    r'<section class="panel"[^>]*> <h2[^>]*>End users</h2>.*?</section>\s*', re.S)
txt, n = END_USERS.subn("", txt)
assert n == 1, f"expected one End users section, found {n}"
learn_idx.write_text(txt, encoding="utf-8")

# Power BI: rail entries on every page, the homepage tile and EMBED_MAP.
PBI_SUBLINK = re.compile(r'<a class="rail-sublink" href="/embed/powerbi/".*?</a>\s*', re.S)
PBI_RAIL = re.compile(r'<a class="(rail-link[^"]*)" href="/embed/powerbi/"([^>]*?) aria-label="Power BI \(unavailable\)">')
PBI_TILE = re.compile(r'<a class="v2-tile" href="/embed/powerbi/".*?</a>\s*', re.S)
pbi_count = 0
for path in ROOT.rglob("*.html"):
    if path.parent.name == "powerbi":
        continue
    txt = path.read_text(encoding="utf-8")
    orig = txt
    txt = PBI_SUBLINK.sub("", txt)
    txt = PBI_RAIL.sub(r'<a class="\1" href="/embed/superset/"\2>', txt)
    txt = PBI_TILE.sub("", txt)
    # Academy prerequisite links pointed at /learn/<role>/foundation-1/, but the
    # pages live at /learn/<role>/01-foundation/ (already broken upstream).
    txt = re.sub(r'href="/learn/([a-z_]+)/(foundation|practitioner|expert)-(\d)/"',
                 r'href="/learn/\1/0\3-\2/"', txt)
    txt = re.sub(r"\n\s*'powerbi': 'powerbi',", "", txt)
    if txt != orig:
        path.write_text(txt, encoding="utf-8")
        pbi_count += 1

# Prose that named the removed personas or use cases.
PROSE = {
    "docs/access-request-guide/index.html": [
        ("claims_analyst</code>, <code>marketing_analyst</code>, <code>researcher</code>",
         "data_steward</code>, <code>data_engineer</code>"),
        ("uc11_customer_journey.mart_uc11_journey_events", "sales.mart_orders_daily"),
        ("uc11_customer_journey", "sales"),
        ("uc05_customer_360", "sales"),
        ("bv. <code>researcher</code>, <code>finance.analyst</code>", "bv. <code>data.engineer</code>"),
        ("Researcher wil naar UC-11 customer journey-mart", "Analist wil naar een gold-mart"),
        ("researcher-wil-naar-uc-11-customer-journey-mart", "analist-wil-naar-een-gold-mart"),
        ("Requester:  researcher", "Requester:  jane.doe"),
        ("Requester:  finance.analyst", "Requester:  data.engineer"),
        ("UC-11 funnel-analyse", "Funnel-analyse"),
        (" of <code>uc11_*</code> tabel", " tabel"),
        ("Finance Analyst wil bronze-data", "Data-engineer wil bronze-data"),
        ("voorbeeld-2--finance-analyst-wil", "voorbeeld-2--data-engineer-wil"),
        ("trino.bronze.policies.holders", "trino.bronze.sales.orders"),
        ("data_access:bronze.demo", "data_access:bronze.sales"),
    ],
    "access-request/index.html": [
        ('placeholder="trino.gold.uc11_customer_journey.mart_uc11_journey_events"',
         'placeholder="trino.gold.&lt;schema&gt;.&lt;table&gt;"'),
        ('placeholder="bv. claims.analyst"', 'placeholder="bv. data.engineer"'),
        (" (UC-05)", ""), (" (UC-04, UC-07)", ""), (" (UC-06)", ""), (" (UC-08)", ""),
        ("(UC-09, sandbox-zone)", "(sandbox-zone)"),
    ],
    "learn/platform_admin/02-practitioner/index.html": [
        ("uc01_claims_funnel", "sales"),
        ("uc06_cost_forecast", "finance"),
    ],
    "handbooks/data_engineer/index.html": [
        ("Alleen domein-rollen / researcher", "Alleen via een data-access-grant"),
    ],
    "handbooks/data_steward/index.html": [
        ("Sensitive-queries van Claims Analystn te reviewen", "Sensitive-queries te reviewen"),
        ("Niet jouw doel — alleen Claims Analystn + admin", "Niet jouw doel — alleen via grant + admin"),
        ("Researcher-zone", "Onderzoekszone (gepseudonimiseerd)"),
        (" (UC-04, UC-05)", ""),
        ("uc07_dq_policies", "dq"),
        ("claims_analyst", "data_engineer"),
        ("08-researcher.md", "README.md"),
    ],
    "learn/data_steward/02-practitioner/index.html": [
        ("Use cases: UC-03 (handhaving), UC-06 (cost forecast)", "Toepassingen: handhaving, kostenprognose"),
        ("fraud_analyst", "audit_analyst"),
        ("marketing_analyst", "sales_analyst"),
    ],
    "learn/data_steward/03-expert/index.html": [
        ("fraud_analyst", "audit_analyst"),
        ("marketing_analyst", "sales_analyst"),
    ],
}
for rel, pairs in PROSE.items():
    path = ROOT / rel
    txt = path.read_text(encoding="utf-8")
    for old, new in pairs:
        txt = txt.replace(old, new)
    path.write_text(txt, encoding="utf-8")

# 7. Data-product access requests (2026-12-16, ADR-0011 in the ODAP repo).
#    /access-request/ was the v1 form: table level, users typed their own user
#    name, and the v2 bridge no longer serves its endpoint. The page now embeds
#    the bridge's request page /access-request-api/. That page is on the
#    portal's own host, so the iframe is same-origin (CSP frame-src 'self') and
#    works on platform.odap.local and the public domain alike.
AR_URL = "/access-request-api/"
(ICONS_DIR / "access-request.svg").write_text(  # a key
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#0ea5e9" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round"><circle cx="7.5" cy="15.5" r="4.5"/>'
    '<path d="M10.7 12.3 21 2M16 7l3 3M14 9l2 2"/></svg>',
    encoding="utf-8",
)
page = deactivate_superset((ROOT / "embed/superset/index.html").read_text(encoding="utf-8"))
for old, new in [
    ("https://superset.eu-sovereigndataplatform.com/", AR_URL),
    ("Apache Superset", "Data access requests"),
    ('"key":"embed:superset"', '"key":"embed:access-request"'),
    ('"service":"superset"', '"service":"access-request"'),
    ('"type":"dashboard"', '"type":"table"'),
    ('"subtitle":"Dashboards and SQL Lab — primary UI for most end users."',
     '"subtitle":"Ask the owners of a data product for access"'),
    ('"href":"/embed/superset/"', '"href":"/access-request/"'),
    ('class="embed-service-icon" src="/icons/brand/superset.svg"',
     'class="embed-service-icon" src="/icons/brand/access-request.svg"'),
    ('<a class="rail-link" href="/embed/openmetadata/"', '<a class="rail-link rail-link--active" href="/embed/openmetadata/"'),
]:
    assert old in page, f"access-request page: {old!r} not in the Superset template"
    page = page.replace(old, new)
page = page.replace("https://superset.eu-sovereigndataplatform.com", AR_URL.rstrip("/"))
(ROOT / "access-request/index.html").write_text(page, encoding="utf-8")

AR_TILE = (
    ' <a class="v2-tile" href="/access-request/" data-type="table" data-astro-cid-kv2muwof>'
    ' <span class="v2-tile-brand" aria-hidden="true" data-astro-cid-kv2muwof><img src="/icons/brand/access-request.svg" alt="" width="24" height="24" loading="lazy" data-astro-cid-kv2muwof></span>'
    ' <span class="v2-tile-body" data-astro-cid-kv2muwof><span class="v2-tile-row" data-astro-cid-kv2muwof><span class="v2-tile-title" data-astro-cid-kv2muwof>Data access</span></span>'
    ' <span class="v2-tile-subtitle" data-astro-cid-kv2muwof>Request access to a data product</span>'
    ' <span class="v2-tile-meta" data-astro-cid-kv2muwof><span class="v2-type-chip" data-type="table" data-astro-cid-kv2muwof>request</span></span></span></a>'
)
OM_TILE = re.compile(r'<a class="v2-tile" href="/embed/openmetadata/".*?</a>', re.S)
idx_txt = idx_path.read_text(encoding="utf-8")
idx_txt, n = OM_TILE.subn(lambda m: m.group(0) + AR_TILE, idx_txt, count=1)
assert n == 1, "OpenMetadata tile not found on the homepage"
idx_path.write_text(idx_txt, encoding="utf-8")

NEW_MENU_OLD = "<b>Request access</b><em>Catalog or schema</em>"
menu_count = 0
for path in ROOT.rglob("*.html"):
    txt = path.read_text(encoding="utf-8")
    if NEW_MENU_OLD in txt:
        path.write_text(txt.replace(NEW_MENU_OLD, "<b>Request access</b><em>To a data product</em>"), encoding="utf-8")
        menu_count += 1
assert menu_count > 0, "+ New → Request access not found"
print(f"Access requests: /access-request/ embeds {AR_URL}; homepage tile; + New on {menu_count} pages.")

# 8. Semantic layer page (2026-12-17, FS ADR-0014). /semantic-layer/ embeds the
#    page the DFU docs server renders from the Apache Ossie files
#    (/dfu-semantic/, ingress dfu-dbt-docs-sso, same host and SSO session):
#    concept graph, concepts with their column bindings, metrics with formulas.
#    The open-source OpenMetadata UI has no ontology screens, so this is where
#    people see the ontology. Homepage tile next to "Data access".
SEM_URL = "/dfu-semantic/"
(ICONS_DIR / "semantic-layer.svg").write_text(  # three linked nodes
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#a855f7" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="5" rx="1.5"/>'
    '<rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="8.5" y="16" width="7" height="5" rx="1.5"/>'
    '<path d="M6.5 8v3.5h11V8M12 11.5V16"/></svg>',
    encoding="utf-8",
)
page = deactivate_superset((ROOT / "embed/superset/index.html").read_text(encoding="utf-8"))
for old, new in [
    ("https://superset.eu-sovereigndataplatform.com/", SEM_URL),
    ("Apache Superset", "Semantic layer"),
    ('"key":"embed:superset"', '"key":"embed:semantic-layer"'),
    ('"service":"superset"', '"service":"semantic-layer"'),
    ('"type":"dashboard"', '"type":"table"'),
    ('"subtitle":"Dashboards and SQL Lab — primary UI for most end users."',
     '"subtitle":"Ontology and metric definitions (Apache Ossie)"'),
    ('"href":"/embed/superset/"', '"href":"/semantic-layer/"'),
    ('class="embed-service-icon" src="/icons/brand/superset.svg"',
     'class="embed-service-icon" src="/icons/brand/semantic-layer.svg"'),
    ('<a class="rail-link" href="/embed/openmetadata/"', '<a class="rail-link rail-link--active" href="/embed/openmetadata/"'),
]:
    assert old in page, f"semantic-layer page: {old!r} not in the Superset template"
    page = page.replace(old, new)
page = page.replace("https://superset.eu-sovereigndataplatform.com", SEM_URL.rstrip("/"))
(ROOT / "semantic-layer").mkdir(exist_ok=True)
(ROOT / "semantic-layer/index.html").write_text(page, encoding="utf-8")

SEM_TILE = (
    ' <a class="v2-tile" href="/semantic-layer/" data-type="table" data-astro-cid-kv2muwof>'
    ' <span class="v2-tile-brand" aria-hidden="true" data-astro-cid-kv2muwof><img src="/icons/brand/semantic-layer.svg" alt="" width="24" height="24" loading="lazy" data-astro-cid-kv2muwof></span>'
    ' <span class="v2-tile-body" data-astro-cid-kv2muwof><span class="v2-tile-row" data-astro-cid-kv2muwof><span class="v2-tile-title" data-astro-cid-kv2muwof>Semantic layer</span></span>'
    ' <span class="v2-tile-subtitle" data-astro-cid-kv2muwof>Ontology, metrics and their definitions</span>'
    ' <span class="v2-tile-meta" data-astro-cid-kv2muwof><span class="v2-type-chip" data-type="table" data-astro-cid-kv2muwof>ontology</span></span></span></a>'
)
idx_txt = idx_path.read_text(encoding="utf-8")
assert idx_txt.count(AR_TILE) == 1, "Data access tile not found once on the homepage"
idx_path.write_text(idx_txt.replace(AR_TILE, AR_TILE + SEM_TILE), encoding="utf-8")
print(f"Semantic layer: /semantic-layer/ embeds {SEM_URL}; homepage tile.")

# 9. Public demo (2026-12-18): the portal is now open to anyone through the
#    demo/demo account linked from the marketing site, so the UWV branding
#    left over from the original UWV project goes. UWV is a real government
#    agency; a commercial demo must not carry its name or logo.
BRAND = "EU Sovereign Data Platform"
DEBRAND = [
    ('class="rail-brand-mark">UWV</span>', 'class="rail-brand-mark">EU</span>'),
    ("github.com/UWV/UDP_Stackable", "github.com/fresh-minds/FreshStackableDataPlatform"),
    ('"UWV-medewerker"', '"Gebruiker"'),
    ("voor het UWV Reference Data &amp; Analytics Platform", f"voor het {BRAND}"),
    ("UWV Reference Data &amp; Analytics Platform", BRAND),
    ("UWV Reference Data- &amp; Analyseplatform", BRAND),
    ("UWV-zijde", "bron-zijde"),
    ("UWV SRE-team", "SRE-team"),
    ("Realm uwv", "Realm odap"),
    ("realm <code>uwv</code>", "realm <code>odap</code>"),
    ("uwv.xyz.event", "odap.xyz.event"),
    ("uwv.&lt;", "odap.&lt;"),
    ('"> uwv</span>', '"> odap</span>'),
    (" · ODAP Portal v2 (mockup)", f" · {BRAND}"),
    ("ODAP Portal v2 (mockup)", BRAND),
    ("<title>ODAP Portal</title>", f"<title>{BRAND}</title>"),
]
debranded = 0
for path in [*ROOT.rglob("*.html"), *ROOT.rglob("*.js"), *ROOT.rglob("*.svg")]:
    txt = path.read_text(encoding="utf-8")
    orig = txt
    for old, new in DEBRAND:
        txt = txt.replace(old, new)
    if txt != orig:
        path.write_text(txt, encoding="utf-8")
        debranded += 1
left = [str(path.relative_to(ROOT)) for path in [*ROOT.rglob("*.html"), *ROOT.rglob("*.js"), *ROOT.rglob("*.svg")]
        if re.search(r"\bUWV\b", path.read_text(encoding="utf-8"))]
assert not left, f"UWV still on: {left[:5]}"
print(f"Public demo: removed the UWV branding from {debranded} files.")

# NiFi and Kafka are not deployed on this platform: their tiles only led to an
# "cannot be embedded" page. Drop the tiles; old links go to the homepage.
idx_txt = idx_path.read_text(encoding="utf-8")
for svc in ("nifi", "kafka"):
    idx_txt, n = re.subn(r'<a class="v2-tile" href="/embed/%s/".*?</a>' % svc, "", idx_txt, flags=re.S)
    assert n == 1, f"expected one {svc} tile on the homepage, found {n}"
    for d in (f"embed/{svc}", f"go/{svc}"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
        (ROOT / d / "index.html").write_text(REDIRECT.format(to="/", label="Naar het portaal"), encoding="utf-8")
idx_path.write_text(idx_txt, encoding="utf-8")
print("Removed the NiFi and Kafka tiles (not deployed).")

print(f"Removed business personas and Power BI ({pbi_count} pages had Power BI links).")

print(f"Patched {patched_count} HTML files and created /embed/{{nao,litellm,langfuse}}/ pages.")
print("Removed the Trino tile and Multica/Nanitics pages.")
