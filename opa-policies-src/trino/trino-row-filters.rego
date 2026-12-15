package trino

# Row filters (R-BIO-11).
#
# Per (rol × schema) een filter-expressie die Trino aan elke SELECT toevoegt.
# Trino verwacht: data.trino.rowFilters → [ { "expression": "..." }, ... ]
# Default (trino-base.rego): geen filter.
#
# Er zijn op dit moment geen row filters gedefinieerd. Voorbeeld van een regel:
#
#   rowFilters := [{"expression": "regio_code = 'NORTH'"}] if {
#       "regional_analyst" in user_roles
#       resource_schema == "sales"
#   }
