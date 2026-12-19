
# --- batch: FilterColumns (fix, added by DFU_opensource_usage demo) -------
# Trino's batched FilterColumns sends ONE filterResource whose table carries a
# `columns` array and expects the indices INTO THAT ARRAY back. The generic
# batch rule above returns filterResource indices (only 0), so every table
# exposed just its first column through SHOW COLUMNS / information_schema /
# JDBC metadata (Superset, OpenMetadata, dbt catalog). Column masks and
# SELECT authorisation still apply when data is actually read.
batch contains i if {
	authenticated
	input.action.operation == "FilterColumns"
	some i, _ in input.action.filterResources[0].table.columns
}
