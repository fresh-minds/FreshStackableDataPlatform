# Upgrading OpenMetadata 1.12.x → 2.1.2

Done on the live k3d cluster on 2026-12-16 (1.12.8 → 2.1.2, Helm revision 3).
Why: ADR-0012 (data access requests need the 2.x task API).

## What changes

| Area | Change | Where |
|---|---|---|
| Search | OpenMetadata 2.1 needs **OpenSearch ≥ 3.4**. New release `opensearch-om` (chart 3.11.0 = OpenSearch 3.10.1) in `uwv-meta`, used only by OpenMetadata. The old `opensearch` (2.x) stays for Vector, Grafana and OpenSearch Dashboards. | `infrastructure/helm/opensearch-om/`, `bootstrap.sh` step 9b, `values.yaml` `elasticsearch.host` |
| PostgreSQL | The 2.x migrations open many connections: `max_connections = 250`, memory limit 2Gi. | `infrastructure/helm/postgresql/values.yaml` |
| SSO | 2.1 requires `providerName` for custom-oidc; without it the UI stops at "Authentication configuration is missing required fields: providerName". | `extraEnvs` `CUSTOM_OIDC_AUTHENTICATION_PROVIDER_NAME` (fresh installs) + the database fix below |
| Ingestion | Client images must match the server: `openmetadata/ingestion:2.1.2`. | `13-openmetadata-config/om-to-opa-cronjob.yaml`, `11-airflow/include/governance_factory.py` |
| Ingestion image | The 2.1.2 image has no `envsubst`; the governance DAG renders its workflow YAML with Python `os.path.expandvars`. | `11-airflow/include/governance_factory.py` |
| S3 connections | The 2.1 client accepts only real AWS region names; MinIO's `eu-nl-1` fails. MinIO ignores the region, so use `us-east-1` in OpenMetadata S3 configs. | `13-openmetadata-config/services/*.yaml` |
| Profiler | `profileSample` and `computeMetrics` were removed from the profiler pipeline; use `computeTableMetrics` / `computeColumnMetrics` (no sample config = whole table). | profiler workflow configs |
| Tasks | `/v1/feed` tasks are gone; tasks are entities at `/v1/tasks`. | om-access-bridge v2 (ADR-0012) |

## Procedure

1. **Search.** Install `opensearch-om` (bootstrap step 9b) and wait for it.
2. **PostgreSQL.** Apply the new `max_connections` (Helm upgrade of `postgres`;
   PostgreSQL restarts, Airflow reconnects).
3. **Back up the database and keep a rollback copy.** Scale OpenMetadata to 0,
   `pg_dump -Fc` the `openmetadata` database, rename it to
   `openmetadata_<old version>` and restore the dump as a new `openmetadata`
   (owner `uwv`). The renamed database is the rollback.
4. **Helm upgrade** to chart 2.1.2 with the repo values plus the cluster's own
   overrides (live: the public-domain auth URLs and DB pool sizes). The chart's
   `run-db-migrations` init container migrates the schema.
   With Helm 4 (server-side apply), fields once changed with `kubectl patch`
   conflict: first make the values match, then use `--force-conflicts`.
5. **SSO provider name.** On an existing install the auth settings live in the
   database and win over the environment:

   ```bash
   kubectl -n uwv-data exec postgres-postgresql-0 -- bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -U postgres -d openmetadata -c \
     "update openmetadata_settings set json = jsonb_set(json::jsonb, '"'"'{providerName}'"'"', '"'"'\"Keycloak\"'"'"') where configtype = '"'"'authenticationConfiguration'"'"'"'
   kubectl -n uwv-meta rollout restart deploy/openmetadata
   ```

6. **Reindex** into the new OpenSearch:

   ```bash
   curl -X POST -H "Authorization: Bearer $ADMIN_OR_BOT_TOKEN" -H 'Content-Type: application/json' \
     "$OM/api/v1/apps/trigger/SearchIndexingApplication" \
     -d '{"recreateIndex": true, "batchSize": 100, "entities": ["all"]}'
   ```

7. **Ingestion images and connector configs** (table above), then re-run the
   ingestion DAGs. Shared services (the `minio` service holds both platform
   and demo containers) need `markDeleted*: false` in scoped workflows, or a
   run soft-deletes the other workflow's assets.
8. **Access requests**: deploy om-access-bridge v2 (`platform/18-om-access-bridge`).
   It installs the `DataAccessRequestTaskWorkflow`.

## Checks

- Entity counts equal before and after (tables, data products, users, teams,
  glossary terms, test cases, subscriptions); roles, policies and tags grow
  by the new defaults.
- A real browser login reaches the home page (the API alone does not show the
  providerName problem).
- Every ingestion workflow reports OK.

## Rollback

```bash
kubectl -n uwv-meta scale deploy/openmetadata --replicas=0
# in the postgres pod, as postgres:
#   DROP DATABASE openmetadata;
#   ALTER DATABASE openmetadata_1128 RENAME TO openmetadata;
helm -n uwv-meta rollback openmetadata <revision of 1.12.8>
```

Set the ingestion images back to the old version, and point
`elasticsearch.host` back to `opensearch.uwv-meta.svc.cluster.local` if you
also remove `opensearch-om`.
