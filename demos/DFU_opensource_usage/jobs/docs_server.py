#!/usr/bin/env python3
"""Tiny read-only web server for the DFU dbt docs stored in MinIO.

GET /dfu-dbt-docs/            -> index.html (static dbt docs, lineage included)
GET /dbt-docs.html            -> combined site: platform project + DFU (portal page)
GET /dfu-dbt-docs/<artifact>  -> manifest.json / catalog.json / run_results.json
"""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import boto3

s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  region_name=os.environ.get("S3_REGION", "eu-nl-1"),
                  verify=os.environ.get("CA_FILE", "/etc/platform-ca/ca.crt"))
PREFIX = "dbt-docs/dfu_opensource_usage"
ALLOWED = {"index.html", "manifest.json", "catalog.json", "run_results.json"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0].rstrip("/")
        if path in ("/healthz",):
            return self._send(200, b"ok", "text/plain")
        if path == "/dbt-docs.html":
            # Portal "Lineage + technical docs": platform project + DFU in one site.
            key = "dbt-docs/combined/index.html"
        else:
            name = path.rsplit("/", 1)[-1] if path not in ("", "/dfu-dbt-docs") else "index.html"
            if name not in ALLOWED:
                name = "index.html"
            key = f"{PREFIX}/{name}"
        try:
            obj = s3.get_object(Bucket="odap-meta", Key=key)
        except Exception:  # noqa: BLE001
            msg = (b"<h2>DFU_opensource_usage dbt docs not published yet</h2>"
                   b"<p>Run the Airflow DAG <code>DFU_opensource_usage</code> (task dbt_docs).</p>")
            return self._send(404, msg, "text/html")
        self._send(200, obj["Body"].read(), obj.get("ContentType", "text/html"))

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        if "/healthz" not in (args[0] if args else ""):
            print("[dfu-docs-server] " + fmt % args, flush=True)


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
