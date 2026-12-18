---
title: Beslissingen (ADRs) — overzicht
description: Architecture Decision Records die de fundamentele keuzes vastleggen.
---

<!-- Auto-generated door scripts/docs_gen.py uit portal/src/data/components.ts.
     Wijzigingen handmatig vervallen bij de volgende CI-build — bewerk de TS-bron. -->

# Architecture Decision Records (ADRs)

Numbered, immutable. Een nieuwe beslissing krijgt een nieuw ADR; de oude
wordt niet bewerkt maar als "superseded by" gemarkeerd.

| ADR | Beslissing | Status |
|---|---|---|
| [0001](0001-stackable-as-base.md) | Stackable Data Platform als basis | Accepted |
| [0002](0002-iceberg-vs-delta.md) | Iceberg vs Delta — afweging | Superseded by 0006 |
| [0003](0003-opa-as-trino-authz.md) | OPA als Trino-autorisatie-engine | Accepted |
| [0004](0004-openmetadata-as-catalog.md) | OpenMetadata als catalog/lineage/DQ | Accepted |
| [0005](0005-dbt-trino-as-transform.md) | dbt-trino als transformatielaag | Accepted |
| [0006](0006-delta-chosen-for-this-implementation.md) | Delta gekozen voor deze implementatie | Accepted |
| [0007](0007-airflow-pipeline-architecture.md) | Airflow pipeline-architectuur | Accepted |
| [0008](0008-self-service-data-access.md) | Self-service data-access flow | Request mechanism superseded by 0012 |
| [0012](0012-data-access-requests-on-openmetadata-2.md) | Data access requests on OpenMetadata 2.x tasks | Accepted |
| [0013](0013-trino-authentication.md) | Trino authenticates every caller | Accepted |
| [0014](0014-semantic-layer-ossie-and-ontologies.md) | Semantic layer in dbt, exchanged as Apache Ossie; ontologies in OpenMetadata | Accepted (DFU demo) |
| [0015](0015-mcp-server.md) | A governed MCP server: AI assistants work as the signed-in person | Accepted |
| [0009](0009-networkpolicies-strategy.md) | NetworkPolicies — default-deny in cloud, off in k3d | Accepted |
| [0010](0010-platform-config-single-source.md) | platform-config.yaml als single source of truth | Accepted |
| [0011](0011-entra-broker-via-keycloak.md) | Entra ID via Keycloak-brokering | Accepted |

## ADR-format

Elke ADR volgt dezelfde indeling:

- **Status** — Proposed / Accepted / Deprecated / Superseded by N
- **Context** — wat speelt er, welke krachten werken op de keuze
- **Beslissing** — wat is besloten
- **Gevolgen** — wat verandert er door deze keuze
- **Alternatieven** — wat is overwogen en waarom afgewezen
