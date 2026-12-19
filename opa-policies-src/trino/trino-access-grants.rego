package trino

# Access granted through OpenMetadata Data Access Requests (ADR-0008, OM 2.x).
#
# om-access-bridge watches approved Data Access Request tasks in OpenMetadata.
# For every task in status Granted it publishes the grant in the ConfigMap
# `opa-access-grants` (uwv-platform, label opa.stackable.tech/bundle=true):
#
#   {
#     "users": {"<trino user>": ["data_product:<name>", "data_access:<catalog>.<schema>"]},
#     "data_products": {"<name>": {"tables": ["<catalog>.<schema>.<table>", ...]}}
#   }
#
# Grants are looked up by Trino username instead of the token's groups. Trino
# has no group provider, so `input.context.identity.groups` stays empty for
# end users; keyed on the username, a grant applies to every Trino client
# (Jupyter, Superset with impersonation, the CLI) as soon as the task is
# Granted, and it disappears as soon as it is revoked or expires.
#
# A data_product grant covers exactly the tables that are assets of the
# product in OpenMetadata at that moment: adding a table to the product
# grants it, removing it revokes it.

import rego.v1

access_grants := object.get(data.configmap, ["opa-access-grants", "uwv-platform"], {})

# Roles this Trino user received through an approved request.
granted_roles contains r if {
	some r in object.get(access_grants, ["users", input.context.identity.user], [])
}

# Token roles (groups) plus granted roles.
grant_roles_of_user contains r if {
	some r in user_roles
}

grant_roles_of_user contains r if {
	some r in granted_roles
}

# Fully qualified `<catalog>.<schema>.<table>` names the user can read
# through a data product.
data_product_tables contains t if {
	some r in grant_roles_of_user
	startswith(r, "data_product:")
	product := substring(r, count("data_product:"), -1)
	some t in object.get(access_grants, ["data_products", product, "tables"], [])
}

resource_fqn := concat(".", [resource_catalog, resource_schema, resource_table])

# --- extension of role_allows_resource ----------------------------------

# Table-level: the table is part of a product the user holds.
role_allows_resource if {
	resource_table != ""
	resource_fqn in data_product_tables
}

# Schema-level operations (SHOW TABLES, FilterTables over a schema): allowed
# when the product has a table in that schema, so its tables can be listed.
# Every table is still checked on its own.
role_allows_resource if {
	resource_table == ""
	resource_schema != ""
	some t in data_product_tables
	startswith(t, concat("", [resource_catalog, ".", resource_schema, "."]))
}

# Catalog-level operations (SHOW SCHEMAS, FilterCatalogs).
role_allows_resource if {
	resource_table == ""
	resource_schema == ""
	resource_catalog != ""
	some t in data_product_tables
	startswith(t, concat("", [resource_catalog, "."]))
}

# information_schema of a catalog the product has tables in: SHOW TABLES and
# JDBC metadata read <catalog>.information_schema.*. Which tables are listed
# is decided by Trino's Filter* checks; reading data stays per table.
role_allows_resource if {
	resource_schema == "information_schema"
	some t in data_product_tables
	startswith(t, concat("", [resource_catalog, "."]))
}

# --- extension of user_allowed_purposes ---------------------------------

# Approval of the request covers the purposes the table carries, as with a
# schema grant (trino-data-access.rego).
user_allowed_purposes contains p if {
	resource_table != ""
	resource_fqn in data_product_tables
	some p in resource_required_purposes
}
