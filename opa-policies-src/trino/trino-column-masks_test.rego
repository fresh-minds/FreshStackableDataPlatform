package trino

import rego.v1

# Column masks op PII-, bank- en medische kolommen, gestuurd door de
# capabilities van de rol (can_see_pii / can_see_bankrekening / can_see_medical).

mock_mask_data := {"opa-trino-bundle": {"uwv-platform": {"uwv_role_mappings": {
	"resource_purposes": {},
	"roles": {"sales_analyst": {
		"catalogs": ["gold"],
		"schemas": null,
		"purposes": ["*"],
		"can_see_pii": false,
		"can_see_medical": false,
		"can_see_bankrekening": false,
		"break_glass": false,
	}},
}}}}

column_input(user, roles, column) := {
	"context": {"identity": {"user": user, "groups": roles}},
	"action": {
		"operation": "SelectFromColumns",
		"resource": {"column": {
			"catalogName": "gold",
			"schemaName": "sales",
			"tableName": "customers",
			"columnName": column,
		}},
	},
}

test_bsn_masked_without_pii_capability if {
	mask := columnMask with input as column_input("sales.analyst", ["sales_analyst"], "bsn")
		with data.configmap as mock_mask_data
	mask.expression == "concat('XXXXXX', substr(bsn, 7, 3))"
}

test_bsn_unmasked_for_data_steward if {
	columnMask == {} with input as column_input("data.steward", ["data_steward"], "bsn")
}

test_diagnose_nulled_for_data_steward if {
	mask := columnMask with input as column_input("data.steward", ["data_steward"], "diagnose")
	mask.expression == "NULL"
}

test_diagnose_visible_for_platform_admin if {
	columnMask == {} with input as column_input("platform.admin", ["platform_admin"], "diagnose")
}

test_iban_masked_for_data_steward if {
	mask := columnMask with input as column_input("data.steward", ["data_steward"], "iban")
	mask.expression == "'NLxx XXXX XXXX XXXX'"
}

test_iban_visible_for_data_engineer if {
	columnMask == {} with input as column_input("data.engineer", ["data_engineer"], "iban")
}

test_geboortedatum_bucketed_for_data_steward if {
	mask := columnMask with input as column_input("data.steward", ["data_steward"], "geboortedatum")
	mask.expression == "date_trunc('year', geboortedatum)"
}
