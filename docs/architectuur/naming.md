---
title: Naming conventions
description: Namen voor namespaces, schemas, topics, DNS — consistent over alle componenten.
---

<!-- Auto-generated door scripts/docs_gen.py uit portal/src/data/components.ts.
     Wijzigingen handmatig vervallen bij de volgende CI-build — bewerk de TS-bron. -->

# Naming conventions

Eén consistente naamgevingsstrategie maakt zoeken in OpenMetadata, lineage
en logs een stuk eenvoudiger. Alle componenten houden zich hieraan.

## Kubernetes namespaces

| Namespace | Inhoud |
|---|---|
| `uwv-platform` | Stackable workloads (Trino, Spark, Kafka, NiFi, OPA, …) |
| `uwv-data` | Synthetic data jobs, dbt-runners |
| `uwv-meta` | OpenMetadata stack |
| `uwv-monitoring` | Prometheus, Grafana, Vector |
| `uwv-auth` | Keycloak |

## Trino-schemas

| Pattern | Voorbeelden |
|---|---|
| `bronze.uwv.<entity>` | `bronze.uwv.verkoop_order` |
| `silver.<domain>.<entity>` | `silver.verkoop.order_pseudo`, `silver.klant.contact` |
| `gold.<uc_id>.<artifact>` | `gold.verkoop_kpi.daily_kpi`, `gold.klantprofiel.profile` |
| `sensitive.<domain>.<entity>` | `sensitive.medisch.diagnose` |

Domein-codes: kort, lowercase, één per bronsysteem of business-domein (bv. `verkoop`, `klant`).

## dbt-modellen

```
<layer>_<domain>_<entity>.sql
```

Voorbeelden:

- `stg_verkoop_order.sql` — staging-laag
- `int_verkoop_order_daily.sql` — intermediate
- `mart_verkoop_kpi_daily.sql` — mart (gold)

## Kafka-topics

```
uwv.<domain>.<event>
```

Voorbeelden:

- `uwv.verkoop.order_geplaatst`
- `uwv.verkoop.order_geleverd`
- `uwv.klant.contact`

## DNS

```
<service>.uwv-platform.local
```

Voor lokale k3d-clusters. In AKS-deploys (`eu-sovereigndataplatform.com`)
rewrite de portal client-side; zie
[`portal/src/layouts/Layout.astro`](https://github.com/fresh-minds/FreshStackableDataPlatform/blob/main/portal/src/layouts/Layout.astro).

## OpenMetadata services

| Service-naam | Inhoud |
|---|---|
| `trino-prod` | Trino-instance met alle catalogs (bronze/silver/gold/sensitive/sandbox) |
| `dbt-uwv` | dbt-project (lineage + tests) |
| `superset-prod` | Superset BI (dashboards) |
| `airflow-uwv` | Airflow (pipeline-runs) |
| `kafka-uwv` | Kafka (event-topics + schemas) |
