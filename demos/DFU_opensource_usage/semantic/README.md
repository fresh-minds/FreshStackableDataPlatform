# Semantic layer of the DFU demo: dbt → Apache Ossie → OWL, OpenMetadata, Ontop

Decision and research: `docs/adr/0014-semantic-layer-ossie-and-ontologies.md`.

```
dbt/models/semantic/_semantic_models.yml   metrics + semantic models (MetricFlow)   ← edit
        │ dbt parse → semantic_manifest.json
        ▼ ossie-dbt  (+ ossie_overlay.yaml: the semi-additive metrics Ossie can't express)
generated/dfu.semantic_model.yaml           Apache Ossie semantic model              → nao
dfu.ontology.yaml                           Apache Ossie ontology (concepts)          ← edit
dfu.mapping.yaml                            Ossie mapping: semantic model → ontology  ← edit
        ├─ ossie-converters/owl + owl_postprocess.py → generated/dfu.ontology.ttl (OWL 2) → OpenMetadata
        ├─ ossie-converters/shacl                    → generated/dfu.shapes.ttl  (SHACL)
        ├─ ossie_to_obda.py                          → generated/dfu.obda        (Ontop)
        └─ render_page.py                            → generated/semantic-layer.html → portal tile
```

## Regenerate after an edit

```bash
python3 export.py          # needs git, uv and docker; writes generated/
python3 export.py --check  # fails if generated/ is out of date
../deploy.sh               # ships the files; the next DAG run publishes them
```

`export.py` pins `apache/ossie` and `apache/ossie-converters` to git commits
(Ossie has no release yet) and runs `dbt parse` in the platform's dbt image. All
three Ossie documents are checked with the spec's own validator.

## Where the files are used

| Consumer | How |
|---|---|
| **OpenMetadata** | `jobs/om_ontology.py` (step 6 of the `openmetadata_catalog` task) imports the OWL into ontology `dfu_opensource_usage`, captures and activates a release when it changed, links concepts to the `OpenSourceEurope` glossary terms, and binds each concept to the tables and columns that `dfu.mapping.yaml` names. Idempotent. Open-source OpenMetadata has **no UI** for ontologies (Ontology Studio is Collate-only): use the API, e.g. `GET /api/v1/ontologies/name/dfu_opensource_usage`, `GET /api/v1/ontologyConcepts?ontology=dfu_opensource_usage`, `GET /api/v1/ontologyConcepts/{id}/bindings`, `POST /api/v1/ontologyConcepts/{id}/query` (generates SQL). |
| **Portal** | Tile *Semantic layer* (`/semantic-layer/`) embeds `generated/semantic-layer.html` (made by `render_page.py`): concept graph, concepts with their meaning and column bindings, metrics with their SQL, value types, datasets, and links to these files. `jobs/docs_server.py` serves it at `/dfu-semantic/` behind the portal login (ingress `dfu-dbt-docs-sso`); the portal image is `platform-overlays/k3d-odap/portal-patch` step 8. |
| **nao** | `deploy.sh` puts the semantic model and the ontology into ConfigMap `dfu-opensource-usage-semantic`; nao copies them to `/app/context/semantic/` at start (`RULES.md`, section *Business definitions*). |
| **MCP server** | `platform-overlays/k3d-odap/24-mcp` mounts `dfu-opensource-usage-semantic` and `dfu-opensource-usage-semantic-mapping` (the mapping, ConfigMap of its own so nao's context stays the same): `query_metrics` compiles metrics from the semantic model, `explore_ontology` shows concepts and, from the mapping, the tables and columns that hold them (FS ADR-0015). |
| **Ontop** (not deployed) | `generated/dfu.obda` + `generated/dfu.ontology.ttl` give a SPARQL endpoint over the gold/silver tables, see below. |
| **SHACL** | `generated/dfu.shapes.ttl` checks RDF data against the ontology (pySHACL). |

## Try SPARQL with Ontop (local, read-only)

Ontop queries Trino with **one** account for every SPARQL caller. That bypasses
per-user OPA grants (ADR-0012), so it is not deployed. To try it locally as
`nao-agent`:

```bash
kubectl -n odap-platform port-forward --address 172.17.0.1 svc/trino-coordinator 18443:8443 &
mkdir -p /tmp/ontop/jdbc && curl -sfLo /tmp/ontop/jdbc/trino-jdbc-477.jar \
  https://repo1.maven.org/maven2/io/trino/trino-jdbc/477/trino-jdbc-477.jar
cp generated/dfu.obda generated/dfu.ontology.ttl /tmp/ontop/
umask 077; printf 'ONTOP_DB_PASSWORD=%s\n' "$(kubectl -n odap-platform get secret trino-static-users \
  -o jsonpath='{.data.nao-agent}' | base64 -d)" > /tmp/ontop/ontop.env
docker run -d --name dfu-ontop -p 127.0.0.1:18090:8080 --env-file /tmp/ontop/ontop.env \
  -e ONTOP_DB_URL='jdbc:trino://172.17.0.1:18443/gold/dfu_opensource_usage_gold?SSL=true&SSLVerification=NONE' \
  -e ONTOP_DB_USER=nao-agent -e ONTOP_DB_DRIVER=io.trino.jdbc.TrinoDriver \
  -e ONTOP_MAPPING_FILE=/opt/m/dfu.obda -e ONTOP_ONTOLOGY_FILE=/opt/m/dfu.ontology.ttl \
  -v /tmp/ontop:/opt/m:ro -v /tmp/ontop/jdbc:/opt/ontop/jdbc:ro ontop/ontop:5.5.0
# open http://127.0.0.1:18090 for the SPARQL portal; afterwards:
docker rm -f -v dfu-ontop; rm /tmp/ontop/ontop.env
```

Example (developer density per European region in the latest quarter; identical
to the SQL on `mart_oss_country_quarter`):

```sparql
PREFIX : <https://eu-sovereigndataplatform.com/ontology/dfu#>
SELECT ?region (SUM(?dev) AS ?developers) (1000 * SUM(?dev) / SUM(?pop) AS ?per_1000)
WHERE {
  { SELECT (MAX(?q2) AS ?q) WHERE { ?o2 :EconomyQuarter.quarter ?q2 } }
  ?obs a :EconomyQuarter ; :EconomyQuarter.economy ?c ; :EconomyQuarter.quarter ?q ; :EconomyQuarter.developers ?dev .
  ?c a :EuropeanCountry ; :EuropeanCountry.region ?region ; :EuropeanCountry.population ?pop .
}
GROUP BY ?region ORDER BY DESC(?per_1000)
```

## Known limits (Ossie 0.3.0.dev0, converters @ 0db0231)

- Semi-additive metrics (quarterly snapshots) can't be expressed in Ossie; they
  are re-added as per-quarter SQL with `ai_context` in `ossie_overlay.yaml`.
  Year-over-year growth (an offset window) is not exported at all.
- The OWL/SHACL converters handle binary relationships only, so quarterly facts
  are observation entities (`EconomyQuarter`, …), the RDF Data Cube pattern.
- The converters drop annotations; `owl_postprocess.py` re-adds the `skos:*Match`
  alignments. Glossary links are added at publish time (instance-specific IRIs).
- OpenMetadata skips `owl:hasKey`, cardinalities, restricted ranges and the
  enumeration individuals on import.
