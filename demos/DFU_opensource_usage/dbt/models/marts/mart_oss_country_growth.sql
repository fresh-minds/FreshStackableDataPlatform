-- GOLD: one row per European country — growth from the first to the latest quarter.
with a as (select * from {{ ref('int_country_quarter_activity') }}),
bounds as (select min(year * 10 + quarter) as first_yq, max(year * 10 + quarter) as last_yq from a),
f as (select a.* from a cross join bounds where a.year * 10 + a.quarter = bounds.first_yq),
l as (select a.* from a cross join bounds where a.year * 10 + a.quarter = bounds.last_yq)
select
    l.iso2_code,
    l.country_name,
    l.region,
    l.eu_member,
    f.year_quarter                                                           as baseline_quarter,
    l.year_quarter                                                           as latest_quarter,
    f.developers                                                             as developers_baseline,
    l.developers                                                             as developers_latest,
    l.developers - f.developers                                              as developers_added,
    round(100.0 * (l.developers - f.developers) / nullif(f.developers, 0), 1) as developers_growth_pct,
    round(1000.0 * l.developers / nullif(l.population_2024, 0), 2)           as developers_per_1000_inhabitants,
    l.repositories                                                           as repositories_latest,
    l.organizations                                                          as organizations_latest,
    rank() over (order by 1.0 * (l.developers - f.developers) / nullif(f.developers, 0) desc) as growth_rank
from l
join f on f.iso2_code = l.iso2_code
