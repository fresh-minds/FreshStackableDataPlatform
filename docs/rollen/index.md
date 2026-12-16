---
title: Rollen — overzicht
description: Welke rollen het platform onderscheidt en wie wat ziet.
---

<!-- Auto-generated door scripts/docs_gen.py uit portal/src/data/components.ts.
     Wijzigingen handmatig vervallen bij de volgende CI-build — bewerk de TS-bron. -->

# Rollen op het platform

Het platform onderscheidt **3 menselijke rollen** + **1 systeemrol**,
gemodelleerd in [`infrastructure/helm/keycloak/realm-uwv.json`](https://github.com/fresh-minds/FreshStackableDataPlatform/blob/main/infrastructure/helm/keycloak/realm-uwv.json)
en [`opa-policies-src/data/uwv_role_mappings.json`](https://github.com/fresh-minds/FreshStackableDataPlatform/blob/main/opa-policies-src/data/uwv_role_mappings.json).

## Technische rollen (platform-team)

| # | Rol | Verantwoordelijkheid | Handleiding |
|---|---|---|---|
| 1 | Data-steward | Datakwaliteit, governance, lineage | [09-data-steward](../handleidingen/09-data-steward.md) |
| 2 | Data-engineer | Pipelines, ingestion, transformaties | [10-data-engineer](../handleidingen/10-data-engineer.md) |
| 3 | Platform-admin | Cluster, security, break-glass | [11-platform-admin](../handleidingen/11-platform-admin.md) |

## Systeemrol

| # | Rol | Functie | Handleiding |
|---|---|---|---|
| 4 | Smoketest | Service-account voor automated tests + dbt-runs | [12-smoketest-systeem](../handleidingen/12-smoketest-systeem.md) |

## Zes regels die voor iedereen gelden

1. **Doelbinding eerst** — gebruik data alleen voor de taak waarvoor je rol toegang heeft.
2. **Niets is "zomaar"** — elke query wordt gelogd, elke toegang is herleidbaar.
3. **Mens beslist** — algoritmes geven advies, jij neemt het besluit.
4. **Bij twijfel niet doen** — vraag eerst de data-steward of platform-admin.
5. **Geen schermafbeeldingen van persoonsgegevens** — ook niet voor bug-rapporten.
6. **Geen wachtwoorden delen** — ook niet "even snel" met collega's.

## Welke rol ziet welk component?

| Rol | keycloak | nifi | kafka | minio | hive | spark | trino | opa | superset | openmetadata | dbt-docs | jupyter | airflow | prometheus | grafana | opensearch | multica | nanitics |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `data_steward` | ✓ |  |  |  |  |  | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  | ✓ |  |  |
| `data_engineer` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | ✓ | ✓ |
| `platform_admin` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

Een ✓ in `keycloak` betekent dat alle rollen erover SSO'en. Voor `multica`,
`prometheus`, en sommige observability-componenten beperken we toegang
expliciet tot platform-rollen.
