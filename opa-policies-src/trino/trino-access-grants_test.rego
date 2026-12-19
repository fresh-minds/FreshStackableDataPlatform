package trino

import rego.v1

# Data product grants published by om-access-bridge (trino-access-grants.rego).
#
# Mock: role `analyst` only sees `sandbox`; gold.dfu.* carries no purpose
# restriction, gold.crm.* requires `reporting`. Product `oss_usage` holds two
# tables in gold.dfu and one in gold.crm.

grants_mock_bundle := {"uwv_role_mappings": {
	"resource_purposes": {"gold.crm.*": ["reporting"]},
	"roles": {"analyst": {
		"catalogs": ["sandbox"],
		"schemas": null,
		"purposes": ["research"],
	}},
}}

grants_mock_grants := {
	"users": {
		"alice": ["data_product:oss_usage"],
		"carol": ["data_access:gold.dfu"],
	},
	"data_products": {"oss_usage": {"tables": [
		"gold.dfu.mart_a",
		"gold.dfu.mart_b",
		"gold.crm.customers",
	]}},
}

grants_mock_configmaps := {
	"opa-trino-bundle": {"uwv-platform": grants_mock_bundle},
	"opa-access-grants": {"uwv-platform": grants_mock_grants},
}

grants_table_input(user, operation, catalog, schema, table, purpose) := {
	"context": {"identity": {
		"user": user,
		"groups": [],
		"extraCredentials": {"purpose": purpose},
	}},
	"action": {
		"operation": operation,
		"resource": {"table": {
			"catalogName": catalog,
			"schemaName": schema,
			"tableName": table,
		}},
	},
}

grants_schema_input(user, operation, catalog, schema) := {
	"context": {"identity": {"user": user, "groups": [], "extraCredentials": {}}},
	"action": {
		"operation": operation,
		"resource": {"schema": {"catalogName": catalog, "schemaName": schema}},
	},
}

grants_catalog_input(user, operation, catalog) := {
	"context": {"identity": {"user": user, "groups": [], "extraCredentials": {}}},
	"action": {
		"operation": operation,
		"resource": {"catalog": {"name": catalog}},
	},
}

test_product_table_allowed if {
	allow with input as grants_table_input("alice", "SelectFromColumns", "gold", "dfu", "mart_a", "")
		with data.configmap as grants_mock_configmaps
}

test_table_outside_product_denied if {
	not allow with input as grants_table_input("alice", "SelectFromColumns", "gold", "dfu", "raw_events", "")
		with data.configmap as grants_mock_configmaps
}

test_user_without_grant_denied if {
	not allow with input as grants_table_input("bob", "SelectFromColumns", "gold", "dfu", "mart_a", "")
		with data.configmap as grants_mock_configmaps
}

test_no_grants_configmap_denied if {
	not allow with input as grants_table_input("alice", "SelectFromColumns", "gold", "dfu", "mart_a", "")
		with data.configmap as {"opa-trino-bundle": {"uwv-platform": grants_mock_bundle}}
}

test_product_grant_carries_table_purpose if {
	allow with input as grants_table_input("alice", "SelectFromColumns", "gold", "crm", "customers", "reporting")
		with data.configmap as grants_mock_configmaps
}

test_product_grant_keeps_purpose_limitation if {
	not allow with input as grants_table_input("alice", "SelectFromColumns", "gold", "crm", "customers", "marketing")
		with data.configmap as grants_mock_configmaps
}

test_schema_listing_where_product_has_tables if {
	allow with input as grants_schema_input("alice", "ShowTables", "gold", "dfu")
		with data.configmap as grants_mock_configmaps
}

test_schema_listing_elsewhere_denied if {
	not allow with input as grants_schema_input("alice", "ShowTables", "gold", "finance")
		with data.configmap as grants_mock_configmaps
}

test_catalog_listing_where_product_has_tables if {
	allow with input as grants_catalog_input("alice", "ShowSchemas", "gold")
		with data.configmap as grants_mock_configmaps
}

test_catalog_listing_elsewhere_denied if {
	not allow with input as grants_catalog_input("alice", "ShowSchemas", "silver")
		with data.configmap as grants_mock_configmaps
}

test_schema_grant_from_grants_configmap if {
	allow with input as grants_table_input("carol", "SelectFromColumns", "gold", "dfu", "anything", "")
		with data.configmap as grants_mock_configmaps
}

test_schema_grant_does_not_cover_other_schema if {
	not allow with input as grants_table_input("carol", "SelectFromColumns", "gold", "crm", "customers", "reporting")
		with data.configmap as grants_mock_configmaps
}

test_grant_is_per_user if {
	not allow with input as grants_table_input("carol", "SelectFromColumns", "gold", "dfu", "mart_a", "")
		with data.configmap as {
			"opa-trino-bundle": {"uwv-platform": grants_mock_bundle},
			"opa-access-grants": {"uwv-platform": {
				"users": {"alice": ["data_product:oss_usage"]},
				"data_products": grants_mock_grants.data_products,
			}},
		}
}

test_product_grant_from_token_groups if {
	allow with input as {
		"context": {"identity": {"user": "dave", "groups": ["data_product:oss_usage"], "extraCredentials": {}}},
		"action": {"operation": "SelectFromColumns", "resource": {"table": {"catalogName": "gold", "schemaName": "dfu", "tableName": "mart_b"}}},
	}
		with data.configmap as grants_mock_configmaps
}

test_unknown_product_grants_nothing if {
	not allow with input as grants_table_input("erin", "SelectFromColumns", "gold", "dfu", "mart_a", "")
		with data.configmap as {
			"opa-trino-bundle": {"uwv-platform": grants_mock_bundle},
			"opa-access-grants": {"uwv-platform": {
				"users": {"erin": ["data_product:does_not_exist"]},
				"data_products": grants_mock_grants.data_products,
			}},
		}
}

test_information_schema_of_product_catalog_allowed if {
	allow with input as grants_table_input("alice", "SelectFromColumns", "gold", "information_schema", "tables", "")
		with data.configmap as grants_mock_configmaps
}

test_information_schema_of_other_catalog_denied if {
	not allow with input as grants_table_input("alice", "SelectFromColumns", "silver", "information_schema", "tables", "")
		with data.configmap as grants_mock_configmaps
}
