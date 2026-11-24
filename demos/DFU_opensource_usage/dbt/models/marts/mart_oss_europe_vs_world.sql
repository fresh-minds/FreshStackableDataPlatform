-- GOLD: developer growth of the EU27 vs other large economies, indexed to the
-- first available quarter (2020-Q1 = 100).
with d as (
    select iso2_code, year, quarter, year_quarter, quarter_start_date, developers
    from {{ ref('stg_github_developers') }}
    where iso2_code in ('EU', 'US', 'CN', 'IN', 'BR', 'JP')
),
base as (
    select iso2_code, developers as developers_base
    from d
    where year * 10 + quarter = (select min(year * 10 + quarter) from d)
)
select
    d.iso2_code,
    case d.iso2_code
        when 'EU' then 'European Union (EU27)'
        when 'US' then 'United States'
        when 'CN' then 'China'
        when 'IN' then 'India'
        when 'BR' then 'Brazil'
        when 'JP' then 'Japan'
    end                                                              as economy_name,
    d.year,
    d.quarter,
    d.year_quarter,
    d.quarter_start_date,
    d.developers,
    round(100.0 * d.developers / nullif(b.developers_base, 0), 1)   as developers_index
from d
join base b on b.iso2_code = d.iso2_code
