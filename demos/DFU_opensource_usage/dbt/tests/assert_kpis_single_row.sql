-- The KPI mart must contain exactly one row.
select count(*) as n from {{ ref('mart_oss_europe_kpis') }} having count(*) <> 1
