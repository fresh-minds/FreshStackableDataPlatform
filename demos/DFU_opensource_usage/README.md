# DFU_opensource_usage: the rise of open source in Europe

An end-to-end demo on the live k3d platform (`odap-*` namespaces). It uses **real data** from the
[GitHub Innovation Graph](https://github.com/github/innovationgraph) (CC0-1.0): quarterly counts per
country of developers, repositories, organisations, git pushes, licenses and languages, from 2020-Q1 on.

```
GitHub Innovation Graph ──► Airflow DAG DFU_opensource_usage (weekly)
   (6 CSVs, real data)        │
                              ├─ ingest_to_minio ── raw CSV ──► s3://odap-raw/dfu_opensource_usage/github_innovation_graph/<dataset>/load_date=…/
                              │                  └─ Delta ─────► s3://odap-bronze/dfu_opensource_usage/raw_*
                              │                                   = bronze.dfu_opensource_usage_bronze.raw_*
                              ├─ dbt_transform  seed ► silver_staging ► silver_intermediate ► gold_marts   (models + tests)
                              │                       silver.dfu_opensource_usage_silver.*  gold.dfu_opensource_usage_gold.mart_oss_*
                              ├─ dbt_docs ── docs + lineage ─► s3://odap-meta/dbt-docs/… ─► portal /dbt-docs.html (platform + DFU)
                              ├─ publish_superset_dashboard ─► Superset "DFU — Open Source Usage in Europe"
                              └─ openmetadata_catalog ─► OpenMetadata: Trino, dbt, Superset, Airflow, MinIO, profiler;
                                                         end-to-end lineage, domain, data product, glossary, owner, tiers
Every task pod is named dfu-* ──► Prometheus (cAdvisor/kube-state-metrics) + Vector → OpenSearch ──► Grafana
```

## Demo walkthrough (URLs on this machine)

| # | Show | URL |
|---|---|---|
| 1 | **Airflow**: DAG `DFU_opensource_usage`. Open the Graph view (ingest → dbt task group → docs → Superset → OpenMetadata) and a task's logs | https://platform.odap.local:8443/airflow/dags/DFU_opensource_usage |
| 2 | **MinIO**: raw landing zone (`odap-raw/dfu_opensource_usage/github_innovation_graph/<dataset>/load_date=…/`) and bronze Delta files (`odap-bronze/dfu_opensource_usage/`) | https://minio-console.odap.local:8443 |
| 3 | **dbt docs + lineage** in the portal (*Lineage + technical docs*): one site with the platform project and the DFU project. This link opens the DFU lineage graph directly | https://platform.odap.local:8443/dbt-docs.html#!/overview?g_v=1&g_i=package:dfu_opensource_usage |
| 4 | **Superset**: gold-mart dashboard (KPI tiles, Europe vs world, regions, licenses, languages, country ranking) | https://superset.odap.local:8443/superset/dashboard/dfu-opensource-usage/ |
| 5 | **Grafana**: *DFU_opensource_usage — pipeline observability* (task pods, CPU/memory/network per step, Trino/MinIO load, plus **logs** from OpenSearch) | https://platform.odap.local:8443/grafana/d/dfu-opensource-usage |
| 6 | **OpenMetadata, lineage**: raw CSV container in MinIO → bronze → silver → gold → Superset datasets, charts and dashboard. Column level, with the Airflow pipeline on every hop | https://openmetadata.odap.local:8443/table/trino.gold.dfu_opensource_usage_gold.mart_oss_country_quarter/lineage |
| 7 | **OpenMetadata, governance**: domain `DFU`, data product, glossary *Open Source in Europe* (terms on columns), owner `dfu_team`, tiers, `Confidentiality.Public` | https://openmetadata.odap.local:8443/dataProduct/dfu_opensource_usage · …/domain/DFU · …/glossary/OpenSourceEurope |
| 8 | **OpenMetadata, data quality and profiles**: dbt tests with their result per run, plus column profiles (nulls, distinct, min/max) | https://openmetadata.odap.local:8443/table/trino.gold.dfu_opensource_usage_gold.mart_oss_country_quarter/profiler |
| 9 | **OpenMetadata, pipeline**: the DAG with its tasks and run history | https://openmetadata.odap.local:8443/pipeline/airflow.DFU_opensource_usage |

The public hostnames work too (`platform.eu-sovereigndataplatform.com`, `openmetadata.eu-sovereigndataplatform.com`).
The DFU-only docs site without login is at https://platform.odap.local:8443/dfu-dbt-docs/.

Talking points from the data: EU27 developer growth since 2020-Q1, Europe vs US/China/India (indexed
to 100), developers per 1,000 inhabitants per country, the permissive-license share (MIT/Apache/BSD),
and the shift towards TypeScript, Python and Rust.

## OpenMetadata: how it's wired

The last DAG task (`jobs/om_ingest.py`, image `openmetadata/ingestion:2.1.2`) runs these steps:

1. **Bootstrap**: team `dfu_team` (members from `DFU_TEAM_MEMBERS`, default `data.steward`), domain
   `DFU`, data product `dfu_opensource_usage`, glossary `OpenSourceEurope` with 10 terms.
2. **Connectors**, each scoped to DFU:
   * Trino: the three DFU schemas.
   * MinIO: `odap-raw`, using a manifest that defines one partitioned CSV container per dataset.
   * Airflow: this DAG.
   * dbt: manifest, catalog and every `run_results_<step>.json` that the dbt tasks publish.
     Afterwards, the script adds any test results the connector misses (see the gotchas).
   * Superset: this dashboard.
3. **Lineage the connectors can't see**: raw CSV container → bronze Delta table (column level).
   The Airflow pipeline is attached to every DFU edge.
4. **Governance for non-dbt assets**: schemas, containers, pipeline, dashboard, charts and data models.
   This step also adds the 6 gold marts, the dashboard and the pipeline to the data product, using
   the bulk-assets API.
5. **Profiler** on the DFU tables.
6. **Ontology**: the DFU ontology (Apache Ossie → OWL) is imported and released, and its concepts are
   bound to the gold marts (`jobs/om_ontology.py`, best effort; see `semantic/README.md`).

**Semantic layer and ontology** (ADR-0014, `semantic/README.md`): the metrics are defined once in dbt
(`dbt/models/semantic/`) and exported as an **Apache Ossie** semantic model. Together with the Ossie
ontology of the domain (Economy, EuropeanCountry, EconomyQuarter, LicenseFamily, ProgrammingLanguage),
they become OWL, SHACL and an Ontop mapping. Step 6 of the OpenMetadata task imports the ontology into
OpenMetadata (`dfu_opensource_usage`, API only in open source) and binds its concepts to the marts' columns.
nao reads the Ossie files as its business definitions. The portal tile **Semantic layer**
(https://platform.odap.local:8443/semantic-layer/) shows the concept graph, each concept's column bindings
and the metrics with their formulas; `semantic/render_page.py` generates it and `jobs/docs_server.py` serves it
at `/dfu-semantic/`, together with the Ossie, OWL, SHACL and Ontop files.

**Access requests:** anyone can request read access to the data product at
https://platform.odap.local:8443/access-request-api/. The members of `dfu_team` approve it in
OpenMetadata (data product → *Activity Feeds & Tasks* → *Tasks*), and om-access-bridge then grants
Trino access to the 6 gold marts until the requested end date (ODAP ADR-0011). The team needs at
least one member who is not the requester: nobody can approve their own request.

**Governance as code:** the dbt project declares owner, domain, tier and tags in `meta.openmetadata`,
in `dbt_project.yml` and the source YAML. Columns carry glossary terms
(e.g. `developers_per_1000_inhabitants` → `OpenSourceEurope.DeveloperDensity`). The OpenMetadata dbt
connector applies all of it.

**Safe on a shared catalog:** every filter selects DFU assets only. Each `markDeleted*` flag that could
soft-delete other assets of the shared `trino`, `superset`, `airflow` and `minio` services is off. The
service connections match the platform's `governance_om_ingest`, so a DFU run never changes them.

## Deploy / re-run

```bash
./deploy.sh            # OPA fix, ConfigMaps, DAG, docs server, Grafana bits; triggers a run if none is active
./deploy.sh --no-run   # deploy only
```

Everything is idempotent:
* Bronze tables are overwritten, and dbt uses `create or replace`.
* Superset charts and the dashboard are upserted by name or slug.
* OpenMetadata objects are created with PUT, and governance only fills in what is missing.

If GitHub can't be reached, the ingest step falls back to deterministic **mock** data with the same
schema (`_data_source = 'mock'` in bronze). Set `FORCE_MOCK=true` on the task to demo offline.

## Layout

| Path | What |
|---|---|
| `airflow/DFU_opensource_usage.py` | The DAG. Uses KubernetesPodOperator steps; pods are named `dfu-oss-*` |
| `jobs/ingest_innovation_graph.py` | Download → MinIO raw → Delta bronze → HMS registration via Trino |
| `jobs/publish_dbt_docs.py`, `jobs/docs_server.py` | Publish dbt docs, artifacts and per-step `run_results`, and serve them; the server also serves the semantic layer page (`/dfu-semantic/`) |
| `jobs/build_combined_docs.py` | Merges the platform's dbt manifest with the DFU project into the portal's `/dbt-docs.html` |
| `jobs/publish_superset.py` | Builds datasets, 9 charts and the dashboard, then smoke-tests chart data |
| `jobs/om_ingest.py` | OpenMetadata catalog, lineage, governance and profiling (see above) |
| `dbt/` | dbt-trino project: seed (European countries + population), 6 staging, 1 intermediate, 6 gold marts, 28 tests; column docs in `models/_column_docs.md` |
| `k8s/` | Docs server Deployment/Service/Ingresses, Grafana OpenSearch datasource, Grafana dashboard JSON |
| `opa/filtercolumns-batch-fix.rego` | Fix for the platform's Trino column filtering (applied by `deploy.sh`) |

## Notes and gotchas (found while building this on the live cluster)

* **One Hive Metastore behind three catalogs.** `bronze`, `silver` and `gold` all point to the same
  HMS, so a schema name is shared across them. That's why each layer has its own schema
  (`dfu_opensource_usage_{bronze,silver,gold}`). For the same reason the OpenMetadata Trino workflows
  filter on the full name (`useFqnForFiltering`), so each DFU schema is only cataloged under its own
  catalog.
* **Patching `airflow-dags` restarts Airflow.** Stackable's restarter bounces the webserver and
  scheduler when a mounted ConfigMap changes, and tasks running at that moment fail with
  `Connection refused` on the execution API. Deploy first, then run.
* **Airflow 3 manual runs have no logical date**, so `{{ ds }}` is undefined. The DAG avoids it.
* **OPA hid all but the first column of every table (fixed).** The `FilterColumns` batch rule in the
  platform's `trino-base.rego` returned the index of the *resource* instead of the column indexes.
  As a result, `SHOW COLUMNS`, `information_schema`, dbt catalogs, Superset and OpenMetadata only saw
  each table's first column, while `SELECT` worked. `deploy.sh` appends
  `opa/filtercolumns-batch-fix.rego` to the live `opa-trino-bundle` ConfigMap. `publish_superset.py`
  still sets dataset columns explicitly from a `LIMIT 1` query. Including existing column ids matters:
  `override_columns=true` silently drops the update on this Superset version.
* **OpenMetadata 1.12.8 and descriptions that end in a newline.** After the ingestion bot stores such
  a description, its next PATCH on that table in the same edit session fails with
  `400 Invalid name <description>`. That includes the dbt connector's own PATCHes for domains and
  custom properties. dbt YAML `>` blocks end in a newline, so the project uses `>-`.
  `om_ingest.py` also repairs tables stored before that change.
* **OpenMetadata 1.12.8 drops `relationships` test results.** The dbt connector creates the test case
  only on the tested model. When it stores the result, though, it loops over every upstream table and
  stops at the first one without that test case (the referenced seed), so the result never arrives.
  `om_ingest.py` adds the missing results from `run_results_*.json`.
* **OpenMetadata data product assets.** Setting `dataProducts` on a pipeline or dashboard with a PATCH
  stores the link, but on 1.12.8 those entities stay out of the product's asset list and search index,
  which back the *Assets* tab. `PUT /v1/dataProducts/{name}/assets/add` handles every entity type.
* **dbt `meta.openmetadata.customProperties`**: a single-select enum takes a scalar
  (`publiek_te_publiceren: "true"`). A list is rejected with a warning only.
* **Superset's session cookie is `Secure`.** The in-cluster script calls plain HTTP, so it sends the
  session cookie explicitly. Without it, every write fails with "CSRF session token is missing".
* **Trino memory**: Stackable fixes the JVM heap at 80% of the container limit (`-Xms` = `-Xmx`). The
  remaining 20% is too little for metaspace, code cache, threads and buffers. The coordinator was
  OOMKilled at 2 GiB, and again at 3 GiB when Superset's chart checks and the OpenMetadata metadata
  run overlapped. The live `TrinoCluster` now gives both coordinator and worker 6 GiB (heap 4.9 GB),
  set at the roleGroup level.
* **Portal dbt docs override.** Ingress `dfu-dbt-docs-sso` serves `/dbt-docs.html` from the DFU docs
  server (combined site) instead of the static file baked into the portal image. It sits behind the
  same oauth2-proxy login (`auth-url`). Delete that ingress to restore the portal's original page.
* **Durability.** The live cluster was deployed from the ODAP repo
  (`~/Documents/Codex/2026-10-20/can-x20/work/open-data-analytics-platform`). The following are
  live-only changes, so a re-apply of that repo reverts them:
  * the extra `DFU_opensource_usage.py` key in `airflow-dags`
  * the OPA rule
  * the Trino memory
  * the docs ingress

  Run `./deploy.sh --no-run` again afterwards. Trino memory is not handled by the script.
* Population figures in the seed are rounded and approximate (Eurostat 1 Jan 2024; UK from ONS).
  They are only used for per-capita ratios.
