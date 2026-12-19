{# Schema resolutie (Trino): gebruik letterlijk de custom schema-naam
   (bv. `silver.<domein>`, `gold.<use-case-id>`). dbt zou anders prefixen met
   `target.schema_<custom>`.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
