{# First day of a calendar quarter as DATE, e.g. (2024, 3) -> 2024-07-01 #}
{% macro quarter_start(year_col, quarter_col) -%}
  date_add('month', ({{ quarter_col }} - 1) * 3, date(cast({{ year_col }} as varchar) || '-01-01'))
{%- endmacro %}
