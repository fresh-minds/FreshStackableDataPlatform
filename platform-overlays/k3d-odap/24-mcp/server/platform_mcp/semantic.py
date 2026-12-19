"""Semantic layer: Apache Ossie semantic models compiled to Trino SQL.

The model (FS ADR-0014, demos/DFU_opensource_usage/semantic) defines
datasets (tables with named fields), relationships between datasets and
metrics (SQL over `dataset.field`). A request names metrics, dimensions,
filters and a period; the compiler turns it into one SQL statement:

    WITH <dataset> AS (SELECT <field expression> AS <field>, ... FROM <source>), ...
    SELECT <dimensions>, <metric expressions>
    FROM <base dataset> LEFT JOIN <related datasets> ON <relationship columns>
    WHERE <filters> GROUP BY <dimensions> HAVING <metric filters>
    ORDER BY ... LIMIT ...

The SQL runs in Trino as the person, so the platform's policies apply.

Snapshot (semi-additive) metrics. Counts such as developers per quarter are
snapshots: adding quarters double-counts. Ossie 0.3 cannot express this, so a
metric counts as semi-additive when its description or ai_context says
"semi-additive", "snapshot" or "per quarter" (ossie_overlay.yaml writes it
that way). For such metrics the compiler:

- keeps every quarter when the query is per quarter (time dimension at
  quarter or month grain, or a quarter label such as year_quarter);
- takes the last quarter of each year at year grain (dbt MetricFlow's
  non_additive_dimension window_choice: max);
- otherwise takes the latest quarter (within the period, if given) and
  returns it as column `as_of`.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .sqlguard import quote_identifier, skeleton

TIME_GRAINS = ("month", "quarter", "year")
SNAPSHOT_GRAINS = (None, "month", "quarter")  # one group never spans two quarters
OPERATORS = {
    "=": "=", "==": "=", "!=": "<>", "<>": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">=",
    "in": "IN", "not in": "NOT IN", "like": "LIKE", "not like": "NOT LIKE", "between": "BETWEEN",
    "contains": "CONTAINS", "is null": "IS NULL", "is not null": "IS NOT NULL",
}
_SEMI_ADDITIVE = re.compile(r"semi-additive|snapshot|per quarter", re.IGNORECASE)
_REF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b")
_QUARTER_LABEL = re.compile(r"(^|_)quarter($|_)")
MAX_LIST_VALUES = 200


class SemanticError(ValueError):
    """A request the model cannot answer (unknown metric, unjoinable dimension, ...)."""


@dataclass
class Field:
    name: str
    dataset: str
    expr: str
    is_dimension: bool
    is_time: bool
    description: str = ""


@dataclass
class Dataset:
    name: str
    source: str
    description: str
    primary_key: list[str]
    fields: dict[str, Field]
    time_field: str | None


@dataclass
class Metric:
    name: str
    sql: str
    description: str
    ai_context: str
    datasets: list[str]
    semi_additive: bool


@dataclass
class Relationship:
    name: str
    from_ds: str
    to_ds: str
    from_columns: list[str]
    to_columns: list[str]


@dataclass
class Ref:
    """A resolved dimension reference: a field at an optional time grain."""
    field: Field
    grain: str | None

    @property
    def alias(self) -> str:
        return f"{self.field.name}__{self.grain}" if self.grain else self.field.name

    def sql(self) -> str:
        col = f"{self.field.dataset}.{quote_identifier(self.field.name)}"
        return f"date_trunc('{self.grain}', {col})" if self.grain else col


@dataclass
class CompiledQuery:
    sql: str
    columns: list[str]
    notes: list[str]
    base: str
    datasets: list[str]
    metrics: list[str]
    dimensions: list[str]
    as_of: bool = False


@dataclass
class Filter:
    field: str
    op: str = "="
    value: Any = None
    values: list[Any] | None = None


def _field_expr(spec: dict, where: str) -> str:
    e = spec.get("expression") or {}
    if e.get("sql"):
        return str(e["sql"])
    for d in e.get("nonportable_dialects") or []:
        if str(d.get("dialect", "")).upper() in ("ANSI_SQL", "TRINO") and d.get("expression"):
            return str(d["expression"])
    raise SemanticError(f"{where}: no SQL or ANSI_SQL expression")


@dataclass
class SemanticModel:
    name: str
    description: str
    ai_context: str
    datasets: dict[str, Dataset]
    metrics: dict[str, Metric]
    relationships: list[Relationship]
    source_text: str = ""
    path: str = ""
    _reach_cache: dict[str, dict[str, list[Relationship]]] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------------ load
    @classmethod
    def from_yaml(cls, text: str, path: str = "") -> "SemanticModel":
        doc = yaml.safe_load(text) or {}
        datasets: dict[str, Dataset] = {}
        for ds in doc.get("datasets") or []:
            fields: dict[str, Field] = {}
            for f in ds.get("fields") or []:
                dim = f.get("dimension")
                fields[f["name"]] = Field(
                    name=f["name"], dataset=ds["name"], expr=_field_expr(f, f"{ds['name']}.{f['name']}"),
                    is_dimension=dim is not None, is_time=bool((dim or {}).get("is_time")),
                    description=str(f.get("description") or "").strip())
            preferred = None
            for ext in ds.get("nonportable_extensions") or []:
                preferred = ((ext.get("data") or {}).get("defaults") or {}).get("agg_time_dimension") or preferred
            times = [f.name for f in fields.values() if f.is_time]
            datasets[ds["name"]] = Dataset(
                name=ds["name"], source=str(ds["source"]), description=str(ds.get("description") or "").strip(),
                primary_key=list(ds.get("primary_key") or []), fields=fields,
                time_field=preferred if preferred in times else (times[0] if times else None))
        metrics: dict[str, Metric] = {}
        for m in doc.get("metrics") or []:
            sql = _field_expr(m, f"metric {m['name']}")
            refs = []
            for ds_name, _ in _REF.findall(skeleton(sql)):
                if ds_name in datasets and ds_name not in refs:
                    refs.append(ds_name)
            text_ = f"{m.get('description') or ''} {m.get('ai_context') or ''}"
            metrics[m["name"]] = Metric(
                name=m["name"], sql=sql, description=str(m.get("description") or "").strip(),
                ai_context=str(m.get("ai_context") or "").strip(), datasets=refs,
                semi_additive=bool(_SEMI_ADDITIVE.search(text_)))
        rels = [Relationship(name=r["name"], from_ds=r["from"], to_ds=r["to"],
                             from_columns=list(r["from_columns"]), to_columns=list(r["to_columns"]))
                for r in doc.get("relationships") or []]
        return cls(name=str(doc.get("name") or Path(path).stem), description=str(doc.get("description") or "").strip(),
                   ai_context=str(doc.get("ai_context") or "").strip(), datasets=datasets, metrics=metrics,
                   relationships=rels, source_text=text, path=path)

    # ------------------------------------------------------------- the graph
    def reachable(self, base: str) -> dict[str, list[Relationship]]:
        """Datasets reachable from `base` along relationships (many-to-one,
        so joins never multiply rows), with the join path to each."""
        if base not in self._reach_cache:
            paths: dict[str, list[Relationship]] = {}
            queue = [(base, [])]
            seen = {base}
            while queue:
                ds, path = queue.pop(0)
                for r in self.relationships:
                    if r.from_ds == ds and r.to_ds not in seen:
                        seen.add(r.to_ds)
                        paths[r.to_ds] = path + [r]
                        queue.append((r.to_ds, path + [r]))
            self._reach_cache[base] = paths
        return self._reach_cache[base]

    def scope(self, base: str) -> list[str]:
        return [base, *self.reachable(base)]

    def dimensions_for(self, base: str) -> list[Field]:
        """Fields usable as dimension with metrics of `base`."""
        keys = {c for r in self.relationships for c in (*r.from_columns, *r.to_columns)}
        out, seen = [], set()
        for ds in self.scope(base):
            for f in self.datasets[ds].fields.values():
                if (f.is_dimension or f.name in keys) and f.name not in seen:
                    seen.add(f.name)
                    out.append(f)
        return out

    def base_for(self, metrics: list[Metric]) -> str:
        needed = []
        for m in metrics:
            for d in m.datasets:
                if d not in needed:
                    needed.append(d)
        if not needed:
            raise SemanticError("the metrics reference no dataset")
        candidates = sorted(needed, key=lambda d: (self.datasets[d].time_field is None, needed.index(d)))
        for c in candidates:
            scope = self.scope(c)
            if all(d in scope for d in needed):
                return c
        by_ds = "; ".join(f"{m.name}: {', '.join(m.datasets)}" for m in metrics)
        raise SemanticError(
            "these metrics come from datasets that cannot be joined (different grain), "
            f"so query them separately ({by_ds})")

    # ---------------------------------------------------------- resolution
    def resolve(self, ref: str, base: str) -> Ref:
        ref = ref.strip()
        grain = None
        m = re.match(r"^(.*)__(month|quarter|year)$", ref)
        if m:
            ref, grain = m.group(1), m.group(2)
        ds_name, _, name = ref.rpartition(".")
        scope = self.scope(base)
        if ds_name:
            if ds_name not in self.datasets or name not in self.datasets[ds_name].fields:
                raise SemanticError(f"unknown field {ds_name}.{name}")
            if ds_name not in scope:
                raise SemanticError(f"{ds_name}.{name} cannot be combined with metrics of dataset {base}")
            f = self.datasets[ds_name].fields[name]
        else:
            hits = [self.datasets[d].fields[name] for d in scope if name in self.datasets[d].fields]
            if not hits:
                elsewhere = [d for d, ds in self.datasets.items() if name in ds.fields]
                usable = ", ".join(f.name for f in self.dimensions_for(base))
                if elsewhere:
                    raise SemanticError(
                        f"dimension {name} is in dataset {', '.join(elsewhere)}, which cannot be joined to "
                        f"{base}; usable dimensions here: {usable}")
                raise SemanticError(f"unknown dimension {name}; usable dimensions here: {usable}")
            f = hits[0]
        if grain and not f.is_time:
            raise SemanticError(f"time grain __{grain} needs a time dimension; {f.name} is not one")
        return Ref(field=f, grain=grain)

    # ------------------------------------------------------------- literals
    @staticmethod
    def literal(value: Any, f: Field) -> str:
        if value is None:
            raise SemanticError(f"missing value for {f.name}")
        if f.is_time:
            try:
                return f"DATE '{dt.date.fromisoformat(str(value)[:10]).isoformat()}'"
            except ValueError as e:
                raise SemanticError(f"{f.name} needs a date (YYYY-MM-DD), got {value!r}") from e
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                raise SemanticError("numbers must be finite")
            return repr(value)
        if isinstance(value, str):
            if value.lower() in ("true", "false") and f.name.startswith(("is_", "eu_", "has_")):
                return value.upper()
            if len(value) > 500:
                raise SemanticError("filter value too long")
            return "'" + value.replace("'", "''") + "'"
        raise SemanticError(f"unsupported filter value {value!r}")

    def condition(self, expr: str, f: Field, flt: Filter) -> str:
        op = OPERATORS.get(str(flt.op).strip().lower())
        if op is None:
            raise SemanticError(f"unknown operator {flt.op!r}; use one of {', '.join(OPERATORS)}")
        if op in ("IS NULL", "IS NOT NULL"):
            return f"{expr} {op}"
        if op in ("IN", "NOT IN"):
            values = flt.values if flt.values is not None else flt.value
            if not isinstance(values, list) or not values:
                raise SemanticError(f"operator {flt.op} needs a non-empty list in `values`")
            if len(values) > MAX_LIST_VALUES:
                raise SemanticError(f"at most {MAX_LIST_VALUES} values")
            return f"{expr} {op} ({', '.join(self.literal(v, f) for v in values)})"
        if op == "BETWEEN":
            values = flt.values if flt.values is not None else flt.value
            if not isinstance(values, list) or len(values) != 2:
                raise SemanticError("operator between needs `values`: [low, high]")
            return f"{expr} BETWEEN {self.literal(values[0], f)} AND {self.literal(values[1], f)}"
        if op == "CONTAINS":
            needle = str(flt.value if flt.value is not None else "").lower().replace("'", "''")
            return f"strpos(lower(CAST({expr} AS varchar)), '{needle}') > 0"
        return f"{expr} {op} {self.literal(flt.value, f)}"

    # -------------------------------------------------------------- compile
    def cte(self, ds_name: str) -> str:
        ds = self.datasets[ds_name]
        cols = ",\n    ".join(f"{f.expr} AS {quote_identifier(f.name)}" for f in ds.fields.values())
        return f"{ds_name} AS (\n  SELECT\n    {cols}\n  FROM {ds.source}\n)"

    def compile(self, metrics: list[str], dimensions: list[str] | None = None, filters: list[Filter] | None = None,
                start_date: str | None = None, end_date: str | None = None,
                order_by: list[str] | None = None, limit: int = 100) -> CompiledQuery:
        dimensions, filters, order_by = list(dimensions or []), list(filters or []), list(order_by or [])
        if not metrics:
            raise SemanticError("name at least one metric (see list_metrics)")
        unknown = [m for m in metrics if m not in self.metrics]
        if unknown:
            raise SemanticError(f"unknown metric {', '.join(unknown)}; available: {', '.join(self.metrics)}")
        if len(set(metrics)) != len(metrics):
            raise SemanticError("a metric is named twice")
        ms = [self.metrics[m] for m in metrics]
        base = self.base_for(ms)
        dims = [self.resolve(d, base) for d in dimensions]
        aliases = [d.alias for d in dims]
        if len(set(aliases)) != len(aliases) or set(aliases) & set(metrics):
            raise SemanticError("dimension and metric names in one query must be unique")

        needed = [base]
        for m in ms:
            needed += [d for d in m.datasets if d not in needed]
        where: list[str] = []
        having: list[str] = []
        for flt in filters:
            if flt.field in self.metrics:
                pseudo = Field(name=flt.field, dataset=base, expr="", is_dimension=False, is_time=False)
                having.append(self.condition(f"({self.metrics[flt.field].sql})", pseudo, flt))
                needed += [d for d in self.metrics[flt.field].datasets if d not in needed]
                continue
            ref = self.resolve(flt.field, base)
            where.append(self.condition(ref.sql(), ref.field, flt))
            if ref.field.dataset not in needed:
                needed.append(ref.field.dataset)
        for d in dims:
            if d.field.dataset not in needed:
                needed.append(d.field.dataset)

        notes: list[str] = []
        time_name = self.datasets[base].time_field
        time_field = self.datasets[base].fields[time_name] if time_name else None
        tcol = f"{base}.{quote_identifier(time_name)}" if time_name else None
        period: list[str] = []
        for label, value, op in (("start_date", start_date, ">="), ("end_date", end_date, "<=")):
            if value:
                if not time_field:
                    raise SemanticError(f"{label}: dataset {base} has no time dimension")
                lit = self.literal(value, time_field)
                where.append(f"{tcol} {op} {lit}")
                period.append(f"{quote_identifier(time_name)} {op} {lit}")

        as_of = False
        semi = [m.name for m in ms if m.semi_additive]
        if semi and time_field:
            per_snapshot = any(
                (d.field is time_field and d.grain in SNAPSHOT_GRAINS)
                or (d.field.dataset == base and not d.field.is_time and _QUARTER_LABEL.search(d.field.name))
                for d in dims)
            yearly = any(d.field is time_field and d.grain == "year" for d in dims)
            inner_where = f" WHERE {' AND '.join(period)}" if period else ""
            tname = quote_identifier(time_name)
            additive = [m.name for m in ms if not m.semi_additive]
            if not per_snapshot and additive:
                raise SemanticError(
                    f"{', '.join(additive)} adds up over time but {', '.join(semi)} is a quarterly snapshot, "
                    "so at this grain they need different periods: query them separately, or add "
                    f"dimension {time_name} to compare them per quarter")
            if per_snapshot:
                pass
            elif yearly:
                where.append(f"{tcol} IN (SELECT max({tname}) FROM {base}{inner_where} "
                             f"GROUP BY date_trunc('year', {tname}))")
                notes.append(f"{', '.join(semi)}: quarterly snapshot, so each year shows its last quarter "
                             "(not the sum of its quarters).")
            else:
                where.append(f"{tcol} = (SELECT max({tname}) FROM {base}{inner_where})")
                as_of = True
                notes.append(f"{', '.join(semi)}: quarterly snapshot, so this is the latest quarter"
                             f"{' in the period' if period else ''} (column as_of), not a sum over quarters. "
                             f"Add dimension {time_name} for a trend.")

        joins: list[str] = []
        used = [base]
        reach = self.reachable(base)
        for ds_name in needed:
            for r in reach.get(ds_name, []):
                if r.to_ds in used:
                    continue
                used.append(r.to_ds)
                on = " AND ".join(f"{r.from_ds}.{quote_identifier(a)} = {r.to_ds}.{quote_identifier(b)}"
                                  for a, b in zip(r.from_columns, r.to_columns))
                joins.append(f"LEFT JOIN {r.to_ds} ON {on}")

        select = [f"{d.sql()} AS {quote_identifier(d.alias)}" for d in dims]
        select += [f"{m.sql} AS {quote_identifier(m.name)}" for m in ms]
        columns = aliases + list(metrics)
        if as_of:
            select.append(f"max({tcol}) AS \"as_of\"")
            columns.append("as_of")

        valid_order = {c: c for c in columns}
        order: list[str] = []
        for o in order_by:
            o = o.strip()
            desc = o.startswith("-") or o.lower().endswith(" desc")
            name = o.lstrip("-+").split()[0] if o.strip("-+") else ""
            if name not in valid_order:
                raise SemanticError(f"order_by {o!r}: use one of {', '.join(columns)} (prefix - for descending)")
            order.append(f"{quote_identifier(name)} {'DESC' if desc else 'ASC'}")
        if not order:
            time_dims = [d.alias for d in dims if d.field.is_time]
            order = [f"{quote_identifier(a)} ASC" for a in time_dims] + [f"{quote_identifier(metrics[0])} DESC"]

        sql = "WITH " + ",\n".join(self.cte(d) for d in used)
        sql += "\nSELECT\n  " + ",\n  ".join(select)
        sql += f"\nFROM {base}"
        for j in joins:
            sql += f"\n{j}"
        if where:
            sql += "\nWHERE " + "\n  AND ".join(where)
        if dims:
            sql += "\nGROUP BY " + ", ".join(str(i + 1) for i in range(len(dims)))
        if having:
            sql += "\nHAVING " + "\n  AND ".join(having)
        sql += "\nORDER BY " + ", ".join(order)
        sql += f"\nLIMIT {int(limit)}"
        return CompiledQuery(sql=sql, columns=columns, notes=notes, base=base, datasets=used,
                             metrics=list(metrics), dimensions=aliases, as_of=as_of)

    def compile_values(self, dimension: str, search: str | None = None, limit: int = 50) -> tuple[str, Ref]:
        ref_ds, _, name = dimension.strip().rpartition(".")
        bare = re.sub(r"__(month|quarter|year)$", "", name)
        owners = [ref_ds] if ref_ds else [d for d, ds in self.datasets.items() if bare in ds.fields]
        if not owners or owners[0] not in self.datasets:
            raise SemanticError(f"unknown dimension {dimension}")
        ref = self.resolve(dimension, owners[0])
        where = [f"{ref.sql()} IS NOT NULL"]
        if search:
            needle = search.lower().replace("'", "''")[:200]
            where.append(f"strpos(lower(CAST({ref.sql()} AS varchar)), '{needle}') > 0")
        sql = (f"WITH {self.cte(ref.field.dataset)}\nSELECT DISTINCT {ref.sql()} AS {quote_identifier(ref.alias)}\n"
               f"FROM {ref.field.dataset}\nWHERE {' AND '.join(where)}\nORDER BY 1\nLIMIT {int(limit)}")
        return sql, ref


def load_models(directory: str) -> list[SemanticModel]:
    models = []
    for p in sorted(Path(directory).glob("*.semantic_model.yaml")):
        models.append(SemanticModel.from_yaml(p.read_text(encoding="utf-8"), str(p)))
    return models


def load_ontologies(directory: str) -> dict[str, dict]:
    out = {}
    for p in sorted(Path(directory).glob("*.ontology.yaml")):
        doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        out[str(doc.get("name") or p.stem)] = {"doc": doc, "text": p.read_text(encoding="utf-8"), "path": str(p)}
    return out


def _mapping_refs(node: Any, top: str | None, out: list[tuple[str, str, str]]) -> None:
    """(relationship, dataset, field) for every DATASET.FIELD in an Ossie concept mapping, in
    document order. A field counts for the outermost relationship it fills within the concept
    (EconomyQuarter: economy, quarter, developers; not Economy's own `code` nested below
    economy). Fields in a WHERE belong to the same relationship (EuropeanCountry.eu_member)."""
    if isinstance(node, list):
        for item in node:
            _mapping_refs(item, top, out)
        return
    if not isinstance(node, dict):
        return
    top = top or node.get("relationship")
    expr = node.get("expression")
    if isinstance(expr, str):
        for ds, fld in _REF.findall(expr):
            out.append((top or "identifier", ds, fld))
    for k, v in node.items():
        if k not in ("expression", "relationship", "concept"):
            _mapping_refs(v, top, out)


def load_mappings(directory: str) -> dict[str, dict]:
    """Apache Ossie mappings (*.mapping.yaml) by ontology name: which fields of which semantic
    model fill each concept. The same file that binds the concepts in OpenMetadata."""
    out: dict[str, dict] = {}
    for p in sorted(Path(directory).glob("*.mapping.yaml")):
        doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        concepts: dict[str, list[tuple[str, str, str]]] = {}
        for cm in doc.get("concept_mappings") or []:
            if isinstance(cm, dict) and cm.get("concept"):
                refs: list[tuple[str, str, str]] = []
                _mapping_refs(cm, None, refs)
                concepts.setdefault(str(cm["concept"]), []).extend(refs)
        name = str((doc.get("ontology_ref") or {}).get("name") or p.stem)
        out[name] = {"model": (doc.get("semantic_model_ref") or {}).get("name"), "concepts": concepts}
    return out


_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def concept_locations(mapping: dict, concept: str, models: list[SemanticModel]) -> list[dict]:
    """Tables and columns that hold a concept: [{"table", "columns": [{"column", "relationship"}]}].
    The first mapping of a column wins (an identifier stays `code` even where a later mapping
    filters on it)."""
    model = next((m for m in models if m.name == mapping.get("model")), None)
    if model is None:
        return []
    tables: dict[str, list[dict]] = {}
    seen: set[tuple[str, str]] = set()
    for rel, ds_name, fld in mapping.get("concepts", {}).get(concept, []):
        ds = model.datasets.get(ds_name)
        f = ds.fields.get(fld) if ds else None
        if ds is None or f is None:
            continue
        table = ".".join(part.strip().strip('"') for part in ds.source.split("."))
        column = f.expr if _IDENT.fullmatch(f.expr or "") else f.name
        if (table, column) in seen:
            continue
        seen.add((table, column))
        tables.setdefault(table, []).append({"column": column, "relationship": rel})
    return [{"table": t, "columns": cols} for t, cols in tables.items()]
