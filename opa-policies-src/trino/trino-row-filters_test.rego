package trino

import rego.v1

# Er zijn geen row filters gedefinieerd: elke tabel krijgt de default [].
test_no_row_filter_by_default if {
	rowFilters == [] with input as {
		"context": {"identity": {"user": "data.steward", "groups": ["data_steward"]}},
		"action": {
			"operation": "GetRowFilters",
			"resource": {"table": {"catalogName": "gold", "schemaName": "sales", "tableName": "orders"}},
		},
	}
}
