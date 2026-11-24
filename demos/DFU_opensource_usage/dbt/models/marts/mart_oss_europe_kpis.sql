-- GOLD: single-row KPI table for the dashboard header tiles.
with q as (select * from {{ ref('mart_oss_country_quarter') }} where eu_member),
t as (
    select year, quarter, year_quarter,
           sum(developers) as developers, sum(repositories) as repositories,
           sum(organizations) as organizations, sum(git_pushes) as git_pushes,
           sum(population_2024) as population
    from q group by 1, 2, 3
),
first_q as (select * from t order by year, quarter limit 1),
last_q  as (select * from t order by year desc, quarter desc limit 1)
select
    last_q.year_quarter                                                                   as latest_quarter,
    first_q.year_quarter                                                                  as baseline_quarter,
    last_q.developers                                                                     as eu27_developers,
    first_q.developers                                                                    as eu27_developers_baseline,
    round(100.0 * (last_q.developers - first_q.developers) / nullif(first_q.developers, 0), 1) as eu27_developer_growth_pct,
    last_q.repositories                                                                   as eu27_repositories,
    last_q.organizations                                                                  as eu27_organizations,
    last_q.git_pushes                                                                     as eu27_git_pushes_latest_quarter,
    round(1000.0 * last_q.developers / nullif(last_q.population, 0), 1)                   as eu27_developers_per_1000,
    (select count(distinct iso2_code) from q)                                             as eu_countries_covered,
    (select max(share_pct) from {{ ref('mart_oss_license_mix_eu') }} m
      where m.license_family = 'Permissive'
        and m.year * 10 + m.quarter = (select max(year * 10 + quarter) from {{ ref('mart_oss_license_mix_eu') }})
    )                                                                                     as permissive_license_share_pct
from last_q cross join first_q
