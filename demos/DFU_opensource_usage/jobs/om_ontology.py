#!/usr/bin/env python3
"""DFU ontology → OpenMetadata 2.1 (open-source ontology API, no triple store needed).

Called by om_ingest.py (step 6) and runnable on its own:

    OM_URL=http://localhost:8585/api OM_JWT_TOKEN=... python om_ontology.py [DIR]

DIR holds the files from ../semantic (deploy.sh ships them in the jobs ConfigMap):
  dfu.ontology.ttl         OWL made by semantic/export.py from the Ossie ontology
  dfu.ontology.yaml        the Ossie ontology (for the glossary links)
  dfu.mapping.yaml         Ossie mapping: semantic-model fields -> ontology
  dfu.semantic_model.yaml  Ossie semantic model: datasets -> Trino tables

1. Ontology `dfu_opensource_usage` (layer L3, owner dfu_team, domain DFU).
2. Import: the OWL file plus one skos:closeMatch per Ossie `om:glossaryTerm`
   annotation (to the term's OpenMetadata IRI). The import is previewed against
   the working revision; only if it changes something is it applied (change set)
   and captured as a new, active release.
3. Bindings: every concept is bound to the gold/silver tables its Ossie mapping
   reads, each mapped column to the ontology property it populates. Bindings
   are catalog links: they take effect at once, outside releases.
Idempotent: a second run with the same files changes nothing.
"""
from __future__ import annotations

import json
import os
import re
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

import requests
import yaml

ONTOLOGY = "dfu_opensource_usage"
ONTOLOGY_IRI = "https://eu-sovereigndataplatform.com/ontology/dfu"
NAMESPACE = ONTOLOGY_IRI + "#"
OM_ENTITY_BASE = os.environ.get("RDF_BASE_URI", "https://open-metadata.org/").rstrip("/") + "/entity/"
TEAM, DOMAIN = "dfu_team", "DFU"


def log(msg: str) -> None:
    print(f"[dfu-ontology] {msg}", flush=True)


class OM:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    def __call__(self, method: str, path: str, body=None, params=None):
        r = self.s.request(method, f"{self.url}/v1/{path}", params=params, timeout=120,
                           data=None if body is None else json.dumps(body))
        if method == "GET" and r.status_code == 404:
            return None
        if r.status_code not in (200, 201):
            raise RuntimeError(f"{method} /v1/{path} -> HTTP {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else {}

    def by_name(self, kind: str, fqn: str):
        return self("GET", f"{kind}/name/{quote(fqn, safe='')}")

    def all(self, kind: str, **params) -> list[dict]:
        out, after = [], None
        while True:
            page = self("GET", kind, params={**params, "limit": 100, **({"after": after} if after else {})})
            out += page.get("data") or []
            after = (page.get("paging") or {}).get("after")
            if not after:
                return out


def norm(name: str) -> str:
    """OWL/OpenMetadata names are re-cased by the converter (eu27_pushers -> eu_27_pushers)."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ---------------------------------------------------------------------------
# 1 + 2. Ontology and its active release
# ---------------------------------------------------------------------------
def ensure_ontology(om: OM) -> dict:
    onto = om.by_name("ontologies", ONTOLOGY)
    if onto:
        return onto
    team, domain = om.by_name("teams", TEAM), om.by_name("domains", DOMAIN)
    onto = om("POST", "ontologies", {
        "name": ONTOLOGY, "displayName": "DFU — Open source in Europe", "layer": "L3",
        "iri": ONTOLOGY_IRI, "namespace": NAMESPACE, "provider": "automation",
        "description": "Business concepts of the DFU_opensource_usage demo: economies, their quarterly "
                       "GitHub activity, license families and programming languages. Source of truth: the "
                       "Apache Ossie ontology in `demos/DFU_opensource_usage/semantic/dfu.ontology.yaml`; "
                       "imported as OWL by the DFU DAG. Concepts are bound to the gold marts.",
        "owners": [{"id": team["id"], "type": "team"}] if team else [],
        "domains": [domain["fullyQualifiedName"]] if domain else []})
    log(f"created ontology {ONTOLOGY}")
    return onto


def glossary_links(om: OM, ontology: dict) -> str:
    """Turtle for the concepts' links to OpenMetadata glossary terms."""
    lines = ["@prefix skos: <http://www.w3.org/2004/02/skos/core#> ."]
    for concept in ontology["concepts"]:
        fqn = (concept.get("annotations") or {}).get("om:glossaryTerm")
        if not fqn:
            continue
        term = om.by_name("glossaryTerms", fqn)
        if term is None:
            log(f"  ! glossary term {fqn} not found; {concept['name']} stays unlinked")
            continue
        lines.append(f"<{NAMESPACE}{concept['name']}> skos:closeMatch <{OM_ENTITY_BASE}glossaryTerm/{term['id']}> .")
    return "\n".join(lines) + "\n"


def import_and_release(om: OM, onto: dict, turtle: str) -> None:
    oid = onto["id"]
    preview = om("POST", f"ontologies/{oid}/imports/preview",
                 {"format": "turtle", "fileName": "dfu.ontology.ttl", "data": turtle})
    counts = preview["summary"]["counts"]
    changes = sum(v for k, v in counts.items() if k.startswith(("new", "updated")))
    skipped = preview["summary"].get("skippedStatements", {}).get("total", 0)
    log(f"import preview: {counts} ({skipped} statements OpenMetadata does not model)")
    if changes:
        cs = om("POST", "ontologyChangeSets", {**preview["changeSet"], "name": f"ossie-import-{uuid.uuid4().hex[:8]}",
                                               "displayName": "Import from Apache Ossie",
                                               "description": "OWL generated from the DFU Ossie ontology."})
        session = str(uuid.uuid4())
        lease = om("POST", "ontologyEditLocks/acquire", {"resourceType": "ontologyChangeSet", "resourceId": cs["id"],
                                                         "sessionId": session, "leaseSeconds": 300})
        om("POST", f"ontologyChangeSets/{cs['id']}/apply", {"lease": {"sessionId": session, "version": lease["version"]}})
        log(f"applied change set {cs['name']} ({len(cs.get('operations') or [])} operations)")
    state = om("GET", f"ontologies/{oid}/state")
    if changes or not state.get("lastReleaseRevision"):
        body = {"expectedWorkingRevision": state["workingRevision"],
                "releaseNotes": "Imported from the Apache Ossie ontology (semantic/export.py)."}
        if state.get("lastReleaseRevision"):
            body.update(versionBump="minor", expectedLatestReleaseRevision=state["lastReleaseRevision"])
        release = om("POST", f"ontologies/{oid}/releases", body)
        state = om("GET", f"ontologies/{oid}/state")
        om("PUT", f"ontologies/{oid}/activation",
           {"releaseId": release["id"], "expectedActivationRevision": state["activationRevision"]})
        log(f"release {release['name']} (version {release.get('version')}) is active")
    else:
        log("ontology unchanged; active release kept")


# ---------------------------------------------------------------------------
# 3. Bindings: concepts -> tables, columns -> properties (from the Ossie mapping)
# ---------------------------------------------------------------------------
def field_column(expr: str, datasets: dict) -> tuple[str, str] | None:
    """'dataset.field [WHERE (...)]' -> (table FQN, column), if the field is a plain column."""
    m = re.match(r"\s*(\w+)\.(\w+)", expr)
    if not m or m.group(1) not in datasets:
        return None
    ds = datasets[m.group(1)]
    sql = ((ds["fields"].get(m.group(2)) or {}).get("expression") or {}).get("sql")
    if not sql or not re.fullmatch(r"\w+", sql):
        return None  # computed field (e.g. a concatenated key): nothing to bind
    return ds["table"], sql


def mapping_bindings(mapping: dict, ontology: dict, sm: dict) -> dict[str, dict[str, dict[str, str]]]:
    """{concept: {table FQN: {column: 'Owner.relationship'}}}"""
    datasets = {}
    for ds in sm["datasets"]:
        parts = [p.strip('"') for p in ds["source"].split(".")]
        datasets[ds["name"]] = {"table": "trino." + ".".join(parts),
                                "fields": {f["name"]: f for f in ds.get("fields") or []}}
    concepts = {c["name"]: c for c in ontology["concepts"]}

    def owner(concept: str, rel: str) -> str | None:
        while concept:
            c = concepts[concept]
            if any(r["name"] == rel for r in c.get("relationships") or []):
                return f"{concept}.{rel}"
            concept = next(iter(c.get("extends") or []), None)
            concept = concept if concept in concepts else None
        return None

    out: dict[str, dict[str, dict[str, str]]] = {}

    def bind(concept: str, rel: str, expr: str | None) -> None:
        hit = field_column(expr, datasets) if expr else None
        prop = owner(concept, rel)
        if hit and prop:
            out.setdefault(concept, {}).setdefault(hit[0], {})[hit[1]] = prop

    def referents(concept: str, refs: list[dict]) -> None:
        for r in refs or []:
            expr = r.get("expression") or next((x.get("expression") for x in r.get("referent_mappings") or []), None)
            bind(concept, r["relationship"], expr)

    def links(concept: str, node: dict) -> None:
        om_ = node.get("object_mapping") or {}
        referents(concept, om_.get("referent_mappings"))
        if node.get("relationship") and om_.get("expression"):
            bind(concept, node["relationship"], om_["expression"])
        for child in node.get("children") or []:
            links(concept, child)

    for cm in mapping["concept_mappings"]:
        for o in cm.get("object_mappings") or []:
            referents(cm["concept"], o.get("referent_mappings"))
        for lm in cm.get("link_mappings") or []:
            links(cm["concept"], lm)
    return out


def apply_bindings(om: OM, wanted: dict) -> None:
    concepts = {c["name"]: c for c in om.all("ontologyConcepts", ontology=ONTOLOGY)}
    props = {norm(p["name"].replace("-", ".")): p for p in om.all("ontologyProperties", ontology=ONTOLOGY)}
    for concept, tables in wanted.items():
        c = concepts.get(concept)
        if not c:
            log(f"  ! concept {concept} not in OpenMetadata")
            continue
        current = om("GET", f"ontologyConcepts/{c['id']}/bindings") or {}
        have = {a["assetId"]: {tuple(col["columnPath"]): col["propertyId"] for col in a.get("columns") or []}
                for a in current.get("assets") or []}
        revision = current.get("revision", 0)
        for fqn, cols in tables.items():
            table = om.by_name("tables", fqn)
            if not table:
                log(f"  ! table {fqn} not in OpenMetadata yet")
                continue
            columns = []
            for col, prop in sorted(cols.items()):
                p = props.get(norm(prop))
                if p:
                    columns.append({"columnPath": [col], "propertyId": p["id"]})
                else:
                    log(f"  ! no OpenMetadata property for {prop}")
            if have.get(table["id"]) == {tuple(x["columnPath"]): x["propertyId"] for x in columns}:
                continue
            res = om("PUT", f"ontologyConcepts/{c['id']}/bindings",
                     {"expectedRevision": revision, "asset": {"assetType": "table", "assetId": table["id"],
                                                              "columns": columns}})
            revision = res.get("revision", revision + 1)
            log(f"  bound {concept} -> {fqn} ({len(columns)} columns)")
    log(f"bindings: {sum(len(t) for t in wanted.values())} concept-table bindings checked")


def publish(om: OM, directory: Path) -> None:
    ontology = yaml.safe_load((directory / "dfu.ontology.yaml").read_text())
    mapping = yaml.safe_load((directory / "dfu.mapping.yaml").read_text())
    sm = yaml.safe_load((directory / "dfu.semantic_model.yaml").read_text())
    onto = ensure_ontology(om)
    turtle = (directory / "dfu.ontology.ttl").read_text() + "\n" + glossary_links(om, ontology)
    import_and_release(om, onto, turtle)
    apply_bindings(om, mapping_bindings(mapping, ontology, sm))


if __name__ == "__main__":
    url = os.environ.get("OM_URL", "http://openmetadata.odap-meta.svc.cluster.local:8585/api")
    publish(OM(url, os.environ["OM_JWT_TOKEN"]), Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent))
