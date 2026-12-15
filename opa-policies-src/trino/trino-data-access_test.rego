package trino

import rego.v1

# Self-service data-access grants (ADR-0008).
#
# Scenario's, met een mock-rol `analyst` die standaard alleen `sandbox` ziet
# en een purpose-eis op gold.sales:
#   1. zonder grant op gold.sales → deny
#   2. MET grant + correcte purpose → allow
#   3. MET grant maar VERKEERDE purpose → deny (purpose-limitation blijft)
#   4. lege catalog/schema (metadata-query) → geen synthetische bypass
#   5. grant op een ander schema → geen allow

mock_grant_data := {"opa-trino-bundle": {"uwv-platform": {"uwv_role_mappings": {
	"resource_purposes": {"gold.sales.*": ["reporting"]},
	"roles": {"analyst": {
		"catalogs": ["sandbox"],
		"schemas": null,
		"purposes": ["research"],
	}},
}}}}

grant_input(groups, purpose, schema) := {
	"context": {"identity": {
		"user": "alice.analyst",
		"groups": groups,
		"extraCredentials": {"purpose": purpose},
	}},
	"action": {
		"operation": "SelectFromColumns",
		"resource": {"table": {
			"catalogName": "gold",
			"schemaName": schema,
			"tableName": "orders",
		}},
	},
}

test_without_grant_denied if {
	not allow with input as grant_input(["analyst"], "reporting", "sales")
		with data.configmap as mock_grant_data
}

test_with_grant_and_purpose_allowed if {
	allow with input as grant_input(["analyst", "data_access:gold.sales"], "reporting", "sales")
		with data.configmap as mock_grant_data
}

test_grant_does_not_bypass_doelbinding if {
	not purpose_allows_resource with input as grant_input(["analyst", "data_access:gold.sales"], "marketing", "sales")
		with data.configmap as mock_grant_data
}

test_grant_with_matching_purpose_permits_doelbinding if {
	purpose_allows_resource with input as grant_input(["analyst", "data_access:gold.sales"], "reporting", "sales")
		with data.configmap as mock_grant_data
}

test_empty_resource_does_not_bypass if {
	not role_allows_resource with input as {
		"context": {"identity": {
			"user": "alice.analyst",
			"groups": ["analyst", "data_access:."],
		}},
		"action": {"operation": "ExecuteQuery"},
	}
		with data.configmap as mock_grant_data
}

test_grant_on_other_schema_does_not_apply if {
	not allow with input as grant_input(["analyst", "data_access:gold.finance"], "reporting", "sales")
		with data.configmap as mock_grant_data
}
