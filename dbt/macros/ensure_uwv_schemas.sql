{# Target-aware schema-bootstrap voor het UWV-platform.

   Gebruik (in dbt_project.yml):
     on-run-start: "{{ ensure_uwv_schemas() }}"

   Per target:
   - trino    → CREATE SCHEMA ... WITH (location = 's3a://uwv-<laag>/<naam>/')
                voor elk silver/gold-schema dat een model, seed of snapshot in
                dit project gebruikt (afgeleid uit de dbt-graph).
                Stackable's Hive-Metastore heeft geen globale warehouse.dir,
                dus elke schema MOET een expliciete S3-locatie hebben.
   - default → no-op + waarschuwing, zodat onbekende targets niet stilletjes
               schema-creatie missen.
#}
{% macro ensure_uwv_schemas() %}
    {%- if target.type == 'trino' -%}
        {%- if execute -%}
            {%- set seen = [] -%}
            {%- for node in graph.nodes.values()
                  if node.resource_type in ('model', 'seed', 'snapshot')
                  and node.database in ('silver', 'gold') -%}
                {%- set key = node.database ~ '.' ~ node.schema -%}
                {%- if key not in seen -%}
                    {%- do seen.append(key) -%}
                    {%- do run_query(
                        "CREATE SCHEMA IF NOT EXISTS " ~ key ~
                        " WITH (location = 's3a://uwv-" ~ node.database ~ "/" ~ node.schema ~ "/')"
                    ) -%}
                {%- endif -%}
            {%- endfor -%}
        {%- endif -%}
        SELECT 1 AS uwv_schemas_ensured_trino
    {%- else -%}
        {{ log("WARN: ensure_uwv_schemas() — onbekende target.type='" ~ target.type ~ "'; schema-creatie overgeslagen", info=true) }}
        SELECT 1 AS uwv_schemas_skipped_unknown_target
    {%- endif -%}
{% endmacro %}
