package trino

import rego.v1

# Helper: bouw een minimaal input-record voor tests.
mock_input(user, roles, op, catalog, schema, table) := {
	"context": {"identity": {
		"user": user,
		"groups": roles,
	}},
	"action": {
		"operation": op,
		"resource": {"table": {
			"catalogName": catalog,
			"schemaName": schema,
			"tableName": table,
		}},
	},
}

mock_input_with_purpose(user, roles, purpose, op, catalog, schema, table) := r if {
	r := {
		"context": {"identity": {
			"user": user,
			"groups": roles,
			"extraCredentials": {"purpose": purpose},
		}},
		"action": {
			"operation": op,
			"resource": {"table": {
				"catalogName": catalog,
				"schemaName": schema,
				"tableName": table,
			}},
		},
	}
}

# --- baseline tests ----------------------------------------------------

test_anonymous_denied if {
	not allow with input as {
		"context": {"identity": {"user": "", "groups": []}},
		"action": {"operation": "ExecuteQuery"},
	}
}

test_authenticated_meta_query_allowed if {
	allow with input as {
		"context": {"identity": {"user": "data.steward", "groups": ["data_steward"]}},
		"action": {"operation": "ExecuteQuery"},
	}
}

test_user_with_no_role_denied if {
	not allow with input as mock_input(
		"alice", [], "SelectFromColumns",
		"gold", "sales", "orders",
	)
		with data.uwv_role_mappings as data.uwv_role_mappings
}

# --- authentication-era rules (2026-12-17) -------------------------------

test_impersonation_denied_for_any_user if {
	not allow with input as {
		"context": {"identity": {"user": "smoketest", "groups": []}},
		"action": {"operation": "ImpersonateUser", "resource": {"user": {"user": "data.steward"}}},
	}
}

test_superset_reads_gold if {
	allow with input as mock_input("superset", [], "SelectFromColumns", "gold", "dfu_opensource_usage_gold", "mart_oss_europe_kpis")
}

test_superset_cannot_write if {
	not allow with input as mock_input("superset", [], "InsertIntoTable", "gold", "dfu_opensource_usage_gold", "mart_oss_europe_kpis")
}

test_openmetadata_reads_bronze if {
	allow with input as mock_input("openmetadata", [], "SelectFromColumns", "bronze", "dfu_opensource_usage_bronze", "innovation_graph")
}

test_unknown_service_name_gets_no_role if {
	not allow with input as mock_input("supersetx", [], "SelectFromColumns", "gold", "dfu_opensource_usage_gold", "mart_oss_europe_kpis")
}
