#!/usr/bin/env python3
"""Ossie mapping -> Ontop mapping (.obda): a virtual knowledge graph over Trino.

    python3 ossie_to_obda.py [SEMANTIC_MODEL] > generated/dfu.obda

Ontop (https://ontop-vkg.org) answers SPARQL by rewriting it to SQL on Trino, with
the classes and properties of generated/dfu.ontology.ttl. Each concept the Ossie
mapping populates from a table becomes one Ontop mapping:
  subject   <ns>Concept/{key columns}, keyed by identify_by (a subtype uses the IRI
            scheme of its root type, so a EuropeanCountry is the same node as its
            Economy)
  a         the concept's OWL class
  property  each mapped relationship: a literal; a link to the entity's IRI if its
            role is an entity type; or a link to the named individual if its role
            is an enumerated value type (the OWL makes those classes, see owl/)
Not mapped: unary relationships (eu_member) and filtered expressions (WHERE).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "jobs"))
from om_ontology import NAMESPACE, field_column  # noqa: E402  (shared parsing of the mapping)


def main(semantic_model: Path) -> None:
    onto = yaml.safe_load((HERE / "dfu.ontology.yaml").read_text())
    mapping = yaml.safe_load((HERE / "dfu.mapping.yaml").read_text())
    sm = yaml.safe_load(semantic_model.read_text())
    concepts = {c["name"]: c for c in onto["concepts"]}
    datasets = {}
    for ds in sm["datasets"]:
        parts = [p.strip('"') for p in ds["source"].split(".")]
        datasets[ds["name"]] = {"table": "trino." + ".".join(parts), "sql": ".".join(parts),
                                "fields": {f["name"]: f for f in ds.get("fields") or []}}

    def enumerated(c: dict) -> bool:
        return c["type"] == "ValueType" and any(re.search(r"==\s*'", e) for e in c.get("requires") or [])

    def root(name: str) -> str:
        while concepts[name].get("extends") and concepts[name]["extends"][0] in concepts:
            name = concepts[name]["extends"][0]
        return name

    def rel(concept: str, name: str) -> tuple[str, dict] | None:
        while concept in concepts:
            for r in concepts[concept].get("relationships") or []:
                if r["name"] == name:
                    return concept, r
            concept = (concepts[concept].get("extends") or [None])[0]
        return None

    def col(expr: str | None) -> tuple[str, str] | None:  # -> (dataset, column)
        if not expr or "WHERE" in expr:
            return None
        hit = field_column(expr, datasets)
        return (expr.split(".")[0].strip(), hit[1]) if hit else None

    # (concept, dataset) -> {"keys": {rel: column}, "props": {rel: column}}
    found: dict[tuple[str, str], dict] = {}

    def referents(concept: str, refs, into: dict) -> None:
        for r in refs or []:
            expr = r.get("expression") or next((x.get("expression") for x in r.get("referent_mappings") or []), None)
            hit = col(expr)
            if hit:
                into.setdefault(hit[0], {})[r["relationship"]] = hit[1]

    def links(concept: str, node: dict) -> None:
        keys: dict = {}
        om_ = node.get("object_mapping") or {}
        referents(concept, om_.get("referent_mappings"), keys)
        for ds, k in keys.items():
            found.setdefault((concept, ds), {"keys": {}, "props": {}})["keys"].update(k)
        for child in node.get("children") or []:
            hit = col((child.get("object_mapping") or {}).get("expression"))
            if hit and child.get("relationship"):
                found.setdefault((concept, hit[0]), {"keys": {}, "props": {}})["props"][child["relationship"]] = hit[1]

    for cm in mapping["concept_mappings"]:
        for o in cm.get("object_mappings") or []:
            keys: dict = {}
            referents(cm["concept"], o.get("referent_mappings"), keys)
            for ds, k in keys.items():
                found.setdefault((cm["concept"], ds), {"keys": {}, "props": {}})["keys"].update(k)
        for lm in cm.get("link_mappings") or []:
            links(cm["concept"], lm)

    def iri(concept: str, keys: dict[str, str]) -> str:
        ident = concepts[root(concept)].get("identify_by") or concepts[concept].get("identify_by") or []
        return f":{root(concept)}/" + "/".join("{" + keys[k] + "}" for k in ident)

    out = ["[PrefixDeclaration]", f":\t\t{NAMESPACE}", "", "[MappingDeclaration] @collection [["]
    for (concept, ds), m in sorted(found.items()):
        keys = m["keys"]
        if not all(k in keys for k in concepts[root(concept)].get("identify_by") or []):
            continue
        triples = [f"a :{concept}"]
        cols = set(keys.values())
        for name, column in {**keys, **m["props"]}.items():
            hit = rel(concept, name)
            if not hit:
                continue
            owner, r = hit
            prop = f":{owner}.{re.sub(r'(?<=[a-z])(?=[0-9])', '_', r['name'])}"  # converter: eu27 -> eu_27
            role = (r.get("roles") or [{}])[0].get("concept")
            if role in concepts and enumerated(concepts[role]):
                # The OWL makes an enumerated value type a class of named individuals,
                # <ns>Region.WESTERN_EUROPE for 'Western Europe': link to the individual.
                key = f"{column}_key"
                triples.append(f"{prop} :{role}.{{{key}}}")
                cols.add(f"upper(replace({column}, ' ', '_')) AS {key}")
            elif role in concepts and concepts[role]["type"] == "EntityType":
                ident = concepts[root(role)].get("identify_by") or []
                if len(ident) != 1:
                    continue
                triples.append(f"{prop} :{root(role)}/{{{column}}}")
            else:
                triples.append(f"{prop} {{{column}}}")
            if not (role in concepts and enumerated(concepts[role])):
                cols.add(column)
        out += [f"mappingId\t{concept}-{ds}",
                f"target\t\t{iri(concept, keys)} " + " ; ".join(triples) + " .",
                f"source\t\tSELECT {', '.join(sorted(cols))} FROM {datasets[ds]['sql']}", ""]
    out.append("]]")
    print("\n".join(out))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "generated" / "dfu.semantic_model.yaml")
