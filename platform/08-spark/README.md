# 08-spark

Spark on Kubernetes via Stackable's `SparkApplication` CRD. Deze laag levert
alleen de gedeelde infrastructuur; eigen SparkApplications zet je ernaast.

| Resource | Doel |
|---|---|
| `SparkHistoryServer history` | Permanente Spark-UI op port 18080. Leest event-logs van alle voltooide jobs uit `s3a://uwv-checkpoints/spark-events/`. Bereikbaar via `https://spark.<domain>/`. |
| `Job spark-events-prefix-init` | One-shot bij deploy: maakt `spark-events/.keep` placeholder in MinIO zodat history-server kan starten (S3 heeft geen leeg-directory concept). |
| `Ingress` | Spark history UI achter de platform-ingress. |

## Prerequisites

- `platform/01-secrets/` — `minio-s3-credentials` Secret aanwezig.
- `platform/03-storage/` — `S3Connection s3-minio`; bucket `uwv-checkpoints` bestaat in MinIO.
- `platform/05-hive-metastore/` — HMS Ready (voor jobs die Delta-tabellen registreren).

## Apply

```bash
make deploy-platform
# of stand-alone:
kubectl apply -k platform/08-spark/
```

## Validatie

```bash
kubectl -n uwv-platform get sparkhistoryserver
kubectl -n uwv-platform get sparkapplication
```

## Eigen SparkApplication toevoegen

Schrijf event-logs naar `s3a://uwv-checkpoints/spark-events/` zodat de run
in de history server verschijnt, en zet `TABLE_FORMAT` (uit
`platform-config.yaml`) als env op driver + executor.

### Resource-eisen (lessons learned op k3d, 2026-05-24)

| Setting | Waarde | Reden |
|---|---|---|
| `driver.memory.limit` | `1500Mi` | Onder ~1.2Gi crasht Spark met `INVALID_DRIVER_MEMORY` — System memory < 472MB minimum. |
| `executor.memory.limit` | `1500Mi` | Idem voor executor (`INVALID_EXECUTOR_MEMORY`). |
| `enableVectorAgent` | `false` | Vector aggregator ConfigMap bestaat niet op deze cluster; `true` blokkeert SparkApplication-reconcile met `VectorAggregatorConfigMapMissing`. |

Failure-debugging tip: Stackable-operator delete'd driver-pod direct bij
`Failed` ongeacht `spark.kubernetes.driver.deleteOnTermination`. Voor logs:
tail `kubectl logs <driver-pod>` *terwijl* de pod nog Running is (snapshot
polling, niet `-f` — die mist de laatste seconden bij delete).

## Productie

- `replicas: ≥ 3` op executor.
- Fault-tolerant execution + retry-policy.
- Delta Lake `OPTIMIZE` schedule + `VACUUM RETAIN 168 HOURS` via maintenance-DAG.
