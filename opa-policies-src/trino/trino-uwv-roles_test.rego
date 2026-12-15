package trino

import rego.v1

# Tests voor role-resource-access (catalog + schema-membership).

# Mock-rollen voor tests die een schema-scoped rol nodig hebben. De platform-
# rollen in uwv_role_mappings.json hebben allemaal `schemas: null`.
mock_role_data := {"opa-trino-bundle": {"uwv-platform": {"uwv_role_mappings": {
	"resource_purposes": {},
	"roles": {"sales_analyst": {
		"catalogs": ["gold"],
		"schemas": ["sales"],
		"purposes": ["reporting"],
		"can_see_pii": false,
		"can_see_medical": false,
		"can_see_bankrekening": false,
	}},
}}}}

table_input(user, roles, catalog, schema, table) := {
	"context": {"identity": {"user": user, "groups": roles}},
	"action": {
		"operation": "SelectFromColumns",
		"resource": {"table": {
			"catalogName": catalog,
			"schemaName": schema,
			"tableName": table,
		}},
	},
}

test_data_steward_allowed_in_silver if {
	role_allows_resource with input as table_input("data.steward", ["data_steward"], "silver", "sales", "orders")
}

test_data_engineer_denied_outside_bronze if {
	not role_allows_resource with input as table_input("data.engineer", ["data_engineer"], "gold", "sales", "orders")
}

test_schema_scoped_role_allowed_in_own_schema if {
	role_allows_resource with input as table_input("sales.analyst", ["sales_analyst"], "gold", "sales", "orders")
		with data.configmap as mock_role_data
}

test_schema_scoped_role_denied_in_other_schema if {
	not role_allows_resource with input as table_input("sales.analyst", ["sales_analyst"], "gold", "finance", "ledger")
		with data.configmap as mock_role_data
}

test_schema_scoped_role_denied_in_other_catalog if {
	not role_allows_resource with input as table_input("sales.analyst", ["sales_analyst"], "silver", "sales", "orders")
		with data.configmap as mock_role_data
}

test_platform_admin_full_catalog_access if {
	role_allows_resource with input as table_input("platform.admin", ["platform_admin"], "sensitive", "cases", "dossier")
}
