-- Typed, conformed developers counts per economy and quarter.
select
    upper(iso2_code)                                         as iso2_code,
    year,
    quarter,
    cast(year as varchar) || '-Q' || cast(quarter as varchar) as year_quarter,
    {{ quarter_start('year', 'quarter') }}                   as quarter_start_date,
    cast(developers as bigint)                                     as developers
from {{ source('github_innovation_graph', 'raw_developers') }}
where developers is not null
