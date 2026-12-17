#!/usr/bin/env python3
"""Render the DFU semantic layer as one self-contained HTML page.

    python3 render_page.py generated/dfu.semantic_model.yaml > generated/semantic-layer.html

The page is the portal's "Semantic layer" tile (served by jobs/docs_server.py at
/dfu-semantic/). It shows, from the Ossie documents only:
  * the concept graph of dfu.ontology.yaml (observations, entities, "is a" links);
  * every concept with its relationships, their meaning and the table columns
    the mapping binds them to (the same bindings om_ontology.py sends to OpenMetadata);
  * the metrics of the semantic model with their SQL, and the dbt metrics Ossie
    cannot express;
  * value types and datasets, with links to OpenMetadata and the source files.
No external resources: the portal's Content-Security-Policy and offline use.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DBT_METRICS = HERE.parent / "dbt" / "models" / "semantic" / "_semantic_models.yml"
sys.path.insert(0, str(HERE.parent / "jobs"))
from om_ontology import ONTOLOGY_IRI, mapping_bindings  # noqa: E402  (same bindings as OpenMetadata)

OM_PUBLIC = "https://openmetadata.eu-sovereigndataplatform.com"
OBSERVATION = "http://purl.org/linked-data/cube#Observation"
FILES = [  # served next to the page by docs_server.py
    ("dfu.ontology.yaml", "Ossie ontology (source)"),
    ("dfu.mapping.yaml", "Ossie mapping onto the semantic model (source)"),
    ("dfu.semantic_model.yaml", "Ossie semantic model: datasets and metrics (generated)"),
    ("dfu.ontology.ttl", "OWL 2 ontology, as imported into OpenMetadata (generated)"),
    ("dfu.shapes.ttl", "SHACL shapes for validating data (generated)"),
    ("dfu.obda", "Ontop mapping: SPARQL over Trino (generated)"),
]
SKOS = {"skos:closeMatch": "close match", "skos:broadMatch": "broader", "skos:relatedMatch": "related",
        "skos:exactMatch": "same as", "skos:narrowMatch": "narrower"}


def e(s) -> str:
    return html.escape(str(s), quote=True)


def short_table(fqn: str) -> str:
    return fqn.removeprefix("trino.")


def om_link(path: str, text: str, cls: str = "") -> str:
    """Link into OpenMetadata; the script swaps the host on *.odap.local."""
    c = f' class="{cls}"' if cls else ""
    return f'<a{c} data-om href="{OM_PUBLIC}{e(path)}" target="_blank" rel="noopener">{text}</a>'


def verbal(text: str, concepts: dict) -> str:
    """'{EconomyQuarter} counts {Count} git pushes': concepts bold, values italic."""
    def sub(mo: re.Match) -> str:
        name = mo.group(1)
        if concepts.get(name, {}).get("type") == "ValueType":
            return f'<i class="val">{e(name)}</i>'
        return f"<b>{e(name)}</b>"
    parts = re.split(r"(\{\w+\})", text)
    return "".join(sub(re.match(r"\{(\w+)\}", s)) if re.fullmatch(r"\{\w+\}", s) else e(s) for s in parts)


def curie(value: str, prefixes: dict) -> str:
    for p, ns in prefixes.items():
        if value.startswith(ns):
            return f"{p}:{value[len(ns):]}"
    return re.sub(r"^https?://", "", value)


class Model:
    def __init__(self, semantic_model: Path):
        self.onto = yaml.safe_load((HERE / "dfu.ontology.yaml").read_text())
        self.mapping = yaml.safe_load((HERE / "dfu.mapping.yaml").read_text())
        self.sm = yaml.safe_load(semantic_model.read_text())
        self.overlay = yaml.safe_load((HERE / "ossie_overlay.yaml").read_text())
        self.dbt = yaml.safe_load(DBT_METRICS.read_text())
        self.concepts = {c["name"]: c for c in self.onto["concepts"]}
        self.entities = [c for c in self.onto["concepts"] if c["type"] == "EntityType"]
        self.values = [c for c in self.onto["concepts"] if c["type"] == "ValueType"]
        self.bindings = mapping_bindings(self.mapping, self.onto, self.sm)

    def parent(self, c: dict) -> str | None:
        return next((p for p in c.get("extends") or [] if p in self.concepts), None)

    def is_observation(self, c: dict) -> bool:
        return (c.get("annotations") or {}).get("skos:broadMatch") == OBSERVATION

    def relationships(self, name: str) -> list[tuple[str, dict]]:
        """(owner, relationship) for the concept's own and inherited relationships."""
        out, seen = [], set()
        while name:
            c = self.concepts[name]
            for r in c.get("relationships") or []:
                if r["name"] not in seen:
                    seen.add(r["name"])
                    out.append((name, r))
            name = self.parent(c)
        return out

    def identity(self, name: str) -> list[str]:
        while name:
            c = self.concepts[name]
            if c.get("identify_by"):
                return c["identify_by"]
            name = self.parent(c)
        return []

    def role(self, r: dict) -> str | None:
        roles = r.get("roles") or []
        return roles[0]["concept"] if roles else None

    def columns(self, concept: str, owner: str, rel: str) -> list[tuple[str, str]]:
        prop = f"{owner}.{rel}"
        return [(t, col) for t, cols in (self.bindings.get(concept) or {}).items()
                for col, p in cols.items() if p == prop]


# ---------------------------------------------------------------------------
# Concept graph (SVG): observations on top, the entities they describe below,
# subtypes under their parent. Every edge runs straight down one column.
# ---------------------------------------------------------------------------
BOX_W, HEAD_H, LINE_H, PAD, COL_GAP, ROW_GAP, MARGIN = 236, 34, 20, 10, 64, 62, 24


def box_lines(m: Model, c: dict) -> list[tuple[str, str, bool]]:
    """(name, type, is_key) for the value-typed and unary relationships."""
    keys = set(m.identity(c["name"]))
    lines = []
    for owner, r in m.relationships(c["name"]):
        role = m.role(r)
        if role and m.concepts.get(role, {}).get("type") == "EntityType":
            if r["name"] in keys:
                lines.append((r["name"], role, True))
            continue  # drawn as an edge
        if owner != c["name"] and r["name"] not in keys:
            continue  # inherited attributes stay on the parent's box
        lines.append((r["name"], role or "yes / no", r["name"] in keys))
    return sorted(lines, key=lambda line: not line[2])  # identifying attributes first


def layout(m: Model) -> dict[str, tuple[int, int]]:
    """Concept name -> (column, row)."""
    pos: dict[str, tuple[int, int]] = {}
    for c in m.entities:
        if m.is_observation(c):
            pos[c["name"]] = (len(pos), 0)
    for c in m.entities:
        if not m.is_observation(c):
            continue
        for _, r in m.relationships(c["name"]):
            role = m.role(r)
            if role in m.concepts and m.concepts[role]["type"] == "EntityType" and role not in pos:
                pos[role] = (pos[c["name"]][0], 1)
    changed = True
    while changed:  # subtypes below their parent; anything left over in a new column
        changed = False
        for c in m.entities:
            p = m.parent(c)
            if c["name"] not in pos and p in pos:
                pos[c["name"]] = (pos[p][0], pos[p][1] + 1)
                changed = True
    for c in m.entities:
        if c["name"] not in pos:
            pos[c["name"]] = (max(x for x, _ in pos.values()) + 1, 1)
    return pos


def graph(m: Model) -> str:
    pos = layout(m)
    lines = {c["name"]: box_lines(m, c) for c in m.entities}
    height = {n: HEAD_H + PAD + LINE_H * max(1, len(ls)) for n, ls in lines.items()}
    rows = max(r for _, r in pos.values()) + 1
    row_h = [max([height[n] for n, (_, r) in pos.items() if r == row] or [0]) for row in range(rows)]
    row_y = [MARGIN + sum(row_h[:i]) + ROW_GAP * i for i in range(rows)]
    cols = max(c for c, _ in pos.values()) + 1
    width = MARGIN * 2 + cols * BOX_W + (cols - 1) * COL_GAP
    total_h = row_y[-1] + row_h[-1] + MARGIN

    def xy(n: str) -> tuple[int, int]:
        col, row = pos[n]
        return MARGIN + col * (BOX_W + COL_GAP), row_y[row]

    edges, boxes = [], []
    for c in m.entities:
        n = c["name"]
        x, y = xy(n)
        for owner, r in m.relationships(n):
            role = m.role(r)
            if owner != n or role not in pos or m.concepts[role]["type"] != "EntityType":
                continue
            tx, ty = xy(role)
            cx = x + BOX_W // 2
            y1, y2 = y + height[n], ty
            edges.append(
                f'<line class="edge" x1="{cx}" y1="{y1}" x2="{cx}" y2="{y2 - 2}" marker-end="url(#arrow)"/>'
                f'<text class="edge-label" x="{cx + 8}" y="{(y1 + y2) // 2 + 4}">{e(r["name"])}</text>')
        p = m.parent(c)
        if p in pos:
            px, py = xy(p)
            cx = x + BOX_W // 2
            edges.append(
                f'<line class="edge edge--isa" x1="{cx}" y1="{y}" x2="{cx}" y2="{py + height[p] + 12}"/>'
                f'<path class="isa-head" d="M{cx} {py + height[p] + 1} l-8 12 h16 z"/>'
                f'<text class="edge-label" x="{cx + 12}" y="{(y + py + height[p]) // 2 + 6}">is a</text>')
        kind = "obs" if m.is_observation(c) else "ent"
        body = []
        for i, (name, typ, key) in enumerate(lines[n] or [("(identified by its links)", "", False)]):
            ty_ = y + HEAD_H + PAD + LINE_H * i + 4
            mark = '<tspan class="key">● </tspan>' if key else ""
            body.append(f'<text class="attr" x="{x + 12}" y="{ty_}">{mark}{e(name)}'
                        f'<tspan class="attr-type"> {e(typ)}</tspan></text>')
        boxes.append(
            f'<a href="#c-{e(n)}" class="node node--{kind}"><title>{e(c.get("description", "").strip())}</title>'
            f'<rect x="{x}" y="{y}" width="{BOX_W}" height="{height[n]}" rx="10"/>'
            f'<path class="node-head" d="M{x} {y + HEAD_H} v-{HEAD_H - 10} a10 10 0 0 1 10 -10 h{BOX_W - 20} '
            f'a10 10 0 0 1 10 10 v{HEAD_H - 10} z"/>'
            f'<text class="node-title" x="{x + 12}" y="{y + 22}">{e(n)}</text>{"".join(body)}</a>')
    return (f'<svg class="graph" viewBox="0 0 {width} {total_h}" role="img" '
            f'aria-label="Concept graph of the ontology" style="max-width:{width}px">'
            '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
            'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" class="arrow-head"/></marker></defs>'
            + "".join(edges) + "".join(boxes) + "</svg>")


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------
def concept_cards(m: Model) -> str:
    prefixes = m.onto.get("prefixes") or {}
    out = []
    for c in m.entities:
        n = c["name"]
        parent = m.parent(c)
        kind = ("Observation, one per " + " and ".join(m.identity(n))) if m.is_observation(c) else "Entity"
        if parent:
            kind += f' · is a <a href="#c-{e(parent)}">{e(parent)}</a>'
        links = []
        for key, val in (c.get("annotations") or {}).items():
            if key == "om:glossaryTerm":
                links.append("glossary " + om_link(f"/glossary/{val}", e(val.split('.', 1)[-1]), "chip chip--om"))
            elif key in SKOS:
                links.append(f'{SKOS[key]} <a class="chip" href="{e(val)}" target="_blank" rel="noopener">'
                             f'{e(curie(val, prefixes))}</a>')
        rows = []
        keys = set(m.identity(n))
        for owner, r in m.relationships(n):
            role = m.role(r)
            typ = (f'<a href="#c-{e(role)}">{e(role)}</a>' if role in m.concepts
                   and m.concepts[role]["type"] == "EntityType" else
                   f'<a href="#v-{e(role)}">{e(role)}</a>' if role else "yes / no")
            meaning = "<br>".join(verbal(v, m.concepts) for v in r.get("verbalizes") or [])
            if r.get("description"):
                meaning += f'<div class="sub">{e(r["description"])}</div>'
            gl = (r.get("annotations") or {}).get("om:glossaryTerm")
            if gl:
                meaning += '<div class="sub">glossary ' + om_link(f"/glossary/{gl}", e(gl.split(".", 1)[-1])) + "</div>"
            cols = m.columns(n, owner, r["name"])
            where = "<br>".join(om_link(f"/table/{t}", f'{e(short_table(t).rsplit(".", 1)[-1])}'
                                        f'<span class="dot">.</span>{e(col)}', "col")
                                for t, col in cols) or (
                '<span class="muted">filter on eu_member (not a column binding)</span>' if not role else
                '<span class="muted">—</span>')
            name = e(r["name"]) + (' <span class="badge">key</span>' if r["name"] in keys else "")
            if owner != n:
                name += f' <span class="muted">from {e(owner)}</span>'
            rows.append(f"<tr><td class=\"mono\">{name}</td><td>{typ}</td><td>{meaning}</td><td>{where}</td></tr>")
        tables = sorted({short_table(t) for t in (m.bindings.get(n) or {})})
        out.append(
            f'<article class="card" id="c-{e(n)}"><header><h3>{e(n)}</h3><span class="kind">{kind}</span></header>'
            f'<p>{e(c.get("description", "").strip())}</p>'
            + (f'<p class="links">{" · ".join(links)}</p>' if links else "")
            + '<table class="rel"><thead><tr><th>Relationship</th><th>To</th><th>Meaning</th>'
              '<th>Column (OpenMetadata binding)</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table>"
            + (f'<p class="sub">Bound to {len(tables)} table{"s" * (len(tables) != 1)}: '
               + ", ".join(om_link(f"/table/trino.{t}", e(t), "mono") for t in tables) + "</p>" if tables else "")
            + "</article>")
    return "".join(out)


def metrics(m: Model) -> str:
    overlay = {x["name"] for x in m.overlay["metrics"]}
    dbt = {x["name"]: x for x in m.dbt["metrics"]}
    rows = []
    for x in m.sm["metrics"]:
        label = (dbt.get(x["name"]) or dbt.get(x["name"].removesuffix("_pct")) or {}).get("label", "")
        origin = ('<span class="badge badge--warn" title="ossie-dbt drops metrics on non-additive measures; '
                  're-added from ossie_overlay.yaml">overlay</span>' if x["name"] in overlay else
                  '<span class="badge badge--ok" title="converted by ossie-dbt">dbt → Ossie</span>')
        note = f'<div class="sub">{e(x["ai_context"])}</div>' if x.get("ai_context") else ""
        rows.append(f'<tr id="m-{e(x["name"])}"><td><b>{e(label or x["name"])}</b>'
                    f'<div class="mono sub">{e(x["name"])}</div></td>'
                    f'<td>{e(x.get("description", ""))}{note}</td>'
                    f'<td><code class="sql">{e(x["expression"]["sql"])}</code></td><td>{origin}</td></tr>')
    names = {x["name"] for x in m.sm["metrics"]}
    missing = [d for n, d in dbt.items() if n not in names and n + "_pct" not in names]
    why = {"population": "non-additive over quarters, so ossie-dbt drops it; not re-added because it is the "
                         "same 2024 figure in every quarter (developers_per_1000_inhabitants uses the column)",
           "developers_yoy_growth_pct": "needs a time offset (offset_window: 1 year), which Ossie 0.3 cannot express"}
    extra = "".join(
        f'<tr><td><b>{e(d.get("label", d["name"]))}</b><div class="mono sub">{e(d["name"])}</div></td>'
        f'<td>{e(d.get("description", "")).strip()}</td><td class="muted">{e(why.get(d["name"], "not exported by ossie-dbt"))}</td>'
        f'<td><span class="badge">dbt only</span></td></tr>' for d in missing)
    head = "<thead><tr><th>Metric</th><th>Meaning</th><th>Formula (Ossie SQL)</th><th>Origin</th></tr></thead>"
    out = f'<table class="metrics">{head}<tbody>{"".join(rows)}</tbody></table>'
    if extra:
        out += ('<h3 class="minor">Only in dbt (MetricFlow)</h3><table class="metrics"><thead><tr><th>Metric</th>'
                f'<th>Meaning</th><th>Why not in Ossie</th><th></th></tr></thead><tbody>{extra}</tbody></table>')
    return out


def value_types(m: Model) -> str:
    rows = "".join(
        f'<tr id="v-{e(v["name"])}"><td class="mono">{e(v["name"])}</td>'
        f'<td>{e(", ".join(v.get("extends") or []))}</td>'
        f'<td>{"<br>".join("<code>" + e(r) + "</code>" for r in v.get("requires") or []) or "<span class=muted>—</span>"}</td>'
        f'<td>{e((v.get("description") or "").strip())}</td></tr>' for v in m.values)
    return ('<table><thead><tr><th>Value type</th><th>Base</th><th>Rule</th><th>Meaning</th></tr></thead>'
            f"<tbody>{rows}</tbody></table>")


def datasets(m: Model) -> str:
    used: dict[str, set[str]] = {}
    for concept, tables in m.bindings.items():
        for t in tables:
            used.setdefault(t, set()).add(concept)
    rows = []
    for ds in m.sm["datasets"]:
        fqn = "trino." + ".".join(p.strip('"') for p in ds["source"].split("."))
        dims = [f["name"] for f in ds.get("fields") or [] if f.get("dimension")]
        rows.append(
            f'<tr><td class="mono">{e(ds["name"])}</td><td>{om_link(f"/table/{fqn}", e(short_table(fqn)), "mono")}</td>'
            f'<td class="mono">{e(", ".join(ds.get("primary_key") or []))}</td>'
            f'<td>{e(", ".join(dims))}</td>'
            f'<td>{", ".join(f"<a href=#c-{e(c)}>{e(c)}</a>" for c in sorted(used.get(fqn, ())))}</td></tr>')
    return ('<table><thead><tr><th>Dataset</th><th>Trino table</th><th>Key</th><th>Dimensions</th>'
            f'<th>Concepts</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')


CSS = """
:root,[data-theme=light]{--bg:#FAFAF7;--bg-elev:#FFFFFF;--bg-sunken:#F2F1EB;--ink-1:#15140F;--ink-2:#3F3D35;
 --ink-3:#6B6759;--line:#E6E3D6;--line-soft:#EFEDE2;--accent:oklch(.55 .14 50);--accent-soft:oklch(.95 .04 60);
 --ent:oklch(.55 .18 305);--ent-soft:oklch(.97 .025 305);--ok:oklch(.6 .13 145);--warn:oklch(.62 .15 75);
 --link:#0969da;--node-title:#FFFFFF}
[data-theme=dark]{--bg:#14130E;--bg-elev:#1B1A14;--bg-sunken:#0E0D08;--ink-1:#F2EFE0;--ink-2:#C7C4B5;--ink-3:#8A8676;
 --line:#2A2820;--line-soft:#1F1D17;--accent:oklch(.7 .14 50);--accent-soft:oklch(.32 .07 60);
 --ent:oklch(.72 .14 305);--ent-soft:oklch(.28 .05 305);--ok:oklch(.72 .13 145);--warn:oklch(.78 .14 75);--link:#79c0ff;
 --node-title:#14130E}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink-1);font:14px/1.5 "Inter Variable",ui-sans-serif,system-ui,
 -apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1200px;margin:0 auto;padding:28px 28px 64px}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}
h1{font-size:24px;margin:0 0 6px;letter-spacing:-.01em}h2{font-size:18px;margin:40px 0 4px}
h3{font-size:15px;margin:0}h3.minor{margin:22px 0 8px;color:var(--ink-2)}
p{margin:6px 0}.lead{color:var(--ink-2);max-width:820px}
.mono,code{font-family:"JetBrains Mono Variable",ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px}
.muted{color:var(--ink-3)}.sub{color:var(--ink-3);font-size:12.5px;margin-top:2px}
.section-note{color:var(--ink-3);margin:0 0 14px;max-width:820px}
nav.toc{display:flex;gap:6px;flex-wrap:wrap;margin:16px 0 4px}
nav.toc a{border:1px solid var(--line);border-radius:999px;padding:3px 12px;color:var(--ink-2);background:var(--bg-elev)}
.facts{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0 0}
.fact{background:var(--bg-elev);border:1px solid var(--line);border-radius:10px;padding:8px 14px}
.fact b{display:block;font-size:20px}.fact span{color:var(--ink-3);font-size:12px}
.callout{background:var(--accent-soft);border-radius:10px;padding:10px 14px;margin:14px 0;max-width:900px}
.graph-wrap{background:var(--bg-elev);border:1px solid var(--line);border-radius:14px;padding:12px;overflow-x:auto}
svg.graph{width:100%;height:auto;display:block;margin:0 auto}
.node rect{fill:var(--bg-elev);stroke-width:1.5}.node--obs rect{stroke:var(--accent)}.node--ent rect{stroke:var(--ent)}
.node--obs .node-head{fill:var(--accent)}.node--ent .node-head{fill:var(--ent)}
.node-title{fill:var(--node-title);font-weight:600;font-size:14px}.node:hover rect{stroke-width:3}
.attr{fill:var(--ink-1);font:12px "JetBrains Mono Variable",ui-monospace,Menlo,monospace}
.attr-type{fill:var(--ink-3)}.key{fill:var(--accent)}
.edge{stroke:var(--ink-3);stroke-width:1.5}.edge--isa{stroke-dasharray:5 4}
.arrow-head{fill:var(--ink-3)}.isa-head{fill:var(--bg-elev);stroke:var(--ink-3);stroke-width:1.5}
.edge-label{fill:var(--ink-2);font-size:12px;font-style:italic}
.legend{display:flex;gap:18px;flex-wrap:wrap;color:var(--ink-3);font-size:12.5px;margin:10px 4px 0}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-1px;margin-right:6px}
.cards{display:grid;gap:14px}
.card{background:var(--bg-elev);border:1px solid var(--line);border-radius:14px;padding:16px 18px;scroll-margin-top:12px}
.card header{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap}.kind{color:var(--ink-3);font-size:12.5px}
.card:target{outline:2px solid var(--accent)}
.links{font-size:12.5px;color:var(--ink-3)}
.chip{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:0 8px;font-size:12px}
.chip--om{border-color:var(--ent)}
table{width:100%;border-collapse:collapse;margin-top:10px;background:var(--bg-elev)}
th{font-size:12px;text-align:left;color:var(--ink-3);font-weight:600;border-bottom:1px solid var(--line);padding:6px 8px}
td{border-bottom:1px solid var(--line-soft);padding:7px 8px;vertical-align:top}
tr:last-child td{border-bottom:0}
table.metrics,section>table{border:1px solid var(--line);border-radius:12px;overflow:hidden;border-collapse:separate;border-spacing:0}
.rel td:first-child{white-space:nowrap}.col{white-space:nowrap;font-family:"JetBrains Mono Variable",ui-monospace,Menlo,monospace;font-size:12px}
.dot{color:var(--ink-3)}i.val{color:var(--ink-2)}
code.sql{display:block;white-space:pre-wrap;word-break:break-word;background:var(--bg-sunken);padding:6px 8px;border-radius:6px}
.badge{display:inline-block;font-size:11px;border-radius:999px;padding:1px 8px;background:var(--bg-sunken);
 color:var(--ink-2);white-space:nowrap;font-family:inherit}
.badge--ok{background:color-mix(in oklab,var(--ok) 18%,transparent)}
.badge--warn{background:color-mix(in oklab,var(--warn) 22%,transparent)}
ul.plain{padding-left:18px;margin:6px 0}ul.plain li{margin:3px 0}
footer{margin-top:40px;color:var(--ink-3);font-size:12.5px}
@media (max-width:760px){main{padding:18px 14px 48px}.rel td:first-child{white-space:normal}}
"""

THEME = """<script>(function(){try{var s=localStorage.getItem('odap-portal-theme');
var t=s||(matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
document.documentElement.dataset.theme=t;}catch(_){}})();</script>"""

HOSTS = """<script>(function(){if(!location.hostname.endsWith('.odap.local'))return;
var b='https://openmetadata.odap.local:8443';document.querySelectorAll('a[data-om]').forEach(function(a){
a.href=a.href.replace(/^https:\\/\\/openmetadata\\.[^/]+/,b);});})();
window.addEventListener('storage',function(ev){if(ev.key==='odap-portal-theme'&&ev.newValue)
document.documentElement.dataset.theme=ev.newValue;});</script>"""


def page(m: Model) -> str:
    n_obs = sum(m.is_observation(c) for c in m.entities)
    n_bind = sum(len(cols) for tables in m.bindings.values() for cols in tables.values())
    files = "".join(f'<li><a href="{e(f)}">{e(f)}</a> <span class="muted">— {e(d)}</span></li>' for f, d in FILES)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Semantic layer · Open source in Europe</title>{THEME}<style>{CSS}</style></head>
<body><main>
<h1>Semantic layer: open source in Europe</h1>
<p class="lead">{e(m.onto["description"].strip())}</p>
<p class="lead">The business concepts and metrics behind the DFU gold marts, written once as
<a href="https://github.com/apache/ossie" target="_blank" rel="noopener">Apache Ossie</a> and used by
OpenMetadata (ontology, glossary links, column bindings) and by nao (metric formulas).</p>
<div class="facts">
 <div class="fact"><b>{len(m.entities)}</b><span>business concepts ({n_obs} quarterly observations)</span></div>
 <div class="fact"><b>{len(m.sm["metrics"])}</b><span>metrics in Ossie</span></div>
 <div class="fact"><b>{len(m.values)}</b><span>value types</span></div>
 <div class="fact"><b>{n_bind}</b><span>column bindings</span></div>
 <div class="fact"><b>{len(m.sm["datasets"])}</b><span>datasets (Trino tables)</span></div>
</div>
<div class="callout"><b>Read the numbers right.</b> {e(m.onto["ai_context"].strip())}</div>
<nav class="toc"><a href="#graph">Concept graph</a><a href="#concepts">Concepts</a><a href="#metrics">Metrics</a>
<a href="#values">Value types</a><a href="#datasets">Datasets</a><a href="#use">Files and access</a></nav>

<section id="graph"><h2>Concept graph</h2>
<p class="section-note">Click a concept for its details. Arrows point from a quarterly observation to what it
describes; the dashed line means "is a" (every European country is an economy). ● marks the attributes that
identify an instance.</p>
<div class="graph-wrap">{graph(m)}
<div class="legend"><span><i class="sw" style="background:var(--accent)"></i>quarterly observation
(RDF Data Cube style)</span><span><i class="sw" style="background:var(--ent)"></i>entity</span></div></div></section>

<section id="concepts"><h2>Concepts</h2>
<p class="section-note">Each relationship with its meaning and the table column that holds it. The same
bindings are registered on the concepts in OpenMetadata.</p>
<div class="cards">{concept_cards(m)}</div></section>

<section id="metrics"><h2>Metrics</h2>
<p class="section-note">Defined in the dbt semantic layer (<span class="mono">dbt/models/semantic/</span>) and
exported to Ossie. Counts are per quarter: group by <span class="mono">quarter_start_date</span>.</p>
{metrics(m)}</section>

<section id="values"><h2>Value types</h2>{value_types(m)}</section>

<section id="datasets"><h2>Datasets</h2>
<p class="section-note">The semantic model's datasets: the tables the metrics and concepts are computed from.</p>
{datasets(m)}</section>

<section id="use"><h2>Files and access</h2>
<ul class="plain">{files}</ul>
<h3 class="minor">Where else it lives</h3>
<ul class="plain">
<li><b>OpenMetadata</b>: ontology <span class="mono">{e(m.onto["name"])}</span> with releases and the bindings
above. The open-source UI has no ontology screens; use the API in
{om_link("/swagger.html", "Swagger")} (<span class="mono">/v1/ontologies/name/{e(m.onto["name"])}</span>,
<span class="mono">/v1/ontologyConcepts</span>). The glossary is at {om_link("/glossary/OpenSourceEurope", "OpenSourceEurope")}.</li>
<li><b>nao</b>: reads the semantic model and the ontology as context, and uses these metric formulas.</li>
<li><b>SPARQL</b>: run Ontop locally with <span class="mono">dfu.obda</span> (see
<span class="mono">demos/DFU_opensource_usage/semantic/README.md</span>).</li>
</ul></section>
<footer>Generated by <span class="mono">demos/DFU_opensource_usage/semantic/render_page.py</span> from the Ossie
documents (spec {e(m.onto["version"])}). Ontology IRI <span class="mono">{e(ONTOLOGY_IRI)}</span>.</footer>
</main>{HOSTS}</body></html>
"""


if __name__ == "__main__":
    sm_path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "generated" / "dfu.semantic_model.yaml"
    sys.stdout.write(page(Model(sm_path)))
