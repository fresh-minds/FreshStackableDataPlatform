# Requesting access to data

How to get read access to a data product, how owners approve it, and what
happens behind the scenes. Design: [ADR-0012](adr/0012-data-access-requests-on-openmetadata-2.md).

## In 30 seconds

1. In the portal, open the **Data access** tile (under *Catalog &
   Governance*) or **+ New → Request access**. The page itself is
   **https://platform.uwv-platform.local:8443/access-request-api/** (live:
   `https://platform.eu-sovereigndataplatform.com/access-request-api/`).
   You are signed in with your platform account.
2. Pick a data product and click **Request access**. Give a purpose, a
   justification (at least 10 characters) and how many days you need it
   (default 90, at most 365).
3. The product's owners get a task in OpenMetadata. When one of them approves
   it, you can query the product's tables in Trino within a minute.
4. Access ends by itself when the period is over, or earlier when an owner
   revokes it. *My requests* on the same page shows where each request is.

## For requesters

- **What you get.** Read access (`SELECT`) to the Trino tables that are
  assets of the data product, and you can list them (`SHOW TABLES`,
  catalog browsers). If the owners add a table to the product later, you get
  it too; a table they remove disappears from your access.
- **Purpose limitation still applies.** Tables that carry a purpose
  (`doelbinding` in dbt) still need that purpose in the session, as before.
- **One open request per product.** OpenMetadata refuses a second active
  request from you for the same product until the first is closed.
- **"You have no OpenMetadata account yet."** Sign in to OpenMetadata once,
  or wait for the nightly user sync, then submit again.
- **Status values:** Open (waiting for an owner) → Approved → Granted
  (access active) → Revoked / Expired. Rejected requests carry the owner's
  comment.

## For owners (reviewers)

1. In OpenMetadata, open the data product and go to **Activity Feeds &
   Tasks → Tasks**, or use your own task list. The task shows the requester,
   access type, expiration date and justification.
2. Click **Approve** (with an optional comment) or choose **Reject** from the
   same menu (a comment is required).
3. The access bridge does the rest within seconds and moves the task to
   **Granted**. To end access early, open the task and choose **revoke**.

You are an owner when you own the data product, or are a member of the team
that owns it. Nobody can approve their own request. A product without owners
is routed to the OpenMetadata admins.

## Behind the scenes

| Step | Where |
|---|---|
| The page files a `DataAccessRequest` task as you | om-access-bridge → OpenMetadata (impersonation) |
| The workflow assigns the owners and tracks the status | `DataAccessRequestTaskWorkflow` in OpenMetadata |
| On approval the bridge grants Keycloak realm role `data_product:<product>` | Keycloak |
| ... and publishes your grant | ConfigMap `opa-access-grants` |
| OPA allows your Trino user on the product's tables | `trino-access-grants.rego` |
| On expiry or revoke the role and the grant are removed | om-access-bridge |

Technical details: [platform/18-om-access-bridge](../platform/18-om-access-bridge/README.md).

## Known limits

- Grants apply where you query as yourself: in JupyterHub notebooks, which
  log into Trino with your Keycloak token ([ADR-0013](adr/0013-trino-authentication.md)).
  Superset dashboards read as one service account, so a grant does not
  change what a dashboard shows.
- OpenMetadata's own "Request access" button exists only in the commercial
  edition (Collate); in this platform you request through the page above.
