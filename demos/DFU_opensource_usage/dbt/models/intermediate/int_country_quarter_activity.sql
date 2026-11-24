-- One row per European country per quarter with all activity measures joined.
with countries as (select * from {{ ref('dfu_european_countries') }}),
dev  as (select * from {{ ref('stg_github_developers') }}),
repo as (select * from {{ ref('stg_github_repositories') }}),
org  as (select * from {{ ref('stg_github_organizations') }}),
push as (select * from {{ ref('stg_github_git_pushes') }})
select
    c.iso2_code,
    c.country_name,
    c.region,
    c.eu_member,
    c.population_2024,
    d.year,
    d.quarter,
    d.year_quarter,
    d.quarter_start_date,
    d.developers,
    r.repositories,
    o.organizations,
    p.git_pushes
from dev d
join countries c on c.iso2_code = d.iso2_code
left join repo r on r.iso2_code = d.iso2_code and r.year = d.year and r.quarter = d.quarter
left join org  o on o.iso2_code = d.iso2_code and o.year = d.year and o.quarter = d.quarter
left join push p on p.iso2_code = d.iso2_code and p.year = d.year and p.quarter = d.quarter
