#!/usr/bin/env bash
# Deploy the DFU_opensource_usage demo onto the running k3d platform (odap-*).
#
#   ./deploy.sh            deploy + trigger a DAG run
#   ./deploy.sh --no-run   deploy only
#
# Idempotent: safe to re-run after editing the dbt project / jobs / DAG.
set -euo pipefail
cd "$(dirname "$0")"
NS=odap-platform
MON=odap-monitoring
DAG_ID=DFU_opensource_usage

echo "[0/6] OPA: FilterColumns batch fix (Trino metadata showed only each table's 1st column)"
python3 - <<'EOF'
import json, subprocess
cm = json.loads(subprocess.check_output(
    ["kubectl", "-n", "odap-platform", "get", "cm", "opa-trino-bundle", "-o", "json"]))
base = cm["data"]["trino-base.rego"]
if "filterResources[0].table.columns" in base:
    print("  already present")
else:
    fix = open("opa/filtercolumns-batch-fix.rego").read()
    patch = {"data": {"trino-base.rego": base.rstrip("\n") + "\n" + fix}}
    subprocess.run(["kubectl", "-n", "odap-platform", "patch", "cm", "opa-trino-bundle",
                    "--type", "merge", "-p", json.dumps(patch)], check=True)
EOF

echo "[1/6] ConfigMaps with job scripts and the semantic layer (Apache Ossie + OWL)"
# The jobs ConfigMap also carries the ontology files: om_ontology.py publishes
# them to OpenMetadata, and docs_server.py serves them with the portal's
# "Semantic layer" page (/dfu-semantic/). Regenerate semantic/generated/ with
# semantic/export.py.
SEM=(--from-file=semantic/generated/dfu.semantic_model.yaml --from-file=semantic/generated/dfu.ontology.ttl
     --from-file=semantic/dfu.ontology.yaml --from-file=semantic/dfu.mapping.yaml
     --from-file=semantic/generated/dfu.shapes.ttl --from-file=semantic/generated/dfu.obda
     --from-file=semantic/generated/semantic-layer.html)
kubectl -n "$NS" create configmap dfu-opensource-usage-jobs \
  --from-file=jobs/ "${SEM[@]}" --dry-run=client -o yaml \
  | kubectl label --local -f - app.kubernetes.io/part-of=dfu-opensource-usage -o yaml | kubectl apply -f -
# nao (the AI agent) mounts this one into its context: metric definitions and concepts.
kubectl -n "$NS" create configmap dfu-opensource-usage-semantic \
  --from-file=semantic/generated/dfu.semantic_model.yaml --from-file=semantic/dfu.ontology.yaml \
  --dry-run=client -o yaml \
  | kubectl label --local -f - app.kubernetes.io/part-of=dfu-opensource-usage -o yaml | kubectl apply -f -
# The platform MCP server (platform-overlays/k3d-odap/24-mcp) also reads the Ossie mapping: which
# columns hold which concept. Its own ConfigMap, so nao (which copies every *.yaml) is unchanged.
kubectl -n "$NS" create configmap dfu-opensource-usage-semantic-mapping \
  --from-file=semantic/dfu.mapping.yaml --dry-run=client -o yaml \
  | kubectl label --local -f - app.kubernetes.io/part-of=dfu-opensource-usage -o yaml | kubectl apply -f -

echo "[2/6] ConfigMap with the dbt project (flattened: '/' -> '__')"
args=()
while IFS= read -r f; do
  rel="${f#dbt/}"; args+=("--from-file=${rel//\//__}=$f")
done < <(find dbt -type f \( -name '*.sql' -o -name '*.yml' -o -name '*.csv' -o -name '*.md' \) \
           -not -path 'dbt/target/*' -not -path 'dbt/logs/*' | sort)
kubectl -n "$NS" create configmap dfu-opensource-usage-dbt "${args[@]}" --dry-run=client -o yaml \
  | kubectl label --local -f - app.kubernetes.io/part-of=dfu-opensource-usage -o yaml | kubectl apply -f -

echo "[3/6] DAG file -> airflow-dags ConfigMap (key $DAG_ID.py)"
kubectl -n "$NS" patch configmap airflow-dags --type merge \
  -p "$(python3 -c 'import json,sys; print(json.dumps({"data": {sys.argv[1]: open(sys.argv[2]).read()}}))' \
        "$DAG_ID.py" "airflow/$DAG_ID.py")"

echo "[4/6] dbt docs server (https://platform.odap.local:8443/dfu-dbt-docs/)"
kubectl apply -f k8s/dbt-docs-server.yaml
kubectl -n "$NS" rollout restart deploy/dfu-dbt-docs >/dev/null

echo "[5/6] Grafana: OpenSearch logs datasource + dashboard"
kubectl apply -f k8s/grafana-datasource.yaml
kubectl -n "$MON" create configmap dfu-opensource-usage-grafana-dashboard \
  --from-file=dfu-opensource-usage.json=k8s/grafana-dashboard.json --dry-run=client -o yaml \
  | kubectl label --local -f - grafana_dashboard=1 app.kubernetes.io/part-of=dfu-opensource-usage -o yaml \
  | kubectl apply -f -

[[ "${1:-}" == "--no-run" ]] && { echo "done (no run)"; exit 0; }

echo "[6/6] Waiting for Airflow to parse $DAG_ID, then triggering a run"
SCHED=airflow-scheduler-default-0
for i in $(seq 1 40); do
  if kubectl -n "$NS" exec "$SCHED" -c airflow -- airflow dags list -o plain 2>/dev/null | grep -q "^$DAG_ID"; then
    break
  fi
  sleep 10
done
kubectl -n "$NS" exec "$SCHED" -c airflow -- airflow dags unpause "$DAG_ID" >/dev/null 2>&1 || true
sleep 15
# The @weekly schedule creates a run on first unpause; only trigger when none is active.
if kubectl -n "$NS" exec "$SCHED" -c airflow -- airflow dags list-runs "$DAG_ID" -o plain 2>/dev/null \
     | grep -Eq "queued|running"; then
  echo "a run is already queued/running — not triggering another"
else
  kubectl -n "$NS" exec "$SCHED" -c airflow -- airflow dags trigger "$DAG_ID" 2>&1 | tail -2
fi
echo "Follow: https://platform.odap.local:8443/airflow/dags/$DAG_ID"
