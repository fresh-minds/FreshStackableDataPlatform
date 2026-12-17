# ADR-0014: Semantic layer in dbt, exchanged as Apache Ossie; ontologies in OpenMetadata

| Status | **Accepted** for the DFU demo; platform-wide rollout open |
|---|---|
| Date | 2026-12-17 |
| Deciders | Platform Architect |
| Related | ADR-0004 (OpenMetadata), ADR-0005 (dbt-trino), ADR-0012 (access requests), ADR-0013 (Trino authentication) |

## Context

The platform had no semantic layer. Metric definitions lived in dbt SQL, in
Superset charts and, for the AI agent nao, in a hand-written `RULES.md`. The
same KPI could be computed three ways. Two open standards are now relevant:

- **Apache Ossie** (incubating since 2026-06, formerly Open Semantic
  Interchange; Snowflake, Microsoft, Google, dbt Labs and others). It is a
  vendor-neutral YAML format for semantic models (datasets, relationships,
  metrics, `ai_context` for AI agents) and, since spec 0.3.0.dev0, a
  lightweight **ontology** layer (concepts, relationships, identifiers, rules)
  with **mapping** documents that tie concepts to semantic-model fields.
  It is a file format with converters (`apache/ossie-converters`), not a
  service. There is no release and no PyPI package yet.
- **W3C ontology standards** (OWL 2, SKOS, SHACL, RDF, SPARQL), with a mature
  open-source ecosystem.

We researched the open-source ontology tooling and tested what fits this stack
(Trino 477 with password/JWT authentication and OPA, dbt-trino 1.9,
OpenMetadata 2.1.2, ARM64, Kubernetes) on the live cluster.

## Research: what exists and what works here

| Tool | What it is | Fit here | Tested |
|---|---|---|---|
| **OpenMetadata 2.1 ontology API** (open source) | Ontologies, concepts, properties, axioms, releases; OWL/Turtle/JSON-LD/CSV import; **concept bindings** to tables and columns; SQL generation from bindings; SKOS concept mappings | **Good**: it is our catalog already; no extra component needed. **But:** the open-source UI has no ontology screens. Ontology Studio is Collate-only, and the Ontology Explorer shows glossaries only. Ontologies are API-only. | Yes: import, release, bindings, SQL generation |
| OpenMetadata RDF knowledge graph (Beta) | Mirrors the whole catalog as RDF in Apache Jena Fuseki (DCAT, PROV-O lineage, SKOS, ODRL); SPARQL playground; SHACL; MCP tools for agents | Possible later. Needs a Fuseki deployment and `RDF_ENABLED` on OpenMetadata. Catalog-wide SPARQL is admin-only. Inference was removed in 2.1.2. | No (off on live) |
| **Apache Ossie + converters** | Semantic model + ontology + mapping as YAML; dbt (both directions), OWL, RDFS and SHACL converters (via LinkML) | **Good** as the exchange format. Drafts change; pin to a commit. | Yes: dbt→Ossie, Ossie→OWL/SHACL, validator |
| **Ontop 5.5** (Apache-2.0) | Virtual knowledge graph: SPARQL rewritten to SQL, no data copied; Trino supported since 5.0.2; multi-arch image | **Works** with Trino 477 (TLS + password). **But** it uses one database account for every SPARQL caller, which bypasses per-user OPA grants. Only safe for public data or behind its own access control. | Yes: SPARQL over the live marts, results identical to SQL |
| pySHACL | SHACL validation in Python | Good for data-quality checks against the ontology | Yes: conforms; injected violations caught |
| Apache Jena Fuseki / Eclipse RDF4J / Oxigraph / QLever | Triple stores with SPARQL endpoints | Only needed for a materialised graph (OpenMetadata RDF needs Fuseki). QLever warns about an ARM64 kernel bug in Linux 7.0–7.1.8. | No |
| Apache Gravitino 2.0 | Catalog with Ossie semantic models and ontologies, Trino connector | Overlaps with Hive Metastore + OpenMetadata; a second catalog. Not now. | No |
| LinkML | Schema language; generates OWL/SHACL/JSON Schema | Used inside the Ossie OWL/SHACL converters; no separate role | Indirectly |
| Protégé / WebProtégé, VocBench 3, Skosmos | Ontology and SKOS vocabulary editors and browsers | Useful for ontology authors (desktop Protégé on OWL exports); Skosmos (3.6, active) if a public vocabulary site is wanted. | No |
| Morph-KGC | R2RML/RML materialiser | No Trino support listed (SQLAlchemy sources only) | No |
| Wren AI | Open semantic layer for GenBI | No Trino in its source list; row/column security is commercial | No |
| DPV + ODRL (W3C) | Vocabularies for purposes and usage policies | Interesting for access requests (purpose of use) mapped to OPA, but there is no ready DPV/ODRL→Rego tooling | No |

## Findings from the pilot (DFU demo)

1. **dbt → Ossie drops semi-additive metrics.** The Innovation Graph counts are
   quarterly snapshots (`non_additive_dimension` in MetricFlow). Ossie 0.3 has
   no construct for this: "semi-additive selection" is out of scope
   (core-spec, relational semantics 5.3), so `ossie-dbt` dropped every metric
   except `git_pushes`. We add those metrics back as plain Ossie SQL with
   `ai_context` ("group by quarter, never sum across quarters")
   (`semantic/ossie_overlay.yaml`).
2. **Version skew inside Ossie.** The spec renamed the ontology's `ontology:`
   list to `concepts:` (#850); the converters still pin the old spec. The export
   rewrites the document for the converters.
3. **The OWL converter supports only binary relationships.** A fact such as
   "Economy in Quarter has N developers" came out as a property that meant
   "has at most one quarter". We modelled quarterly figures as observation
   entities (`EconomyQuarter`, …, identified by subject + quarter), the W3C
   RDF Data Cube pattern; everything then survives into OWL, SHACL, OpenMetadata
   and Ontop.
4. **The OWL converter drops annotations**, including alignments to schema.org,
   SPDX and Data Cube. `owl_postprocess.py` puts them back as `skos:*Match`;
   OpenMetadata imports them as concept mappings.
5. **OpenMetadata import** skips enumeration individuals, restricted ranges,
   `owl:hasKey` and cardinality restrictions (44 statements). The concept
   structure and properties come through. Hard delete of an ontology with
   releases is refused (archive instead).
6. **Bindings are the bridge.** An Ossie mapping ("concept X is populated from
   dataset field Y") translates directly into OpenMetadata concept bindings
   (concept → table, property → column) and into an Ontop mapping. One source
   of truth, three consumers.
7. **OpenMetadata SQL generation** from bindings works per concept. Joins
   between concepts start from the concept's first binding and need declared
   foreign keys, so multi-table questions don't work yet.

## Decision

1. **Metrics are defined once, in dbt** (`semantic_models` + `metrics`,
   MetricFlow spec), next to the models they describe.
2. **Apache Ossie is the exchange format.** `semantic/export.py` generates the
   Ossie semantic model from `dbt parse`. It checks the hand-written Ossie
   ontology and mapping with the Ossie validator and writes OWL, SHACL and an
   Ontop mapping. The tools are pinned to git commits; the generated files are
   committed (`export.py --check` detects drift).
3. **OpenMetadata holds the ontology** (OWL import, releases) and binds its
   concepts to the marts. The DFU DAG runs this as an idempotent step
   (`jobs/om_ontology.py`). The existing glossary stays the business-facing UI;
   concepts link to their glossary terms.
4. **nao reads the Ossie files** (semantic model with metric formulas and
   `ai_context`, plus the ontology) from its context directory.
5. **Not deployed:** Ontop (identity problem above), the OpenMetadata RDF graph
   (Fuseki, Beta), Gravitino. Each is a separate decision when a use case asks
   for SPARQL or a materialised graph.

## Consequences

- One definition of each metric, readable by people (dbt docs), AI (nao),
  the catalog (OpenMetadata) and, through Ossie converters, other tools such as
  Cube, Snowflake or Databricks.
- The ontology is versioned like code (Ossie YAML in git) and released in
  OpenMetadata. Its concepts are bound to tables and columns, so the catalog
  knows what a column *means*, beyond its name.
- Ossie is a draft: expect breaking changes before 0.3.0. Bumping the pinned
  commits means re-running `export.py` and reviewing the diff of `generated/`.
- MetricFlow cannot query the metrics yet: `dbt-metricflow` needs dbt-core ≥ 1.11
  (we run 1.9). The time spine `metricflow_time_spine` (silver) is already built.
- The open-source OpenMetadata UI does not show the ontology. Users see the
  glossary there; the ontology itself is shown by the portal tile *Semantic
  layer* (`/semantic-layer/`), a page generated from the Ossie files
  (`semantic/render_page.py`): concept graph, column bindings, metric formulas.

## Alternatives considered

- **Ossie (or the ontology) as the source and dbt generated from it:** rejected
  for now. dbt is where engineers work, and the dbt→Ossie path is the mature
  converter direction.
- **A full RDF stack (Fuseki + R2RML materialisation):** copies the data, and a
  triple store adds a component with its own access control. Not justified for
  the current questions.
- **Ontop as a SPARQL endpoint for everyone:** it works technically, but every
  caller would query Trino as one service account and bypass the ADR-0012
  grants. Possible only for public data, or with an authenticating proxy that
  maps users to per-role endpoints.
- **Cube / Wren AI as a semantic engine:** a new serving component with its own
  SSO and authorization; Wren AI lacks Trino support in its source list.

## Verification (2026-12-17, live cluster)

- `dbt parse` validates the semantic layer; Ossie validator: semantic model,
  ontology and mapping pass.
- OpenMetadata: ontology `dfu_opensource_usage` (release 3 active), 9 concepts,
  19 properties, 9 concept mappings (glossary, schema.org, SPDX, Data Cube),
  9 concept-table bindings. A DFU DAG run (8/8 tasks) re-ran the step and
  changed nothing.
- Ontop 5.5.0 (local container, user `nao-agent`): SPARQL "developers per 1,000
  inhabitants per European region, latest quarter" returned exactly the figures
  of the equivalent SQL; subclass reasoning (EuropeanCountry ⊑ Economy) works.
- pySHACL: the 7,962 triples materialised through Ontop conform to the generated
  shapes; a negative count and a second quarter on one observation are reported.
- Portal tile *Semantic layer* (portal image `public-20261217-semantic-layer`):
  checked in a browser after a Keycloak login; without login `/dfu-semantic/`
  redirects to the sign-in.
