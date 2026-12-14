package trino

# Tests for the platform_reader (demo) read-only role.
#
# Can read all catalogs (bronze, silver, gold, sensitive, sandbox) without
# per-query purpose headers, gets PII/medical/IBAN columns masked, and is
# strictly denied all write/DDL/procedure operations.

import rego.v1

_reader_configmap := {"opa-trino-bundle": {"uwv-platform": {"uwv_role_mappings": {
	"roles": {"platform_reader": {
		"catalogs": ["bronze", "silver", "gold", "sensitive", "sandbox", "system", "system_jdbc"],
		"schemas": null,
		"purposes": ["*"],
		"can_see_pii": false,
		"can_see_medical": false,
		"can_see_bankrekening": false,
		"regio_filter": false,
		"break_glass": false,
	}},
	"resource_purposes": {
		"gold.uc01_wia_funnel.*": ["sturingsinfo"],
		"sensitive.wajong.*": ["reintegratie", "behandeling"],
	},
	"sensitive_columns": {},
}}}}

_reader_input(catalog, schema, table, op) := {
	"context": {"identity": {"user": "demo", "groups": ["platform_reader"]}},
	"action": {"operation": op, "resource": {"table": {
		"catalogName": catalog,
		"schemaName": schema,
		"tableName": table,
	}}},
}

test_reader_reads_bronze if {
	allow with input as _reader_input("bronze", "uwv", "raw_wia", "SelectFromColumns")
		with data.configmap as _reader_configmap
}

test_reader_reads_gold if {
	allow with input as _reader_input("gold", "uc01_wia_funnel", "mart_uc01_wia_funnel_daily", "SelectFromColumns")
		with data.configmap as _reader_configmap
}

test_reader_reads_sensitive if {
	allow with input as _reader_input("sensitive", "wajong", "dossier", "SelectFromColumns")
		with data.configmap as _reader_configmap
}

test_reader_demo_fallback_without_groups if {
	allow with input as {
		"context": {"identity": {"user": "demo"}},
		"action": {"operation": "SelectFromColumns", "resource": {"table": {
			"catalogName": "gold",
			"schemaName": "uc01_wia_funnel",
			"tableName": "mart_uc01_wia_funnel_daily",
		}}},
	}
		with data.configmap as _reader_configmap
}

test_reader_denied_writes if {
	not allow with input as _reader_input("gold", "uc01_wia_funnel", "x", "InsertIntoTable")
		with data.configmap as _reader_configmap
	not allow with input as _reader_input("bronze", "uwv", "x", "DropTable")
		with data.configmap as _reader_configmap
	not allow with input as _reader_input("silver", "wia", "x", "DeleteFromTable")
		with data.configmap as _reader_configmap
	not allow with input as _reader_input("bronze", "uwv", "x", "CreateTable")
		with data.configmap as _reader_configmap
	not allow with input as _reader_input("bronze", "system", "register_table", "ExecuteProcedure")
		with data.configmap as _reader_configmap
}

test_reader_masks_pii_medical_iban if {
	bsn_mask := columnMask with input as {
		"context": {"identity": {"user": "demo", "groups": ["platform_reader"]}},
		"action": {"resource": {"column": {"catalogName": "silver", "schemaName": "persoon", "tableName": "client", "columnName": "bsn"}}},
	}
		with data.configmap as _reader_configmap
	bsn_mask.expression == "concat('XXXXXX', substr(bsn, 7, 3))"

	iban_mask := columnMask with input as {
		"context": {"identity": {"user": "demo", "groups": ["platform_reader"]}},
		"action": {"resource": {"column": {"catalogName": "silver", "schemaName": "ww", "tableName": "betaling", "columnName": "iban"}}},
	}
		with data.configmap as _reader_configmap
	iban_mask.expression == "'NLxx XXXX XXXX XXXX'"

	diag_mask := columnMask with input as {
		"context": {"identity": {"user": "demo", "groups": ["platform_reader"]}},
		"action": {"resource": {"column": {"catalogName": "sensitive", "schemaName": "wajong", "tableName": "dossier", "columnName": "diagnose"}}},
	}
		with data.configmap as _reader_configmap
	diag_mask.expression == "NULL"
}
