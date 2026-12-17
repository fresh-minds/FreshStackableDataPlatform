#!/usr/bin/env python3
"""DFU_opensource_usage — ingest step.

Real data: GitHub Innovation Graph (https://github.com/github/innovationgraph),
licensed CC0-1.0. Quarterly per-economy counts of developers, repositories,
organisations, git pushes, licenses and languages since 2020-Q1.

Flow (runs in a KubernetesPodOperator started by the Airflow DAG):
  1. Download the CSVs from GitHub (falls back to generated MOCK data when the
     internet is unreachable, so the demo never blocks).
  2. Land the raw files in MinIO:  s3://odap-raw/dfu_opensource_usage/
       github_innovation_graph/<dataset>/load_date=<YYYY-MM-DD>/<dataset>.csv
     (one folder per dataset, Hive-style partitions; OpenMetadata catalogs each
     dataset folder as a partitioned CSV container)
  3. Write typed Delta tables to   s3://odap-bronze/dfu_opensource_usage/raw_<dataset>/
  4. Register them in the Hive Metastore via Trino
       bronze.dfu_opensource_usage_bronze.raw_<dataset>
"""
from __future__ import annotations

import io
import json
import os
import random
import sys
import time
from datetime import datetime, timezone

import boto3
import pyarrow as pa
import pyarrow.csv as pacsv
import requests
from deltalake import write_deltalake
from trino.dbapi import connect as trino_connect

BASE_URL = os.environ.get(
    "IG_BASE_URL", "https://raw.githubusercontent.com/github/innovationgraph/main/data"
)
FORCE_MOCK = os.environ.get("FORCE_MOCK", "false").lower() == "true"

S3_ENDPOINT = os.environ["S3_ENDPOINT"]
S3_ACCESS_KEY = os.environ["S3_ACCESS_KEY"]
S3_SECRET_KEY = os.environ["S3_SECRET_KEY"]
S3_REGION = os.environ.get("S3_REGION", "eu-nl-1")
CA_FILE = os.environ.get("CA_FILE", "/etc/platform-ca/ca.crt")
RAW_BUCKET = os.environ.get("RAW_BUCKET", "odap-raw")
BRONZE_BUCKET = os.environ.get("BRONZE_BUCKET", "odap-bronze")
PREFIX = "dfu_opensource_usage"

TRINO_HOST = os.environ["TRINO_HOST"]
TRINO_PORT = int(os.environ.get("TRINO_PORT", "8443"))
TRINO_USER = os.environ.get("TRINO_USER", "smoketest")
BRONZE_CATALOG = "bronze"
BRONZE_SCHEMA = "dfu_opensource_usage_bronze"

INT, BIG, STR = pa.int32(), pa.int64(), pa.string()
DATASETS: dict[str, dict[str, pa.DataType]] = {
    "developers": {"developers": BIG, "iso2_code": STR, "year": INT, "quarter": INT},
    "repositories": {"repositories": BIG, "iso2_code": STR, "year": INT, "quarter": INT},
    "organizations": {"organizations": BIG, "iso2_code": STR, "year": INT, "quarter": INT},
    "git_pushes": {"git_pushes": BIG, "iso2_code": STR, "year": INT, "quarter": INT},
    "licenses": {"num_pushers": BIG, "spdx_license": STR, "iso2_code": STR, "year": INT, "quarter": INT},
    "languages": {"num_pushers": BIG, "language": STR, "language_type": STR,
                  "iso2_code": STR, "year": INT, "quarter": INT},
}


def log(msg: str, **kv) -> None:
    extra = " ".join(f"{k}={v}" for k, v in kv.items())
    print(f"[dfu-ingest] {datetime.now(timezone.utc).isoformat()} {msg} {extra}".rstrip(), flush=True)


# ---------------------------------------------------------------------------
# 1. Extract
# ---------------------------------------------------------------------------
def download(name: str) -> bytes:
    url = f"{BASE_URL}/{name}.csv"
    for attempt in range(1, 4):
        try:
            # Public internet: use the system CA store, not the platform CA.
            r = requests.get(url, timeout=60, verify=True)
            r.raise_for_status()
            return r.content
        except Exception as exc:  # noqa: BLE001
            log("download attempt failed", dataset=name, attempt=attempt, error=repr(exc)[:200])
            time.sleep(3 * attempt)
    raise RuntimeError(f"could not download {url}")


MOCK_ECONOMIES = {
    # iso2: developers at 2020-Q1 (rough order of magnitude), quarterly growth
    "EU": (6_900_000, 0.035), "US": (9_700_000, 0.028), "CN": (6_000_000, 0.045),
    "IN": (4_500_000, 0.07), "BR": (1_800_000, 0.05), "JP": (1_300_000, 0.025),
    "DE": (1_250_000, 0.03), "FR": (930_000, 0.032), "NL": (420_000, 0.03),
    "ES": (620_000, 0.036), "IT": (560_000, 0.034), "PL": (480_000, 0.042),
    "SE": (260_000, 0.03), "BE": (190_000, 0.031), "AT": (160_000, 0.031),
    "PT": (170_000, 0.04), "IE": (110_000, 0.034), "FI": (130_000, 0.029),
    "DK": (120_000, 0.03), "CZ": (190_000, 0.037), "RO": (190_000, 0.045),
    "GR": (130_000, 0.039), "HU": (110_000, 0.036), "BG": (90_000, 0.04),
    "GB": (1_300_000, 0.027), "CH": (210_000, 0.028), "NO": (110_000, 0.028),
}


def mock_csv(name: str) -> bytes:
    """Deterministic synthetic data with the exact Innovation Graph schema."""
    rnd = random.Random(42)
    quarters = [(y, q) for y in range(2020, 2026) for q in range(1, 5)][:22]
    buf = io.StringIO()
    cols = list(DATASETS[name])
    buf.write(",".join(cols) + "\n")
    for iso, (base, g) in MOCK_ECONOMIES.items():
        for i, (y, q) in enumerate(quarters):
            dev = int(base * (1 + g) ** i * rnd.uniform(0.98, 1.02))
            if name == "developers":
                buf.write(f"{dev},{iso},{y},{q}\n")
            elif name == "repositories":
                buf.write(f"{int(dev * 2.4)},{iso},{y},{q}\n")
            elif name == "organizations":
                buf.write(f"{int(dev * 0.06)},{iso},{y},{q}\n")
            elif name == "git_pushes":
                buf.write(f"{int(dev * 3.1)},{iso},{y},{q}\n")
            elif name == "licenses":
                for lic, share in (("MIT", .45), ("Apache-2.0", .18), ("GPL-3.0", .1),
                                   ("BSD-3-Clause", .05), ("NOASSERTION", .17), ("AGPL-3.0", .02),
                                   ("MPL-2.0", .015), ("EUPL-1.2", .005 + i * 0.0004)):
                    buf.write(f"{int(dev * share * 0.3)},{lic},{iso},{y},{q}\n")
            elif name == "languages":
                for lang, typ, share in (("Python", "programming", .30 + i * .004),
                                         ("JavaScript", "programming", .33), ("TypeScript", "programming", .18 + i * .006),
                                         ("Java", "programming", .16), ("Go", "programming", .05 + i * .002),
                                         ("Rust", "programming", .02 + i * .002), ("HTML", "markup", .35),
                                         ("Shell", "programming", .2), ("C++", "programming", .09)):
                    buf.write(f"{int(dev * share * 0.4)},{lang},{typ},{iso},{y},{q}\n")
    return buf.getvalue().encode()


# ---------------------------------------------------------------------------
# 2. Land raw files in MinIO
# ---------------------------------------------------------------------------
def s3():
    return boto3.client("s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=S3_ACCESS_KEY,
                        aws_secret_access_key=S3_SECRET_KEY, region_name=S3_REGION, verify=CA_FILE)


def land_raw(client, name: str, data: bytes, load_date: str, source: str) -> str:
    key = f"{PREFIX}/github_innovation_graph/{name}/load_date={load_date}/{name}.csv"
    client.put_object(Bucket=RAW_BUCKET, Key=key, Body=data, ContentType="text/csv",
                      Metadata={"source": source, "dataset": name, "license": "CC0-1.0"})
    log("landed raw file", bucket=RAW_BUCKET, key=key, bytes=len(data), source=source)
    return f"s3://{RAW_BUCKET}/{key}"


def drop_legacy_raw_layout(client) -> None:
    """Remove files from the first layout of this demo (load_date=<d>/<dataset>.csv)."""
    legacy = f"{PREFIX}/github_innovation_graph/load_date="
    keys = [o["Key"] for page in client.get_paginator("list_objects_v2").paginate(Bucket=RAW_BUCKET, Prefix=legacy)
            for o in page.get("Contents", [])]
    if keys:
        client.delete_objects(Bucket=RAW_BUCKET, Delete={"Objects": [{"Key": k} for k in keys]})
        log("removed legacy raw layout", bucket=RAW_BUCKET, prefix=legacy, objects=len(keys))


# ---------------------------------------------------------------------------
# 3. Bronze Delta tables
# ---------------------------------------------------------------------------
def parse(name: str, data: bytes, source_file: str, source: str) -> pa.Table:
    types = DATASETS[name]
    tbl = pacsv.read_csv(
        io.BytesIO(data),
        convert_options=pacsv.ConvertOptions(
            column_types=types, include_columns=list(types),
            # "NA" is Namibia, not NULL.
            null_values=[""], strings_can_be_null=False,
        ),
    )
    n = tbl.num_rows
    now = datetime.now(timezone.utc).isoformat()
    tbl = tbl.append_column("_data_source", pa.array([source] * n, STR))
    tbl = tbl.append_column("_source_file", pa.array([source_file] * n, STR))
    tbl = tbl.append_column("_ingested_at", pa.array([now] * n, STR))
    return tbl


def storage_options(insecure: bool = False) -> dict:
    opts = {
        "AWS_ENDPOINT_URL": S3_ENDPOINT,
        "AWS_ACCESS_KEY_ID": S3_ACCESS_KEY,
        "AWS_SECRET_ACCESS_KEY": S3_SECRET_KEY,
        "AWS_REGION": S3_REGION,
        "AWS_ALLOW_HTTP": "true" if S3_ENDPOINT.startswith("http://") else "false",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
    }
    if insecure:
        opts["allow_invalid_certificates"] = "true"
    return opts


def write_bronze(name: str, tbl: pa.Table) -> str:
    table = f"raw_{name}"
    uri = f"s3://{BRONZE_BUCKET}/{PREFIX}/{table}"
    try:
        write_deltalake(uri, tbl, mode="overwrite", storage_options=storage_options())
    except Exception as exc:  # noqa: BLE001 — retry once without TLS verification
        log("delta write with CA verification failed, retrying insecure", error=repr(exc)[:200])
        write_deltalake(uri, tbl, mode="overwrite", storage_options=storage_options(insecure=True))
    log("wrote bronze delta table", table=table, rows=tbl.num_rows, location=uri)
    return f"s3a://{BRONZE_BUCKET}/{PREFIX}/{table}"


def register(cur, name: str, location: str) -> None:
    table = f"raw_{name}"
    cur.execute(
        f"SELECT count(*) FROM {BRONZE_CATALOG}.information_schema.tables "
        f"WHERE table_schema = '{BRONZE_SCHEMA}' AND table_name = '{table}'"
    )
    if cur.fetchone()[0]:
        log("bronze table already registered", table=f"{BRONZE_CATALOG}.{BRONZE_SCHEMA}.{table}")
        return
    cur.execute(
        f"CALL {BRONZE_CATALOG}.system.register_table(schema_name => '{BRONZE_SCHEMA}', "
        f"table_name => '{table}', table_location => '{location}')"
    )
    cur.fetchall()
    log("registered bronze table", table=f"{BRONZE_CATALOG}.{BRONZE_SCHEMA}.{table}", location=location)


def main() -> int:
    load_date = os.environ.get("LOAD_DATE") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log("start", run_id=os.environ.get("AIRFLOW_RUN_ID", "-"), load_date=load_date, base_url=BASE_URL)
    client = s3()
    from trino.auth import BasicAuthentication
    conn = trino_connect(host=TRINO_HOST, port=TRINO_PORT, user=TRINO_USER,
                         auth=BasicAuthentication(TRINO_USER, os.environ["TRINO_PASSWORD"]),
                         http_scheme="https", verify=False)
    cur = conn.cursor()
    for layer, bucket in (("bronze", "odap-bronze"), ("silver", "odap-silver"), ("gold", "odap-gold")):
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}.dfu_opensource_usage_{layer} "
                    f"WITH (location = 's3a://{bucket}/{PREFIX}/')")
        cur.fetchall()

    summary = {}
    for name in DATASETS:
        source = "github_innovation_graph"
        if FORCE_MOCK:
            data, source = mock_csv(name), "mock"
        else:
            try:
                data = download(name)
            except RuntimeError as exc:
                log("WARNING falling back to MOCK data", dataset=name, error=str(exc))
                data, source = mock_csv(name), "mock"
        raw_path = land_raw(client, name, data, load_date, source)
        tbl = parse(name, data, raw_path, source)
        location = write_bronze(name, tbl)
        register(cur, name, location)
        cur.execute(f"SELECT count(*) FROM {BRONZE_CATALOG}.{BRONZE_SCHEMA}.raw_{name}")
        rows = cur.fetchone()[0]
        summary[name] = {"rows": rows, "source": source, "bytes": len(data)}
        log("dataset done", dataset=name, rows_in_trino=rows, source=source)

    drop_legacy_raw_layout(client)
    log("PIPELINE_SUMMARY " + json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
