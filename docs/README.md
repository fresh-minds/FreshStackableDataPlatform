# docs/ — Index

Alle documentatie van het UWV Reference Data Platform op één plek. De
[top-level `README.md`](../README.md) is het instappunt; van daar verwijst
deze map dieper.

## Per onderwerp

### Architectuur en context

- [architectuur/index.md](architectuur/index.md) — High-level architectuur, lagen, datazones, identiteit, naming. Definition of Done staat in de [originele referentie](architectuur/referentie.md#definition-of-done).
- [context-summary.md](context-summary.md) — Achtergrondsamenvatting van de vier referentiedocumenten (NORA, AVG, BIO, AI Act).
- [compliance-mapping.md](compliance-mapping.md) — Per requirement (R-NORA-/R-AVG-/R-BIO-/R-NIS2-/R-AIACT-) waar het in de repo wordt geadresseerd.

### Beslissingen (ADR's)

- [0001 — Stackable als basis](adr/0001-stackable-as-base.md)
- [0002 — Iceberg vs Delta](adr/0002-iceberg-vs-delta.md)
- [0003 — OPA als Trino-authz](adr/0003-opa-as-trino-authz.md)
- [0004 — OpenMetadata als catalog](adr/0004-openmetadata-as-catalog.md)
- [0005 — dbt-trino als transformatielaag](adr/0005-dbt-trino-as-transform.md)
- [0006 — Delta gekozen voor deze implementatie](adr/0006-delta-chosen-for-this-implementation.md)
- [0007 — Airflow pipeline-architectuur](adr/0007-airflow-pipeline-architecture.md)
- [0008 — Self-service data-access](adr/0008-self-service-data-access.md)
- [0009 — NetworkPolicies-strategie](adr/0009-networkpolicies-strategy.md)
- [0010 — platform-config als single source](adr/0010-platform-config-single-source.md)
- [0011 — Entra ID via Keycloak-brokering](adr/0011-entra-broker-via-keycloak.md)

### Operationeel

- [runbook.md](runbook.md) — Cluster-lifecycle, healthchecks, incidenten, backup & restore, upgrades, observability, compliance-evidence.
- [improvements.md](improvements.md) — Roadmap met bekende gaps, prio + effort.
- [documentation-gap-report.md](documentation-gap-report.md) — Aparte audit van doc-coverage.

### Persona-handleidingen

Onder [`handleidingen/`](handleidingen/) staan stap-voor-stap-handleidingen
voor de platformrollen (data-steward, data-engineer, platform-admin,
smoketest). Zie [handleidingen/README.md](handleidingen/README.md)
voor de index.

## Conventies

- **Taal:** Nederlands voor inhoudelijke content; Engels voor technische
  identifiers (paden, kolomnamen, tool-namen). **Uitzondering:** README's van
  geïntegreerde third-party tools (`platform/17-multica`,
  `platform/19-nanitics-observatory`, `platform/20-multica-daemon`,
  `platform/21-nao`) mogen Engels blijven, in lijn met hun upstream-docs.
- **ADR-format:** numbered, immutable. Een nieuwe beslissing krijgt een
  nieuw ADR; de oude wordt niet bewerkt maar als "superseded by" gemarkeerd.
- **Use-case-format:** scope, CGM-entiteiten, doelbinding, legal_basis,
  risk_tier, DoD-anchor, datapad (bronze → silver → gold).
- **Compliance-meta** in dbt-modellen sluit 1-op-1 aan op
  [`compliance-mapping.md`](compliance-mapping.md). Zie
  [`../dbt/README.md#compliance-velden-in-meta`](../dbt/README.md).

### Gegenereerde pagina's — niet handmatig bewerken

Een aantal pagina's wordt door [`scripts/docs_gen.py`](../scripts/docs_gen.py)
gegenereerd uit [`portal/src/data/components.ts`](../portal/src/data/components.ts)
en de losse bron-bestanden. Handmatige edits verdwijnen bij de volgende
CI-build (`docs_gen.py --check` faalt op drift). Bewerk de **bron**, niet de
pagina:

| Gegenereerde pagina('s) | Bron |
|---|---|
| `index.md`, `architectuur/*.md`, `rollen/index.md`, `adr/index.md` | `components.ts` + templates in `docs_gen.py` |
| `security.md` | repo-root `SECURITY.md` |
| `handleidingen/00-handboek.md` (rol-secties) | de losse `handleidingen/NN-*.md` (preface blijft handmatig) |
| `tags.md` | `material/tags`-plugin (build-time) |

De meeste gegenereerde `.md`'s dragen bovenaan een
`<!-- Auto-generated … -->`-banner. Draai `python scripts/docs_gen.py` na een
bronwijziging en commit de output mee.

## Bijdragen

`CONTRIBUTING.md` is nog open (zie [improvements #1.18](improvements.md)).
Tot die er is: een nieuwe doc volgt de bestaande structuur (ADR ↔ use-case ↔
handleiding), en kruisverwijzingen worden bijgewerkt in deze index én in de
top-level [`README.md`](../README.md).
