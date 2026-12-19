#!/usr/bin/env python3
"""Idempotently build the Superset dashboard "DFU — Open Source Usage in Europe".

Datasets on gold.dfu_opensource_usage_gold.*  (database connection "trino-gold"),
charts are upserted by name, dashboard by slug `dfu-opensource-usage`.
"""
import json
import os
import sys
import uuid

import requests

URL = os.environ.get("SUPERSET_URL", "http://superset.odap-platform.svc.cluster.local:8088").rstrip("/")
USER = os.environ.get("SUPERSET_USER", "admin")
PASSWORD = os.environ["SUPERSET_PASSWORD"]
DB_NAME = os.environ.get("SUPERSET_DB", "trino-gold")
SCHEMA = "dfu_opensource_usage_gold"
SLUG = "dfu-opensource-usage"
TITLE = "DFU — Open Source Usage in Europe"


def log(m):
    print(f"[dfu-superset] {m}", flush=True)


s = requests.Session()
r = s.post(f"{URL}/api/v1/security/login",
           json={"username": USER, "password": PASSWORD, "provider": "db", "refresh": True})
r.raise_for_status()
s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
_csrf = s.get(f"{URL}/api/v1/security/csrf_token/")
_csrf.raise_for_status()
s.headers["X-CSRFToken"] = _csrf.json()["result"]
s.headers["Referer"] = URL
# Superset marks its session cookie Secure (it sits behind the TLS ingress) and the CSRF
# token is bound to that session. Send it explicitly so it also works on the in-cluster
# plain-HTTP service URL.
_sess = _csrf.cookies.get("session") or next((c.value for c in s.cookies if c.name == "session"), None)
if _sess:
    s.headers["Cookie"] = f"session={_sess}"


def get_all(path):
    r = s.get(f"{URL}{path}", params={"q": "(page:0,page_size:100)"})
    r.raise_for_status()
    return r.json()["result"]


db_id = next((d["id"] for d in get_all("/api/v1/database/") if d["database_name"] == DB_NAME), None)
if db_id is None:
    sys.exit(f"database {DB_NAME!r} not found in Superset")
log(f"database {DB_NAME} id={db_id}")


def dataset(table):
    found = s.get(f"{URL}/api/v1/dataset/",
                  params={"q": f"(filters:!((col:table_name,opr:eq,value:{table})),page_size:100)"}).json()["result"]
    for d in found:
        if d.get("schema") == SCHEMA and d["database"]["id"] == db_id:
            ds_id = d["id"]
            break
    else:
        r = s.post(f"{URL}/api/v1/dataset/", json={"database": db_id, "schema": SCHEMA, "table_name": table})
        if r.status_code not in (200, 201):
            sys.exit(f"dataset create failed for {table}: {r.status_code} {r.text[:300]}")
        ds_id = r.json()["id"]
        log(f"+ dataset {table} id={ds_id}")
    sync_columns(ds_id, table)
    return ds_id


def sync_columns(ds_id, table):
    """Set dataset columns from a real query result.

    The platform's OPA policy filters Trino *metadata* (SHOW COLUMNS /
    information_schema) for the technical user, so Superset's normal
    "refresh columns" only sees a subset. SELECT is allowed, so derive the
    columns from a LIMIT 1 query in SQL Lab and set them explicitly.
    """
    r = s.post(f"{URL}/api/v1/sqllab/execute/", json={
        "database_id": db_id, "schema": SCHEMA, "sql": f"SELECT * FROM {SCHEMA}.{table} LIMIT 1",
        "runAsync": False, "queryLimit": 1, "select_as_cta": False, "json": True, "expand_data": True,
        "client_id": uuid.uuid4().hex[:10], "tab": "dfu-sync", "ctas_method": "TABLE"})
    if r.status_code != 200:
        sys.exit(f"column probe failed for {table}: {r.status_code} {r.text[:300]}")
    existing = {c["column_name"]: c["id"] for c in
                s.get(f"{URL}/api/v1/dataset/{ds_id}").json()["result"]["columns"]}
    cols = []
    for c in r.json().get("columns", []):
        name = c.get("column_name") or c.get("name")
        ctype = (c.get("type") or "").upper()
        cols.append({"column_name": name, "type": ctype or None,
                     "is_dttm": bool(c.get("is_dttm")) or ctype.startswith(("DATE", "TIMESTAMP")),
                     "groupby": True, "filterable": True})
        if name in existing:
            cols[-1]["id"] = existing[name]
    # Note: ?override_columns=true silently drops the update on this Superset version.
    r = s.put(f"{URL}/api/v1/dataset/{ds_id}", json={"columns": cols})
    if r.status_code != 200:
        sys.exit(f"column update failed for {table}: {r.status_code} {r.text[:300]}")
    log(f"  columns synced for {table}: {len(cols)}")


def metric(expr, label):
    return {"expressionType": "SQL", "sqlExpression": expr, "label": label}


def query_context(ds_id, params):
    metrics = params.get("metrics") or ([params["metric"]] if params.get("metric") else [])
    if params.get("query_mode") == "raw":
        columns, metrics = params.get("all_columns", []), []
    else:
        columns = list(params.get("groupby", []))
    x = params.get("x_axis")
    if x:
        columns = [{"timeGrain": params.get("time_grain_sqla", "P3M"), "columnType": "BASE_AXIS",
                    "sqlExpression": x, "label": x, "expressionType": "SQL"}] + [c for c in columns if c != x]
    q = {"filters": [], "extras": {"having": "", "where": ""}, "applied_time_extras": {},
         "columns": columns, "metrics": metrics, "annotation_layers": [],
         "row_limit": params.get("row_limit", 10000), "series_limit": 0, "order_desc": True,
         "url_params": {}, "custom_params": {}, "custom_form_data": {}, "time_range": "No filter"}
    if params.get("orderby"):
        q["orderby"] = params["orderby"]
    return json.dumps({"datasource": {"id": ds_id, "type": "table"}, "force": False, "queries": [q],
                       "form_data": {**params, "datasource": f"{ds_id}__table"},
                       "result_format": "json", "result_type": "full"})


existing_charts = {c["slice_name"]: c["id"] for c in get_all("/api/v1/chart/")}


def chart(name, ds_id, viz, params):
    params = {"viz_type": viz, "datasource": f"{ds_id}__table", "adhoc_filters": [],
              "time_range": "No filter", **params}
    body = {"slice_name": name, "viz_type": viz, "datasource_id": ds_id, "datasource_type": "table",
            "params": json.dumps(params), "query_context": query_context(ds_id, params)}
    if name in existing_charts:
        cid = existing_charts[name]
        r = s.put(f"{URL}/api/v1/chart/{cid}", json=body)
    else:
        r = s.post(f"{URL}/api/v1/chart/", json=body)
    if r.status_code not in (200, 201):
        sys.exit(f"chart {name!r} failed: {r.status_code} {r.text[:300]}")
    cid = existing_charts.get(name) or r.json()["id"]
    log(f"chart {name!r} id={cid}")
    return cid


ds = {t: dataset(t) for t in ("mart_oss_europe_kpis", "mart_oss_europe_vs_world", "mart_oss_country_quarter",
                               "mart_oss_country_growth", "mart_oss_license_mix_eu", "mart_oss_language_trends_eu")}

TS = {"time_grain_sqla": "P3M", "x_axis_time_format": "smart_date", "rich_tooltip": True, "show_legend": True,
      "legendType": "scroll", "legendOrientation": "top", "row_limit": 10000, "truncate_metric": True,
      "comparison_type": "values", "annotation_layers": [], "markerEnabled": True, "zoomable": True}


def big(name, col, label, fmt="SMART_NUMBER", subheader=""):
    return chart(name, ds["mart_oss_europe_kpis"], "big_number_total",
                 {"metric": metric(f"MAX({col})", label), "y_axis_format": fmt, "subheader": subheader,
                  "header_font_size": 0.4, "subheader_font_size": 0.15})


c_dev = big("EU27 developers on GitHub (latest quarter)", "eu27_developers", "Developers", subheader="active developers in EU27")
c_growth = big("EU27 developer growth since 2020-Q1 (%)", "eu27_developer_growth_pct", "Growth %", ",.1f", "percent growth vs 2020-Q1")
c_cap = big("Developers per 1,000 inhabitants (EU27)", "eu27_developers_per_1000", "Per 1,000", ",.1f", "developers per 1,000 people")
c_perm = big("Permissive-license share (EU27, %)", "permissive_license_share_pct", "Permissive %", ",.1f", "MIT / Apache / BSD share of pushers")

c_world = chart("Europe vs the world — developers (index 2020-Q1 = 100)", ds["mart_oss_europe_vs_world"],
                "echarts_timeseries_line",
                {**TS, "x_axis": "quarter_start_date", "metrics": [metric("MAX(developers_index)", "Index")],
                 "groupby": ["economy_name"], "y_axis_format": ",.0f"})
c_region = chart("OSS developers by European region", ds["mart_oss_country_quarter"], "echarts_area",
                 {**TS, "x_axis": "quarter_start_date", "metrics": [metric("SUM(developers)", "Developers")],
                  "groupby": ["region"], "stack": "Stack", "opacity": 0.7, "y_axis_format": "SMART_NUMBER"})
c_lic = chart("License-family mix in the EU27 (% of pushers)", ds["mart_oss_license_mix_eu"], "echarts_area",
              {**TS, "x_axis": "quarter_start_date", "metrics": [metric("MAX(share_pct)", "Share %")],
               "groupby": ["license_family"], "stack": "Stack", "opacity": 0.8, "y_axis_format": ",.1f"})
c_lang = chart("Top programming languages in the EU27 (pushers)", ds["mart_oss_language_trends_eu"],
               "echarts_timeseries_line",
               {**TS, "x_axis": "quarter_start_date", "metrics": [metric("SUM(pushers)", "Pushers")],
                "groupby": ["language"], "y_axis_format": "SMART_NUMBER"})
c_rank = chart("Country ranking — open-source developer growth", ds["mart_oss_country_growth"], "table",
               {"query_mode": "raw",
                "all_columns": ["growth_rank", "country_name", "region", "developers_baseline", "developers_latest",
                                "developers_growth_pct", "developers_per_1000_inhabitants", "repositories_latest"],
                "order_by_cols": [json.dumps(["growth_rank", True])], "orderby": [["growth_rank", True]],
                "row_limit": 50, "table_timestamp_format": "smart_date", "show_cell_bars": True,
                "include_search": True})

INTRO = (
    "## 🇪🇺 Open source is booming in Europe\n"
    "Real data from the **GitHub Innovation Graph** (CC0) — quarterly developer, repository, license and "
    "language activity per country since 2020-Q1. Pipeline: **Airflow** DAG `DFU_opensource_usage` → raw CSV in "
    "**MinIO** → **dbt** bronze/silver/gold on **Trino**/Delta → this dashboard on `gold.dfu_opensource_usage_gold`. "
    "Lineage & docs: [dbt docs](https://platform.odap.local:8443/dfu-dbt-docs/) · "
    "Monitoring & logs: Grafana dashboard *DFU_opensource_usage — pipeline observability*."
)
rows = [
    [("MARKDOWN", "intro", 12, 22)],
    [("CHART", c_dev, 3, 28), ("CHART", c_growth, 3, 28), ("CHART", c_cap, 3, 28), ("CHART", c_perm, 3, 28)],
    [("CHART", c_world, 6, 60), ("CHART", c_region, 6, 60)],
    [("CHART", c_lic, 6, 60), ("CHART", c_lang, 6, 60)],
    [("CHART", c_rank, 12, 70)],
]
pos = {"DASHBOARD_VERSION_KEY": "v2",
       "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
       "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
       "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": TITLE}}}
for i, row in enumerate(rows):
    rid = f"ROW-dfu-{i}"
    pos["GRID_ID"]["children"].append(rid)
    pos[rid] = {"type": "ROW", "id": rid, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                "meta": {"background": "BACKGROUND_TRANSPARENT"}}
    for kind, ref, w, h in row:
        cid = f"{kind}-dfu-{ref}"
        pos[rid]["children"].append(cid)
        meta = {"width": w, "height": h}
        if kind == "CHART":
            meta["chartId"] = ref
        else:
            meta["code"] = INTRO
        pos[cid] = {"type": kind, "id": cid, "children": [], "parents": ["ROOT_ID", "GRID_ID", rid], "meta": meta}

chart_ids = [c_dev, c_growth, c_cap, c_perm, c_world, c_region, c_lic, c_lang, c_rank]
body = {"dashboard_title": TITLE, "slug": SLUG, "published": True, "position_json": json.dumps(pos),
        "json_metadata": json.dumps({"color_scheme": "supersetColors", "refresh_frequency": 0,
                                     "native_filter_configuration": [], "timed_refresh_immune_slices": [],
                                     "expanded_slices": {}, "label_colors": {}})}
r = s.get(f"{URL}/api/v1/dashboard/{SLUG}")
if r.status_code == 200:
    dash_id = r.json()["result"]["id"]
    r = s.put(f"{URL}/api/v1/dashboard/{dash_id}", json=body)
else:
    r = s.post(f"{URL}/api/v1/dashboard/", json=body)
    dash_id = r.json().get("id") if r.status_code in (200, 201) else None
if r.status_code not in (200, 201) or not dash_id:
    sys.exit(f"dashboard upsert failed: {r.status_code} {r.text[:300]}")
for cid in chart_ids:  # attach charts to the dashboard
    s.put(f"{URL}/api/v1/chart/{cid}", json={"dashboards": [dash_id]})

# Smoke-test every chart's data endpoint so a broken chart fails the task.
bad = []
for cid in chart_ids:
    r = s.get(f"{URL}/api/v1/chart/{cid}/data/", params={"format": "json"})
    rows_n = sum(len(q.get("data", [])) for q in r.json().get("result", [])) if r.status_code == 200 else -1
    log(f"chart {cid} data status={r.status_code} rows={rows_n}")
    if r.status_code != 200 or rows_n == 0:
        bad.append(cid)
log(f"dashboard id={dash_id} → https://superset.odap.local:8443/superset/dashboard/{SLUG}/")
if bad:
    sys.exit(f"charts without data: {bad}")
