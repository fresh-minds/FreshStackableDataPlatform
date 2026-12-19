#!/usr/bin/env python3
"""Upload dbt docs and artifacts to MinIO (s3://odap-meta/dbt-docs/dfu_opensource_usage/).

  publish_dbt_docs.py <target_dir>
      index.html (static single-file site), manifest.json, catalog.json, and the
      combined platform+DFU site (dbt-docs/combined/index.html → portal /dbt-docs.html)

  publish_dbt_docs.py --run-results <run_results.json> <step>
      run_results_<step>.json. Each dbt build step publishes its own results. The
      OpenMetadata dbt connector reads every run_results*.json under the prefix, so
      dbt test outcomes of all layers become data-quality results in OpenMetadata.
"""
import os
import sys
from datetime import datetime, timezone

import boto3

BUCKET = "odap-meta"
PREFIX = "dbt-docs/dfu_opensource_usage"
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  region_name=os.environ.get("S3_REGION", "eu-nl-1"),
                  verify=os.environ.get("CA_FILE", "/etc/platform-ca/ca.crt"))


def put(path: str, key: str, ctype: str) -> None:
    with open(path, "rb") as fh:
        body = fh.read()
    s3.put_object(Bucket=BUCKET, Key=key, Body=body, ContentType=ctype)
    print(f"[dfu-docs] uploaded s3://{BUCKET}/{key} bytes={len(body)}", flush=True)


if len(sys.argv) == 4 and sys.argv[1] == "--run-results":
    put(sys.argv[2], f"{PREFIX}/run_results_{sys.argv[3]}.json", "application/json")
    sys.exit(0)

target = sys.argv[1] if len(sys.argv) > 1 else "/tmp/dbt/target"
for src, dst, ctype in (("static_index.html", "index.html", "text/html; charset=utf-8"),
                        ("manifest.json", "manifest.json", "application/json"),
                        ("catalog.json", "catalog.json", "application/json")):
    path = os.path.join(target, src)
    if os.path.exists(path):
        put(path, f"{PREFIX}/{dst}", ctype)
    else:
        print(f"[dfu-docs] skip missing {path}", flush=True)

# `dbt docs generate` writes a run_results.json holding compile results only. Don't
# publish it, and remove the copy from earlier versions of this demo: OpenMetadata
# would read it as test runs.
s3.delete_object(Bucket=BUCKET, Key=f"{PREFIX}/run_results.json")

combined = os.path.join(target, "combined_index.html")
if os.path.exists(combined):
    put(combined, "dbt-docs/combined/index.html", "text/html; charset=utf-8")
    print("[dfu-docs] combined site is served as the portal's /dbt-docs.html", flush=True)
print(f"[dfu-docs] published at {datetime.now(timezone.utc).isoformat()}: "
      "https://platform.odap.local:8443/dfu-dbt-docs/", flush=True)
