# 12-superset

Apache Superset (BI) via Stackable's SupersetCluster CRD.

| Resource | Doel |
|---|---|
| `SupersetCluster uwv-superset` | Superset 4.1.1, 1 node, Postgres-backend, OIDC via Keycloak. |
| `ConfigMap superset-init-script` | Python-script voor post-deploy init. |
| `Job superset-init` | Registreert Trino als database. |

## OIDC

Stackable's AuthenticationClass `keycloak-uwv` koppelt Superset aan Keycloak.
Keycloak-rollen (`data_steward`, `data_engineer`, …) komen mee via `userRegistration`.
Superset's role-mapping doet dit automatisch op login (`syncRolesAt: Login`).

UWV-rollen → Superset-rollen mapping is **default**: alle nieuwe users krijgen
`Public` (geen rechten). Een admin moet handmatig promoten naar `Alpha`/`Gamma`/`Admin`.
Productie: pas de `customRoles` block toe in de AuthenticationClass.

## Trino-database

De init-Job registreert Trino met SQLAlchemy URI:
```
trino://smoketest:<pw>@uwv-trino-coordinator.uwv-platform.svc.cluster.local:8443/bronze?protocol=https&verify=false
```

Default-catalog is `bronze`; via SQL Lab kunnen users `silver.*` en `gold.*`
queries draaien. Productie: aparte connection per catalog (`bronze`, `silver`,
`gold`, `sensitive`) met fijnmazige RBAC.

## Datasets

De init-Job registreert alleen de Trino-database-connections; datasets en
dashboards maak je per use-case aan (bv. vanuit de DFU-demo of via SQL Lab →
"Save dataset").

## Apply

```bash
kubectl apply -k platform/12-superset/
# Wacht tot Superset Ready
kubectl -n uwv-platform rollout status deploy/uwv-superset-node-default
# Init-Job runt automatisch (apply maakt 'm aan)
kubectl -n uwv-platform wait --for=condition=complete job/superset-init --timeout=10m
```

## Validatie

```bash
kubectl -n uwv-platform get supersetcluster
kubectl -n uwv-platform get pods -l app.kubernetes.io/name=superset
kubectl -n uwv-platform logs job/superset-init

# UI:
kubectl port-forward -n uwv-platform svc/uwv-superset-node 8088:8088
# → http://localhost:8088
# Login: uwvplatform / uwv-dev-only-CHANGE-ME-2026 (admin)
# Of via OIDC met UWV-realm users.
```

## Productie

- `replicas: 2+` voor de webnode.
- Custom Superset image met meegebakken Trino-driver + dependencies.
- Dashboards declaratief via Superset's `assets`-bundle in CI.
- Row-level security in Superset (op datasets) bovenop OPA-policies in Trino.
