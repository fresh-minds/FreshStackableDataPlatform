"""DFU_opensource_usage — end-to-end demo: the rise of open source in Europe.

    ingest_to_minio ─► dbt_transform[seed ─► staging ─► intermediate ─► gold_marts] ─► dbt_docs
                   ─► publish_superset_dashboard ─► openmetadata_catalog

* ingest_to_minio      GitHub Innovation Graph (real, CC0) → s3://odap-raw (raw CSV)
                       → s3://odap-bronze (Delta) → bronze.dfu_opensource_usage_bronze.*
* dbt_transform        dbt-trino build per medallion layer (models + tests); each step
                       publishes its run_results for OpenMetadata data quality
* dbt_docs             dbt docs generate --static → s3://odap-meta/dbt-docs/dfu_opensource_usage/
                       (served at /dfu-dbt-docs/) + a combined platform+DFU site that
                       replaces the portal's /dbt-docs.html ("Lineage + technical docs")
* publish_superset_…   idempotently (re)builds the Superset dashboard on the gold marts
* openmetadata_catalog catalogs everything in OpenMetadata (Trino, dbt, Superset, Airflow,
                       MinIO, profiler) with end-to-end lineage and governance

All task pods are named dfu-* so their metrics (Prometheus) and logs
(Vector → OpenSearch) show up on the Grafana dashboard "DFU_opensource_usage".
"""
from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from kubernetes.client import models as k8s

try:  # Airflow 3
    from airflow.sdk import TaskGroup
except ImportError:  # pragma: no cover — Airflow 2 fallback
    from airflow.utils.task_group import TaskGroup

NAMESPACE = "odap-platform"
PY_IMAGE = "python:3.11-slim"
DBT_IMAGE = "odap/dbt-trino:1.9.0"
OM_IMAGE = "openmetadata/ingestion:2.1.2"  # must match the OpenMetadata server version
TRINO_HOST = "trino-coordinator.odap-platform.svc.cluster.local"
S3_ENDPOINT = "https://minio.odap-platform.svc.cluster.local:9000"
CA = "/etc/platform-ca/ca.crt"
PIP = ("pip install --quiet --disable-pip-version-check --root-user-action=ignore "
       "--trusted-host pypi.org --trusted-host files.pythonhosted.org ")


def _secret(name: str, secret: str, key: str) -> k8s.V1EnvVar:
    return k8s.V1EnvVar(name=name, value_from=k8s.V1EnvVarSource(
        secret_key_ref=k8s.V1SecretKeySelector(name=secret, key=key)))


VOLUMES = [
    k8s.V1Volume(name="platform-ca", config_map=k8s.V1ConfigMapVolumeSource(name="platform-ca-bundle")),
    k8s.V1Volume(name="dfu-jobs", config_map=k8s.V1ConfigMapVolumeSource(name="dfu-opensource-usage-jobs")),
    k8s.V1Volume(name="dfu-dbt", config_map=k8s.V1ConfigMapVolumeSource(name="dfu-opensource-usage-dbt")),
    # Platform dbt manifest (same ConfigMap Cosmos uses) — merged into the portal's dbt docs.
    k8s.V1Volume(name="platform-dbt-manifest",
                 config_map=k8s.V1ConfigMapVolumeSource(name="dbt-manifest", optional=True)),
]
MOUNTS = [
    k8s.V1VolumeMount(name="platform-ca", mount_path="/etc/platform-ca", read_only=True),
    k8s.V1VolumeMount(name="dfu-jobs", mount_path="/opt/dfu/jobs", read_only=True),
    k8s.V1VolumeMount(name="dfu-dbt", mount_path="/opt/dfu/dbt-flat", read_only=True),
    k8s.V1VolumeMount(name="platform-dbt-manifest", mount_path="/opt/dfu/platform-dbt", read_only=True),
]
S3_ENV = [
    k8s.V1EnvVar(name="S3_ENDPOINT", value=S3_ENDPOINT),
    k8s.V1EnvVar(name="S3_REGION", value="eu-nl-1"),
    k8s.V1EnvVar(name="CA_FILE", value=CA),
    _secret("S3_ACCESS_KEY", "minio-s3-credentials", "accessKey"),
    _secret("S3_SECRET_KEY", "minio-s3-credentials", "secretKey"),
]
COMMON_ENV = [
    k8s.V1EnvVar(name="TRINO_HOST", value=TRINO_HOST),
    k8s.V1EnvVar(name="TRINO_PORT", value="8443"),
    k8s.V1EnvVar(name="TRINO_USER", value="smoketest"),
    # Trino authenticates every caller since 2026-12-17.
    _secret("TRINO_PASSWORD", "trino-static-users", "smoketest"),
    k8s.V1EnvVar(name="AIRFLOW_RUN_ID", value="{{ run_id }}"),
    k8s.V1EnvVar(name="PYTHONUNBUFFERED", value="1"),
]
OM_ENV = [
    k8s.V1EnvVar(name="OM_URL", value="http://openmetadata.odap-meta.svc.cluster.local:8585/api"),
    k8s.V1EnvVar(name="OM_UI", value="https://openmetadata.odap.local:8443"),
    _secret("OM_JWT_TOKEN", "openmetadata-admin", "jwtToken"),
    # OpenMetadata catalogs Trino as its own read-only service account.
    _secret("TRINO_OM_PASSWORD", "trino-static-users", "openmetadata"),
    _secret("AIRFLOW_DB_PW", "airflow-postgres-credentials", "adminUser.password"),
    _secret("SUPERSET_USER", "superset-postgres-credentials", "adminUser.username"),
    _secret("SUPERSET_PASSWORD", "superset-postgres-credentials", "adminUser.password"),
    k8s.V1EnvVar(name="REQUESTS_CA_BUNDLE", value=CA),
    k8s.V1EnvVar(name="SSL_CERT_FILE", value=CA),
]
RESOURCES = k8s.V1ResourceRequirements(requests={"cpu": "200m", "memory": "512Mi"},
                                       limits={"cpu": "1", "memory": "1536Mi"})
OM_RESOURCES = k8s.V1ResourceRequirements(requests={"cpu": "250m", "memory": "768Mi"},
                                          limits={"cpu": "2", "memory": "3Gi"})

# The dbt project is shipped as a flat ConfigMap (keys use "__" for "/");
# rebuild the directory tree in a writable location before running dbt.
DBT_PREP = (
    "mkdir -p /tmp/dbt && for f in /opt/dfu/dbt-flat/*; do n=$(basename \"$f\"); p=\"${n//__//}\"; "
    "mkdir -p \"/tmp/dbt/$(dirname \"$p\")\"; cp \"$f\" \"/tmp/dbt/$p\"; done && cd /tmp/dbt && "
    "export DBT_PROFILES_DIR=/tmp/dbt && dbt --version | head -3 && "
)


def pod(task_id: str, name: str, image: str, script: str, env=None, resources=RESOURCES,
        **kw) -> KubernetesPodOperator:
    return KubernetesPodOperator(
        task_id=task_id,
        name=name,
        namespace=NAMESPACE,
        image=image,
        image_pull_policy="IfNotPresent",
        cmds=["bash", "-euo", "pipefail", "-c"],
        arguments=[script],
        env_vars=COMMON_ENV + (env or []),
        volumes=VOLUMES,
        volume_mounts=MOUNTS,
        container_resources=resources,
        labels={"app.kubernetes.io/part-of": "dfu-opensource-usage"},
        on_finish_action="delete_pod",
        get_logs=True,
        startup_timeout_seconds=600,
        **kw,
    )


with DAG(
    dag_id="DFU_opensource_usage",
    description="Open source usage in Europe — GitHub Innovation Graph → MinIO → dbt (bronze/silver/gold) → Superset",
    schedule="@weekly",
    start_date=datetime(2026, 11, 1),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    default_args={"owner": "dfu-demo", "retries": 1, "retry_delay": timedelta(seconds=30)},
    tags=["demo", "DFU", "open-source", "europe", "dbt", "superset", "openmetadata"],
    doc_md=__doc__,
) as dag:

    ingest = pod(
        "ingest_to_minio", "dfu-oss-ingest", PY_IMAGE,
        PIP + "'boto3>=1.34,<2' 'pyarrow>=16,<18' 'deltalake>=0.18,<0.20' 'trino>=0.330,<0.340' requests && "
        "python /opt/dfu/jobs/ingest_innovation_graph.py",
        env=S3_ENV,
    )

    def dbt_step(task_id: str, name: str, build: str, step: str) -> KubernetesPodOperator:
        """One dbt invocation; its run_results.json is published even when tests fail
        (so OpenMetadata shows the failure), and dbt's exit code is kept."""
        return pod(task_id, name, DBT_IMAGE,
                   "rc=0; " + DBT_PREP + build + " || rc=$?; "
                   "{ " + PIP + "'boto3>=1.34,<2' && python /opt/dfu/jobs/publish_dbt_docs.py --run-results "
                   f"/tmp/dbt/target/run_results.json {step}; }} "
                   "|| echo '[dfu-dbt] WARNING could not publish run_results'; exit $rc",
                   env=S3_ENV)

    with TaskGroup("dbt_transform", tooltip="dbt build per medallion layer (models + tests)") as dbt_transform:
        seed = dbt_step("seed_reference_data", "dfu-oss-dbt-seed",
                        "dbt build --select resource_type:seed --full-refresh --indirect-selection=cautious", "seed")
        staging = dbt_step("silver_staging", "dfu-oss-dbt-staging",
                           "dbt build --select source:github_innovation_graph tag:staging", "staging")
        intermediate = dbt_step("silver_intermediate", "dfu-oss-dbt-intermediate",
                                "dbt build --select tag:intermediate tag:semantic", "intermediate")
        gold = dbt_step("gold_marts", "dfu-oss-dbt-gold",
                        "dbt build --select tag:gold test_type:singular", "gold")
        seed >> staging >> intermediate >> gold

    docs = pod(
        "dbt_docs", "dfu-oss-dbt-docs", DBT_IMAGE,
        DBT_PREP + "dbt docs generate --static && "
        "{ [ -f /opt/dfu/platform-dbt/manifest.json.gz ] && python /opt/dfu/jobs/build_combined_docs.py "
        "/tmp/dbt/target /opt/dfu/platform-dbt/manifest.json.gz /tmp/dbt/target/combined_index.html "
        "|| echo '[dfu-docs] platform manifest not available - skipping combined site'; } && "
        + PIP + "'boto3>=1.34,<2' && python /opt/dfu/jobs/publish_dbt_docs.py /tmp/dbt/target",
        env=S3_ENV,
    )

    superset = pod(
        "publish_superset_dashboard", "dfu-oss-superset", PY_IMAGE,
        PIP + "requests && python /opt/dfu/jobs/publish_superset.py",
        env=[
            k8s.V1EnvVar(name="SUPERSET_URL", value="http://superset.odap-platform.svc.cluster.local:8088"),
            _secret("SUPERSET_USER", "superset-postgres-credentials", "adminUser.username"),
            _secret("SUPERSET_PASSWORD", "superset-postgres-credentials", "adminUser.password"),
        ],
    )

    catalog = pod(
        "openmetadata_catalog", "dfu-oss-openmetadata", OM_IMAGE,
        "python /opt/dfu/jobs/om_ingest.py",
        env=S3_ENV + OM_ENV, resources=OM_RESOURCES,
    )

    ingest >> dbt_transform >> docs >> superset >> catalog
