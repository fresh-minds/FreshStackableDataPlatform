#!/usr/bin/env python3
"""DFU_opensource_usage → OpenMetadata: catalog, lineage, data quality and governance.

Runs in openmetadata/ingestion:2.1.2 as Airflow task `openmetadata_catalog`, the
last step of the DAG. Idempotent, and scoped to DFU: filters select only DFU
assets, and every markDeleted* flag that could touch other assets of the shared
services is off.

 1. bootstrap  team dfu_team, domain DFU, data product dfu_opensource_usage,
               glossary OpenSourceEurope (+ terms)
 2. ingest     trino     DatabaseMetadata  {bronze,silver,gold}.dfu_opensource_usage_*
                                           (FQN filter: the 3 catalogs share one HMS)
               minio     StorageMetadata   odap-raw: the 6 raw CSV datasets (local manifest)
               airflow   PipelineMetadata  DAG DFU_opensource_usage (tasks + run history)
               dbt       DBT               s3://odap-meta/dbt-docs/dfu_opensource_usage/:
                                           descriptions, model + column lineage, dbt tests
                                           and results (run_results_*), and the governance
                                           declared in dbt `meta.openmetadata` (owner,
                                           domain, tier, tags, glossary terms, custom
                                           properties); then any test results the
                                           connector missed (relationships tests)
               superset  DashboardMetadata the DFU dashboard, charts, datasets + lineage
 3. lineage    raw CSV container → bronze Delta table (column level), and the Airflow
               pipeline attached to every DFU hop (raw → bronze → silver → gold)
 4. govern     owner/domain/tier/tags/descriptions for what dbt does not manage
               (schemas, containers, pipeline, dashboard, charts, datasets), and the
               data product's assets (gold marts, dashboard, pipeline) via the bulk API
 5. profile    trino Profiler on the DFU schemas (row counts, nulls, distinct, min/max…)
 6. ontology   the DFU ontology (Apache Ossie -> OWL) with its concepts bound to the
               marts: om_ontology.py (best effort)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import quote

import requests
import yaml

OM_URL = os.environ.get("OM_URL", "http://openmetadata.odap-meta.svc.cluster.local:8585/api").rstrip("/")
OM_UI = os.environ.get("OM_UI", "https://openmetadata.odap.local:8443").rstrip("/")
TOKEN = os.environ["OM_JWT_TOKEN"]
S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "https://minio.odap-platform.svc.cluster.local:9000")
S3_REGION = os.environ.get("S3_REGION", "eu-nl-1")
# OpenMetadata >= 2.1 only accepts real AWS region names in S3 connections.
# MinIO has no region configured, so it accepts any region in a signature.
OM_S3_REGION = os.environ.get("OM_S3_REGION", "us-east-1")
S3_ACCESS_KEY = os.environ["S3_ACCESS_KEY"]
S3_SECRET_KEY = os.environ["S3_SECRET_KEY"]
WORKDIR = "/tmp/dfu-om"

LAYERS = {"bronze": "Tier.Tier4", "silver": "Tier.Tier3", "gold": "Tier.Tier2"}
DATASETS = ("developers", "repositories", "organizations", "git_pushes", "licenses", "languages")
RAW_BUCKET = "odap-raw"
DBT_BUCKET, DBT_PREFIX = "odap-meta", "dbt-docs/dfu_opensource_usage/"  # dbt artifacts (publish_dbt_docs.py)
RAW_PREFIX = "dfu_opensource_usage/github_innovation_graph"
PIPELINE_FQN = "airflow.DFU_opensource_usage"
TEAM, DOMAIN, DATA_PRODUCT, GLOSSARY = "dfu_team", "DFU", "dfu_opensource_usage", "OpenSourceEurope"
# Members of the owning team. They review Data Access Requests on the data
# product (om-access-bridge); a requester can never approve their own request.
TEAM_MEMBERS = [u.strip() for u in os.environ.get("DFU_TEAM_MEMBERS", "data.steward").split(",") if u.strip()]
PUBLIC = ["Confidentiality.Public", "PII.None"]

# Connections: identical to the platform's governance_om_ingest workflows, so these
# runs never change the stored service connections.
# Trino authenticates every caller since 2026-12-17: OpenMetadata reads as
# the read-only service account "openmetadata" (OPA role platform_reader).
TRINO = {"type": "Trino", "hostPort": "trino-coordinator.odap-platform.svc.cluster.local:8443",
         "username": "openmetadata", "authType": {"password": os.environ["TRINO_OM_PASSWORD"]},
         "verify": "False", "connectionArguments": {"http_scheme": "https"}}
DFU_DATABASES = {"includes": [r"^trino\.(bronze|silver|gold)$"]}
DFU_SCHEMAS = {"includes": [rf"^trino\.{layer}\.dfu_opensource_usage_{layer}$" for layer in LAYERS]}

GLOSSARY_TERMS = [  # name, display name, parent, description, synonyms, references
    ("GitHubInnovationGraph", "GitHub Innovation Graph", None,
     "Public dataset (CC0-1.0) published by GitHub with quarterly statistics per economy on developers, "
     "repositories, organisations, git pushes, licenses and programming languages since 2020-Q1. "
     "It is the source of the DFU_opensource_usage demo.",
     ["Innovation Graph"], [("github/innovationgraph", "https://github.com/github/innovationgraph")]),
    ("Economy", "Economy", None,
     "A country or territory as used by the GitHub Innovation Graph, identified by its ISO 3166-1 "
     "alpha-2 code. `EU` is the aggregate of the 27 EU member states.", ["country", "iso2_code"], []),
    ("OpenSourceDeveloper", "Open source developer", None,
     "A GitHub account located in an economy with public activity in the quarter (Innovation Graph "
     "metric `developers`). The headline measure of open-source participation in this demo.",
     ["developer", "active developer"], []),
    ("DeveloperDensity", "Developer density", None,
     "Open source developers per 1,000 inhabitants (population on 1 January 2024). Makes countries of "
     "different size comparable.", ["developers per 1,000 inhabitants"], []),
    ("DeveloperIndex", "Developer index", None,
     "Developers relative to the first quarter of the data (2020-Q1 = 100). Compares the growth of "
     "economies regardless of their size.", ["indexed developers"], []),
    ("LicenseFamily", "License family", None,
     "Grouping of SPDX licenses by how they treat derived works: Permissive, Copyleft, Other or "
     "Unspecified.", [], []),
    ("PermissiveLicense", "Permissive license", "LicenseFamily",
     "Open-source license that allows reuse, including in proprietary software, with minimal "
     "conditions (e.g. MIT, Apache-2.0, BSD).", ["permissive"],
     [("OSI approved licenses", "https://opensource.org/licenses")]),
    ("CopyleftLicense", "Copyleft license", "LicenseFamily",
     "Open-source license that requires derived works to be distributed under the same terms "
     "(e.g. GPL, AGPL, LGPL, MPL, EUPL).", ["copyleft", "reciprocal license"], []),
    ("SPDXLicense", "SPDX license identifier", None,
     "Standard short identifier of a license from the SPDX License List (e.g. `MIT`, `Apache-2.0`, "
     "`GPL-3.0`).", ["SPDX id"], [("SPDX License List", "https://spdx.org/licenses/")]),
    ("EU27", "EU27", None,
     "The 27 member states of the European Union (since 1 February 2020).", ["EU member states"], []),
]

SCHEMA_DESCRIPTIONS = {
    "bronze": "**Bronze layer of the DFU_opensource_usage demo.** The six GitHub Innovation Graph datasets "
              "as Delta tables, loaded 1:1 from the raw CSV files in `s3://odap-raw/dfu_opensource_usage/` "
              "by Airflow task `ingest_to_minio`.",
    "silver": "**Silver layer of the DFU_opensource_usage demo.** Cleaned and typed staging models "
              "(`stg_github_*`), the European country reference seed and the country × quarter "
              "intermediate model, built by dbt.",
    "gold": "**Gold layer of the DFU_opensource_usage demo.** Analytics-ready marts (`mart_oss_*`) on "
            "open-source adoption in Europe, built by dbt and used by the Superset dashboard "
            "*DFU — Open Source Usage in Europe*.",
}

S = requests.Session()
S.headers.update({"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
REFS: dict[str, dict] = {}
RESULTS: dict[str, tuple[bool, bool]] = {}
ERRORS: list[str] = []


def log(msg: str) -> None:
    print(f"[dfu-om] {msg}", flush=True)


def api(method: str, path: str, body=None, params=None, patch: bool = False):
    headers = {"Content-Type": "application/json-patch+json"} if patch else None
    r = S.request(method, f"{OM_URL}/v1/{path}", params=params, headers=headers,
                  data=None if body is None else json.dumps(body), timeout=120)
    if method == "GET" and r.status_code == 404:
        return None
    if r.status_code not in (200, 201):
        raise RuntimeError(f"{method} /v1/{path} -> HTTP {r.status_code}: {r.text[:500]}")
    return r.json() if r.content else {}


def by_name(kind: str, fqn: str, fields: str | None = None):
    return api("GET", f"{kind}/name/{quote(fqn, safe='')}", params={"fields": fields} if fields else None)


def ref(entity: dict, kind: str) -> dict:
    return {"id": entity["id"], "type": kind}


# ---------------------------------------------------------------------------
# 1. Governance objects that dbt meta and the connectors refer to
# ---------------------------------------------------------------------------
def bootstrap() -> None:
    org = by_name("teams", "Organization")
    members = []
    for name in TEAM_MEMBERS:
        try:
            members.append(by_name("users", name)["id"])
        except Exception as exc:  # a member who never signed in to OpenMetadata
            log(f"  ! team member {name} not found in OpenMetadata: {str(exc)[:120]}")
    team = api("PUT", "teams", {
        "name": TEAM, "displayName": "DFU team", "teamType": "Group", "parents": [org["id"]], "users": members,
        "description": "Owns the DFU_opensource_usage demo: the rise of open source in Europe."})
    REFS["team"] = ref(team, "team")
    domain = api("PUT", "domains", {
        "name": DOMAIN, "displayName": "DFU", "domainType": "Consumer-aligned", "owners": [REFS["team"]],
        "description": "Domain of the **DFU_opensource_usage** demo: open-source adoption in Europe, based on "
                       "the GitHub Innovation Graph. Contains the raw files in MinIO, the bronze/silver/gold "
                       "tables in Trino, the Airflow pipeline and the Superset dashboard."})
    REFS["domain"] = ref(domain, "domain")
    product = api("PUT", "dataProducts", {
        "name": DATA_PRODUCT, "displayName": "DFU — Open Source Usage in Europe", "domains": [DOMAIN],
        "owners": [REFS["team"]],
        "description": "Data product: how open-source development on GitHub grows across Europe. Gold marts "
                       "(country × quarter, growth ranking, Europe vs world, license mix, language trends, "
                       "KPIs), the Superset dashboard built on them and the Airflow pipeline that refreshes "
                       "it weekly. Source: GitHub Innovation Graph (CC0-1.0)."})
    REFS["product"] = ref(product, "dataProduct")
    api("PUT", "glossaries", {
        "name": GLOSSARY, "displayName": "Open Source in Europe", "owners": [REFS["team"]],
        "domains": [DOMAIN], "mutuallyExclusive": False,
        "description": "Business terms of the DFU_opensource_usage demo. The terms are attached to tables and "
                       "columns through dbt `meta.openmetadata.glossary`."})
    for name, display, parent, description, synonyms, references in GLOSSARY_TERMS:
        body = {"glossary": GLOSSARY, "name": name, "displayName": display, "description": description,
                "synonyms": synonyms, "references": [{"name": n, "endpoint": u} for n, u in references]}
        if parent:
            body["parent"] = f"{GLOSSARY}.{parent}"
        term = api("PUT", "glossaryTerms", body)
        status = term.get("entityStatus") or term.get("status")
        if status and status != "Approved":
            field = "entityStatus" if "entityStatus" in term else "status"
            api("PATCH", f"glossaryTerms/{term['id']}",
                [{"op": "replace", "path": f"/{field}", "value": "Approved"}], patch=True)
    log(f"bootstrap: team {TEAM}, domain {DOMAIN}, data product {DATA_PRODUCT}, "
        f"glossary {GLOSSARY} ({len(GLOSSARY_TERMS)} terms)")


# ---------------------------------------------------------------------------
# 2. Ingestion workflows (one `metadata` CLI process each, like governance_om_ingest)
# ---------------------------------------------------------------------------
def workflow(source: dict, processor: dict | None = None) -> dict:
    cfg = {"source": source, "sink": {"type": "metadata-rest", "config": {}},
           "workflowConfig": {"loggerLevel": "INFO", "openMetadataServerConfig": {
               "hostPort": OM_URL, "authProvider": "openmetadata", "securityConfig": {"jwtToken": TOKEN}}}}
    if processor:
        cfg["processor"] = processor
    return cfg


def run(name: str, cfg: dict, command: str = "ingest", required: bool = True) -> bool:
    path = f"{WORKDIR}/{name}.yaml"
    with open(path, "w") as fh:
        yaml.safe_dump(cfg, fh, sort_keys=False)
    log(f"── workflow {name}: metadata {command}")
    t0 = time.time()
    ok = subprocess.run(["metadata", command, "-c", path]).returncode == 0
    log(f"── workflow {name}: {'OK' if ok else 'FAILED'} in {time.time() - t0:.0f}s")
    RESULTS[name] = (ok, required)
    return ok


def storage_manifest() -> str:
    """Describe the raw landing zone: one partitioned CSV container per dataset."""
    path = f"{WORKDIR}/storage_manifest.json"
    entries = [{
        "containerName": RAW_BUCKET, "dataPath": f"{RAW_PREFIX}/{name}", "structureFormat": "csv",
        "separator": ",", "isPartitioned": True,
        "partitionColumns": [{"name": "load_date", "dataType": "DATE",
                              "dataTypeDisplay": "date (Hive partition load_date=YYYY-MM-DD)",
                              "description": "Date of the Airflow run that landed the file."}],
    } for name in DATASETS]
    with open(path, "w") as fh:
        json.dump({"entries": entries}, fh, indent=2)
    return path


def sanitize_descriptions() -> None:
    """OpenMetadata 1.12.8 quirk: once the bot has stored a table description that ends in a
    newline (dbt YAML `>` blocks do that), every later PATCH by the same bot in the same
    edit session fails with 400 "Invalid name <description>", including the dbt connector's
    own PATCHes. The dbt project now uses `>-`; this repairs tables stored before that.
    A PUT starts a new entity version, after which a PATCH can store the stripped text."""
    repaired = 0
    for layer_tables in dfu_tables().values():
        for t in layer_tables:
            desc = t.get("description") or ""
            if desc == desc.strip():
                continue
            fix = [{"op": "replace", "path": "/description", "value": desc.strip()}]
            try:
                api("PATCH", f"tables/{t['id']}", fix, patch=True)
            except RuntimeError:
                keys = ("name", "displayName", "dataType", "arrayDataType", "dataLength", "precision", "scale",
                        "dataTypeDisplay", "description", "ordinalPosition", "constraint", "children", "tags")
                api("PUT", "tables", {
                    "name": t["name"], "databaseSchema": t["databaseSchema"]["fullyQualifiedName"],
                    "tableType": t.get("tableType"), "description": desc,
                    "columns": [{k: c[k] for k in keys if c.get(k) is not None} for c in t.get("columns") or []]})
                api("PATCH", f"tables/{t['id']}", fix, patch=True)
            repaired += 1
    if repaired:
        log(f"repaired {repaired} table description(s) ending in whitespace")


def ingest() -> None:
    run("trino_metadata", workflow({
        "type": "trino", "serviceName": "trino", "serviceConnection": {"config": TRINO},
        "sourceConfig": {"config": {
            "type": "DatabaseMetadata", "useFqnForFiltering": True,
            "databaseFilterPattern": DFU_DATABASES, "schemaFilterPattern": DFU_SCHEMAS,
            "includeTables": True, "includeViews": False, "includeTags": False, "includeOwners": False,
            "includeStoredProcedures": False, "includeDDL": True,
            "markDeletedTables": True, "markDeletedSchemas": False, "markDeletedDatabases": False}}}))
    try:
        sanitize_descriptions()
    except Exception as exc:  # noqa: BLE001 — best effort; dbt ingestion still runs
        ERRORS.append(f"sanitize descriptions: {exc}")
        log(f"  ! {ERRORS[-1][:300]}")
    run("minio_raw_zone", workflow({
        "type": "s3", "serviceName": "minio",
        "serviceConnection": {"config": {"type": "S3", "awsConfig": {
            "awsAccessKeyId": S3_ACCESS_KEY, "awsSecretAccessKey": S3_SECRET_KEY,
            "awsRegion": OM_S3_REGION, "endPointURL": S3_ENDPOINT}}},
        "sourceConfig": {"config": {
            "type": "StorageMetadata", "containerFilterPattern": {"includes": [f"^{RAW_BUCKET}$"]},
            "storageMetadataConfigSource": {"manifestFilePath": storage_manifest()},
            "markDeletedContainers": False}}}))
    run("airflow_pipeline", workflow({
        "type": "airflow", "serviceName": "airflow",
        "serviceConnection": {"config": {
            "type": "Airflow", "hostPort": "http://airflow-webserver.odap-platform.svc.cluster.local:8080",
            "connection": {"type": "Postgres", "username": "odap",
                           "authType": {"password": os.environ["AIRFLOW_DB_PW"]},
                           "hostPort": "postgres-postgresql.odap-data.svc.cluster.local:5432",
                           "database": "airflow"}}},
        "sourceConfig": {"config": {
            "type": "PipelineMetadata", "pipelineFilterPattern": {"includes": ["^DFU_opensource_usage$"]},
            "includeLineage": False, "includeOwners": False, "includeTags": True,
            "markDeletedPipelines": False}}}))
    run("dbt", workflow({
        "type": "dbt", "serviceName": "trino",
        "sourceConfig": {"config": {
            "type": "DBT",
            "dbtConfigSource": {
                "dbtConfigType": "s3",
                "dbtSecurityConfig": {"awsAccessKeyId": S3_ACCESS_KEY, "awsSecretAccessKey": S3_SECRET_KEY,
                                      "awsRegion": OM_S3_REGION, "endPointURL": S3_ENDPOINT},
                "dbtPrefixConfig": {"dbtBucketName": DBT_BUCKET, "dbtObjectPrefix": DBT_PREFIX}},
            "dbtUpdateDescriptions": True, "dbtUpdateOwners": True, "includeTags": True,
            "dbtClassificationName": "dbtTags"}}}))
    try:
        attach_dbt_test_results()
    except Exception as exc:  # noqa: BLE001 — reported, the rest of the catalog still runs
        ERRORS.append(f"dbt test results: {exc}")
        log(f"  ! {ERRORS[-1][:300]}")
    run("superset_dashboard", workflow({
        "type": "superset", "serviceName": "superset",
        "serviceConnection": {"config": {
            "type": "Superset", "hostPort": "http://superset-node.odap-platform.svc.cluster.local:8088",
            "connection": {"provider": "db", "username": os.environ.get("SUPERSET_USER", "admin"),
                           "password": os.environ["SUPERSET_PASSWORD"]}}},
        "sourceConfig": {"config": {
            "type": "DashboardMetadata", "dashboardFilterPattern": {"includes": ["^DFU "]},
            "lineageInformation": {"dbServicePrefixes": ["trino.gold.dfu_opensource_usage_gold"]},
            "includeDataModels": True, "includeOwners": False, "includeTags": True,
            "markDeletedDashboards": False, "markDeletedDataModels": False}}}))


def profile() -> None:
    run("trino_profiler", workflow({
        "type": "trino", "serviceName": "trino", "serviceConnection": {"config": TRINO},
        "sourceConfig": {"config": {
            "type": "Profiler", "useFqnForFiltering": True,
            "databaseFilterPattern": DFU_DATABASES, "schemaFilterPattern": DFU_SCHEMAS,
            # OM 2.1: profileSample/computeMetrics were replaced; no sample config = whole table.
            "computeTableMetrics": True, "computeColumnMetrics": True, "includeViews": False,
            "threadCount": 4, "timeoutSeconds": 900}}},
        processor={"type": "orm-profiler", "config": {}}), command="profile", required=False)


# ---------------------------------------------------------------------------
# 3 + 4. Lineage and governance through the REST API
# ---------------------------------------------------------------------------
def tag_label(fqn: str, source: str = "Classification") -> dict:
    return {"tagFQN": fqn, "source": source, "labelType": "Manual", "state": "Confirmed"}


def govern(kind: str, entity: dict, *, description: str | None = None, tier: str | None = None,
           tags=(), glossary=()) -> int:
    """Fill in what's missing; never removes owners, tags or descriptions set by people."""
    ops = []
    if not entity.get("owners"):
        ops.append({"op": "add", "path": "/owners", "value": [REFS["team"]]})
    if DOMAIN not in {d.get("name") for d in entity.get("domains") or []}:
        ops.append({"op": "add", "path": "/domains", "value": [REFS["domain"]]})
    current = entity.get("tags") or []
    have = {t["tagFQN"] for t in current}
    new = list(current)
    if tier and tier not in have:
        new = [t for t in new if not t["tagFQN"].startswith("Tier.")] + [tag_label(tier)]
    new += [tag_label(t) for t in tags if t not in have]
    new += [tag_label(g, "Glossary") for g in glossary if g not in have]
    if new != current:
        ops.append({"op": "add", "path": "/tags", "value": new})
    if description and not entity.get("description"):
        ops.append({"op": "add", "path": "/description", "value": description})
    if ops:
        try:
            api("PATCH", f"{kind}/{entity['id']}", ops, patch=True)
        except RuntimeError as exc:
            ERRORS.append(f"{kind} {entity.get('fullyQualifiedName')}: {exc}")
            log(f"  ! {ERRORS[-1][:300]}")
    return len(ops)


def add_to_data_product(assets: list[dict]) -> None:
    """Data product membership goes through the bulk-assets API. On 1.12.8, setting
    `dataProducts` with a PATCH stores the relationship but leaves pipelines and dashboards out
    of the product's asset list and search index, which back the Assets tab. Idempotent."""
    if not assets:
        return
    try:
        r = api("PUT", f"dataProducts/{quote(DATA_PRODUCT, safe='')}/assets/add", {"assets": assets}) or {}
        if r.get("numberOfRowsFailed"):
            raise RuntimeError(json.dumps(r.get("failedRequest"))[:500])
        log(f"data product {DATA_PRODUCT}: {len(assets)} assets (gold marts, dashboard, pipeline)")
    except RuntimeError as exc:
        ERRORS.append(f"data product assets: {exc}")
        log(f"  ! {ERRORS[-1][:300]}")


def epoch_ms(value: str) -> int:
    from datetime import datetime
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def attach_dbt_test_results() -> None:
    """OpenMetadata 1.12.8 creates a dbt `relationships` test case only on the tested model, but
    when it stores the result it walks *all* upstream tables and stops at the first one without
    that test case (the referenced seed), so the result never arrives. Add the results that are
    missing from the run_results_<step>.json files the dbt tasks published."""
    import boto3  # part of the ingestion image (the dbt S3 reader uses it)

    s3 = boto3.client("s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=S3_ACCESS_KEY,
                      aws_secret_access_key=S3_SECRET_KEY, region_name=S3_REGION,
                      verify=os.environ.get("CA_FILE", "/etc/platform-ca/ca.crt"))
    latest: dict[str, tuple[str, int, str]] = {}  # test name -> (dbt status, completed ms, unique_id)
    for obj in s3.list_objects_v2(Bucket=DBT_BUCKET, Prefix=DBT_PREFIX).get("Contents", []):
        if "run_results" not in obj["Key"]:
            continue
        rr = json.loads(s3.get_object(Bucket=DBT_BUCKET, Key=obj["Key"])["Body"].read())
        for r in rr.get("results", []):
            if not r["unique_id"].startswith("test."):
                continue
            done = next((t.get("completed_at") for t in r.get("timing") or [] if t.get("name") == "execute"),
                        None) or rr["metadata"]["generated_at"]
            name, ts = r["unique_id"].split(".")[2], epoch_ms(done)
            if ts > latest.get(name, ("", 0, ""))[1]:
                latest[name] = (r["status"], ts, r["unique_id"])
    seen = added = 0
    for tables in dfu_tables().values():
        for t in tables:
            cases = api("GET", "dataQuality/testCases", params={
                "entityLink": f"<#E::table::{t['fullyQualifiedName']}>", "includeAllTests": True,
                "limit": 100, "fields": "testCaseResult"}) or {}
            for tc in cases.get("data") or []:
                seen += 1
                hit = latest.get(tc["name"])
                if not hit or (tc.get("testCaseResult") or {}).get("timestamp", 0) >= hit[1]:
                    continue
                status = ("Success" if hit[0] in ("pass", "success") else
                          "Failed" if hit[0] in ("fail", "failure") else "Aborted")
                api("POST", f"dataQuality/testCases/testCaseResults/{quote(tc['fullyQualifiedName'], safe='')}",
                    {"timestamp": hit[1], "testCaseStatus": status,
                     "testResultValue": [{"name": hit[2], "value": "1" if status == "Success" else "0"}]})
                added += 1
    log(f"dbt tests: {seen} test cases in OpenMetadata, {added} result(s) added that the dbt connector missed")


def dfu_tables() -> dict[str, list[dict]]:
    out = {}
    for layer in LAYERS:
        r = api("GET", "tables", params={"databaseSchema": f"trino.{layer}.dfu_opensource_usage_{layer}",
                                         "limit": 200, "fields": "columns,owners,domains,tags,dataProducts"})
        out[layer] = r.get("data", []) if r else []
    return out


def put_edge(from_ref: dict, to_ref: dict, details: dict) -> bool:
    try:
        api("PUT", "lineage", {"edge": {"fromEntity": from_ref, "toEntity": to_ref, "lineageDetails": details}})
        return True
    except RuntimeError as exc:
        ERRORS.append(f"lineage {from_ref['type']}:{from_ref['id']} → {to_ref['id']}: {exc}")
        log(f"  ! {ERRORS[-1][:300]}")
        return False


def lineage_and_governance() -> None:
    tables = dfu_tables()
    log("tables in OpenMetadata: " + ", ".join(f"{k}={len(v)}" for k, v in tables.items()))
    pipeline = by_name("pipelines", PIPELINE_FQN, "owners,domains,tags,dataProducts")
    pipe_ref = ref(pipeline, "pipeline") if pipeline else None

    # Schemas and tables (tables: safety net for what dbt meta declares).
    for layer, tier in LAYERS.items():
        schema = by_name("databaseSchemas", f"trino.{layer}.dfu_opensource_usage_{layer}", "owners,domains,tags")
        if schema:
            govern("databaseSchemas", schema, description=SCHEMA_DESCRIPTIONS[layer], tags=PUBLIC[:1])
        for t in tables[layer]:
            govern("tables", t, tier=tier, tags=PUBLIC,
                   glossary=["OpenSourceEurope.GitHubInnovationGraph"] if layer == "bronze" else ())
    product_assets = [ref(t, "table") for t in tables["gold"]]

    # Raw landing zone containers + lineage raw CSV → bronze Delta table.
    bronze = {t["name"]: t for t in dfu_tables()["bronze"]}
    children = api("GET", f"containers/name/{quote(f'minio.{RAW_BUCKET}', safe='')}/children",
                   params={"limit": 100}) or {}
    raw = [c for c in children.get("data") or [] if c["name"].startswith(RAW_PREFIX + "/")]
    edges = 0
    for child in raw:
        container = api("GET", f"containers/{child['id']}",
                        params={"fields": "dataModel,owners,domains,tags,dataProducts"})
        dataset = container["name"].rsplit("/", 1)[-1]
        govern("containers", container, tier="Tier.Tier4", tags=PUBLIC,
               glossary=["OpenSourceEurope.GitHubInnovationGraph"],
               description=f"Raw landing zone of GitHub Innovation Graph dataset `{dataset}`: one CSV per "
                           f"Airflow run, partitioned by `load_date` "
                           f"(`{RAW_PREFIX}/{dataset}/load_date=YYYY-MM-DD/{dataset}.csv`). Written by task "
                           f"`ingest_to_minio`, loaded into `bronze.dfu_opensource_usage_bronze.raw_{dataset}`.")
        table = bronze.get(f"raw_{dataset}")
        if not table:
            log(f"  ! no bronze table for container {container['name']}")
            continue
        to_cols = {c["name"].lower(): c["fullyQualifiedName"] for c in table.get("columns") or []}
        columns = [{"fromColumns": [c["fullyQualifiedName"]], "toColumn": to_cols[c["name"].lower()]}
                   for c in (container.get("dataModel") or {}).get("columns") or []
                   if c.get("fullyQualifiedName") and c["name"].lower() in to_cols]
        details = {"source": "PipelineLineage", "columnsLineage": columns,
                   "description": f"Airflow `DFU_opensource_usage` › `ingest_to_minio`: `{dataset}.csv` parsed "
                                  f"with pyarrow, written as Delta to "
                                  f"`s3://odap-bronze/dfu_opensource_usage/raw_{dataset}` and registered in "
                                  f"the Hive Metastore."}
        if pipe_ref:
            details["pipeline"] = pipe_ref
        edges += put_edge(ref(container, "container"), ref(table, "table"), details)
    log(f"lineage: {edges} raw container → bronze table edges ({len(raw)} raw containers)")

    # Attach the Airflow pipeline to the dbt lineage edges (bronze → silver → gold),
    # keeping the column lineage and SQL that the dbt connector stored.
    attached = 0
    if pipe_ref:
        for t in tables["silver"] + tables["gold"]:
            lin = api("GET", f"lineage/table/{t['id']}", params={"upstreamDepth": 1, "downstreamDepth": 0}) or {}
            types = {n["id"]: n["type"] for n in lin.get("nodes") or []}
            for edge in lin.get("upstreamEdges") or []:
                if edge.get("toEntity") != t["id"] or edge.get("fromEntity") not in types:
                    continue
                details = dict(edge.get("lineageDetails") or {})
                if (details.get("pipeline") or {}).get("id") == pipe_ref["id"]:
                    continue
                details["pipeline"] = pipe_ref
                attached += put_edge({"id": edge["fromEntity"], "type": types[edge["fromEntity"]]},
                                     ref(t, "table"), details)
    log(f"lineage: pipeline attached to {attached} dbt edges")

    # Pipeline, dashboard, charts and Superset datasets.
    if pipeline:
        product_assets.append(pipe_ref)
        govern("pipelines", pipeline, tier="Tier.Tier2", tags=PUBLIC[:1],
               description="Weekly Airflow DAG of the DFU demo: GitHub Innovation Graph → MinIO raw CSV → "
                           "bronze Delta → dbt silver/gold (+ tests) → dbt docs → Superset dashboard → "
                           "OpenMetadata.")
    dashboards = (api("GET", "dashboards", params={
        "service": "superset", "limit": 200, "fields": "owners,domains,tags,dataProducts,charts,dataModels"})
        or {}).get("data", [])
    for d in [d for d in dashboards if (d.get("displayName") or "").startswith("DFU ")]:
        REFS["dashboard"] = {"fqn": d["fullyQualifiedName"]}
        product_assets.append(ref(d, "dashboard"))
        govern("dashboards", d, tier="Tier.Tier2", tags=PUBLIC[:1],
               description="Superset dashboard on the DFU gold marts: EU27 developer growth, Europe vs the "
                           "world, regions, license mix, language trends and a country ranking.")
        for c in d.get("charts") or []:
            govern("charts", api("GET", f"charts/{c['id']}", params={"fields": "owners,domains,tags"}),
                   tags=PUBLIC[:1])
        for m in d.get("dataModels") or []:
            govern("dashboard/datamodels",
                   api("GET", f"dashboard/datamodels/{m['id']}", params={"fields": "owners,domains,tags"}),
                   tags=PUBLIC[:1])
    add_to_data_product(product_assets)
    log(f"governance: owner, domain, data product, tier, tags and descriptions applied ({len(ERRORS)} errors)")


def summary() -> None:
    tables = dfu_tables()
    gold = "trino.gold.dfu_opensource_usage_gold.mart_oss_country_quarter"
    log("=" * 78)
    for name, (ok, required) in RESULTS.items():
        log(f"  {name:<20} {'OK' if ok else ('FAILED' if required else 'FAILED (best effort)')}")
    log("  tables: " + ", ".join(f"{k}={len(v)}" for k, v in tables.items()))
    for err in ERRORS:
        log(f"  error: {err[:300]}")
    log("Open in OpenMetadata:")
    log(f"  lineage      {OM_UI}/table/{gold}/lineage")
    log(f"  data quality {OM_UI}/table/{gold}/profiler")
    log(f"  data product {OM_UI}/dataProduct/{DATA_PRODUCT}")
    log(f"  domain       {OM_UI}/domain/{DOMAIN}")
    log(f"  glossary     {OM_UI}/glossary/{GLOSSARY}")
    # Open-source OpenMetadata 2.1 has no ontology screens (Ontology Studio is Collate-only).
    log(f"  ontology     API only: {OM_UI}/api/v1/ontologies/name/dfu_opensource_usage")
    log(f"  pipeline     {OM_UI}/pipeline/{PIPELINE_FQN}")
    if "dashboard" in REFS:
        log(f"  dashboard    {OM_UI}/dashboard/{REFS['dashboard']['fqn']}")
    log("=" * 78)


def main() -> int:
    os.makedirs(WORKDIR, exist_ok=True)
    for attempt in range(30):
        try:
            log(f"OpenMetadata {api('GET', 'system/version')['version']} at {OM_URL}")
            break
        except Exception as exc:  # noqa: BLE001 — wait for the server
            log(f"waiting for OpenMetadata ({exc})")
            time.sleep(10)
    else:
        return 1
    bootstrap()
    ingest()
    try:
        lineage_and_governance()
        RESULTS["lineage_and_governance"] = (not ERRORS, True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        RESULTS["lineage_and_governance"] = (False, True)
    profile()
    try:  # 6. ontology (files shipped next to this script by deploy.sh)
        import om_ontology
        om_ontology.publish(om_ontology.OM(OM_URL, TOKEN), Path(__file__).resolve().parent)
        RESULTS["ontology"] = (True, False)
    except Exception:  # noqa: BLE001 — best effort: the catalog itself is done
        traceback.print_exc()
        RESULTS["ontology"] = (False, False)
    summary()
    return 1 if any(required and not ok for ok, required in RESULTS.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
