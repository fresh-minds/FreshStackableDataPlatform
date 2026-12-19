#!/usr/bin/env python3
"""Build ONE dbt docs site containing the platform project + DFU_opensource_usage.

The portal's "Lineage + technical docs" page (/dbt-docs.html) normally shows
only the platform dbt project (odap_data_platform). This merges the platform
manifest (ConfigMap `dbt-manifest`, the same one Cosmos uses) with the DFU
manifest/catalog so both projects — and their lineage — appear in one graph.

Runs inside the dbt image after `dbt docs generate` (it reuses dbt's own
docs index.html template, exactly like `dbt docs generate --static`).

Usage: build_combined_docs.py <dfu_target_dir> <platform_manifest.json.gz> <out.html>
"""
import gzip
import json
import os
import sys

import dbt.task.docs as dbt_docs

target, platform_manifest_path, out_path = sys.argv[1:4]

with open(os.path.join(target, "manifest.json")) as fh:
    dfu = json.load(fh)
with open(os.path.join(target, "catalog.json")) as fh:
    catalog = json.load(fh)
opener = gzip.open if platform_manifest_path.endswith(".gz") else open
with opener(platform_manifest_path, "rt") as fh:
    platform = json.load(fh)

MERGE_KEYS = ["nodes", "sources", "macros", "docs", "exposures", "metrics", "groups", "selectors",
              "disabled", "parent_map", "child_map", "group_map", "saved_queries", "semantic_models",
              "unit_tests"]
combined = dict(platform)
for key in MERGE_KEYS:
    merged = dict(platform.get(key) or {})
    merged.update(dfu.get(key) or {})
    combined[key] = merged

platform_project = platform["metadata"].get("project_name", "odap_data_platform")
n_platform = sum(1 for k in platform["nodes"] if k.startswith("model."))
n_dfu = sum(1 for k in dfu["nodes"] if k.startswith("model."))
platform_what = (
    "The platform's use-case pipelines (bronze → silver → gold)" if n_platform
    else "Platform project skeleton — shared macros only, no use-case models yet"
)

overview = f"""
# ODAP data platform — dbt documentation

This site combines **two dbt projects** in one catalog and one lineage graph:

| Project | Models | What |
|---|---|---|
| `{platform_project}` | {n_platform} | {platform_what} |
| `dfu_opensource_usage` | {n_dfu} | **Demo DFU_opensource_usage** — the rise of open source in Europe (real data: GitHub Innovation Graph) |

### See the DFU lineage
1. In the left sidebar open **Projects → dfu_opensource_usage**, or search for `mart_oss_country_quarter`.
2. Click the **lineage icon** (bottom-right) to open the graph.
3. To show only the demo, type `package:dfu_opensource_usage` in the graph's `--select` box and press *Update Graph*.

DFU flow: `github_innovation_graph` sources (bronze) → `stg_github_*` (silver) → `int_country_quarter_activity`
→ `mart_oss_*` (gold, used by the Superset dashboard *DFU — Open Source Usage in Europe*).
"""

for unique_id in ("doc.dbt.__overview__", f"doc.{platform_project}.__overview__"):
    combined["docs"][unique_id] = {
        "name": "__overview__",
        "resource_type": "doc",
        "package_name": unique_id.split(".")[1],
        "path": "overview.md",
        "original_file_path": "docs/overview.md",
        "unique_id": unique_id,
        "block_contents": overview,
    }

# Package-level overview, shown when clicking the DFU project in the sidebar.
dfu_overview = dfu["docs"].get("doc.dfu_opensource_usage.__overview__")
if dfu_overview:
    combined["docs"]["doc.dfu_opensource_usage.__dfu_opensource_usage__"] = {
        **dfu_overview,
        "name": "__dfu_opensource_usage__",
        "unique_id": "doc.dfu_opensource_usage.__dfu_opensource_usage__",
    }

template_path = os.path.join(os.path.dirname(dbt_docs.__file__), "index.html")
with open(template_path) as fh:
    html = fh.read()
html = html.replace('"MANIFEST.JSON INLINE DATA"', json.dumps(combined))
html = html.replace('"CATALOG.JSON INLINE DATA"', json.dumps(catalog))
with open(out_path, "w") as fh:
    fh.write(html)

print(f"[dfu-docs] combined docs written to {out_path} — {platform_project}: {n_platform} models, "
      f"dfu_opensource_usage: {n_dfu} models, {len(combined['nodes'])} nodes total, "
      f"{len(html) // 1024} KiB", flush=True)
