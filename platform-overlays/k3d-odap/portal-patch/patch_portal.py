#!/usr/bin/env python3
"""Surgically adds nao, LiteLLM, and Langfuse embed pages, sidebar rail links,
+New shortcut, and homepage tiles to the live ODAP Portal static bundle, and
removes the Trino tile and the Multica/Nanitics pages."""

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
    page = page.replace('"/embed/superset/"', f'"/embed/{e["id"]}/"')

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
        txt = txt.replace(DASH_END_ANCHOR, DASH_END_ANCHOR + AI_RAIL, 1)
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

print(f"Patched {patched_count} HTML files and created /embed/{{nao,litellm,langfuse}}/ pages.")
print("Removed the Trino tile and Multica/Nanitics pages.")
