"""Tidy the OWL that ossie-converters/owl writes; run by export.py inside that
converter's environment (it has rdflib).

  python owl_postprocess.py ONTOLOGY.ttl dfu.ontology.yaml > OUT.ttl

* Drops the LinkML bookkeeping on the ontology header (sh:declare prefix blocks,
  vann:preferredNamespace*) and the declarations of those annotation properties:
  OpenMetadata would import each as a property of the DFU ontology.
* Puts back the alignment the converter drops: an Ossie annotation
  `skos:closeMatch: <IRI>` (also exact/broad/narrow/relatedMatch) on a concept or
  relationship becomes that SKOS triple on the OWL class or property.
  OpenMetadata imports these as concept mappings.
"""
from __future__ import annotations

import re
import sys

import yaml
from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, SH, SKOS

VANN = Namespace("http://purl.org/vocab/vann/")
MATCH = {"skos:exactMatch", "skos:closeMatch", "skos:broadMatch", "skos:narrowMatch", "skos:relatedMatch"}


def norm(name: str) -> str:
    """The converter re-cases names (eu27_pushers -> eu_27_pushers): compare loosely."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def main(ttl: str, ontology_yaml: str) -> None:
    g = Graph()
    g.parse(ttl, format="turtle")
    for onto in g.subjects(RDF.type, OWL.Ontology):
        for node in list(g.objects(onto, SH.declare)):
            g.remove((node, None, None))
        g.remove((onto, SH.declare, None))
        for p in (VANN.preferredNamespacePrefix, VANN.preferredNamespaceUri):
            g.remove((onto, p, None))
    # ...and their declarations (header-only annotation properties).
    for p in (SH.declare, SH.prefix, SH.namespace, VANN.preferredNamespacePrefix,
              VANN.preferredNamespaceUri, DCTERMS.description):
        g.remove((p, RDF.type, OWL.AnnotationProperty))

    classes = {norm(str(c).rsplit("#", 1)[-1]): c for c in g.subjects(RDF.type, OWL.Class)}
    props = {norm(str(p).rsplit("#", 1)[-1]): p
             for kind in (OWL.ObjectProperty, OWL.DatatypeProperty) for p in g.subjects(RDF.type, kind)}

    def align(subject: URIRef | None, annotations: dict | None, what: str) -> None:
        for key, iri in (annotations or {}).items():
            if key in MATCH:
                if subject is None:
                    sys.exit(f"owl_postprocess: no OWL term for {what}")
                g.add((subject, SKOS[key.split(":", 1)[1]], URIRef(iri)))

    doc = yaml.safe_load(open(ontology_yaml))
    for concept in doc["concepts"]:
        align(classes.get(norm(concept["name"])), concept.get("annotations"), concept["name"])
        for rel in concept.get("relationships") or []:
            name = f"{concept['name']}.{rel['name']}"
            align(props.get(norm(name)), rel.get("annotations"), name)

    g.bind("skos", SKOS)
    sys.stdout.write(g.serialize(format="turtle"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
