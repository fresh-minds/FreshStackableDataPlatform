package trino

import rego.v1

# Doelbinding: een resource met purpose-eis is alleen leesbaar met een
# gedeclareerde purpose die zowel de resource als de rol toestaat.

mock_purpose_data := {"opa-trino-bundle": {"uwv-platform": {"uwv_role_mappings": {
	"resource_purposes": {"gold.sales.*": ["reporting"]},
	"roles": {
		"sales_analyst": {"catalogs": ["gold"], "schemas": null, "purposes": ["reporting"]},
		"auditor": {"catalogs": ["gold"], "schemas": null, "purposes": ["audit"]},
		"platform_admin": {"catalogs": ["gold"], "schemas": null, "purposes": ["*"]},
	},
}}}}

purpose_input(user, roles, purpose) := {
	"context": {"identity": {
		"user": user,
		"groups": roles,
		"extraCredentials": {"purpose": purpose},
	}},
	"action": {
		"operation": "SelectFromColumns",
		"resource": {"table": {
			"catalogName": "gold",
			"schemaName": "sales",
			"tableName": "orders",
		}},
	},
}

test_denied_without_purpose if {
	not allow with input as {
		"context": {"identity": {"user": "sales.analyst", "groups": ["sales_analyst"]}},
		"action": {
			"operation": "SelectFromColumns",
			"resource": {"table": {"catalogName": "gold", "schemaName": "sales", "tableName": "orders"}},
		},
	}
		with data.configmap as mock_purpose_data
}

test_allowed_with_matching_purpose if {
	allow with input as purpose_input("sales.analyst", ["sales_analyst"], "reporting")
		with data.configmap as mock_purpose_data
}

test_denied_with_purpose_the_resource_does_not_allow if {
	not allow with input as purpose_input("auditor", ["auditor"], "audit")
		with data.configmap as mock_purpose_data
}

test_denied_with_purpose_the_role_does_not_have if {
	not allow with input as purpose_input("auditor", ["auditor"], "reporting")
		with data.configmap as mock_purpose_data
}

test_platform_admin_wildcard_purpose if {
	allow with input as purpose_input("platform.admin", ["platform_admin"], "anything")
		with data.configmap as mock_purpose_data
}

test_no_purpose_mapping_means_no_purpose_check if {
	purpose_allows_resource with input as {
		"context": {"identity": {"user": "data.steward", "groups": ["data_steward"]}},
		"action": {
			"operation": "SelectFromColumns",
			"resource": {"table": {"catalogName": "silver", "schemaName": "sales", "tableName": "orders"}},
		},
	}
}
