-- Day-grain time spine for the dbt semantic layer (MetricFlow): dbt parse
-- validates the semantic models against it. 4,000 rows, built with the
-- intermediate models (DAG step dbt_transform.intermediate).
select cast(d as date) as date_day
from unnest(sequence(date '2020-01-01', date '2030-12-31', interval '1' day)) as t(d)
