-- Typed, conformed git_pushes counts per economy and quarter.
select
    upper(iso2_code)                                         as iso2_code,
    year,
    quarter,
    cast(year as varchar) || '-Q' || cast(quarter as varchar) as year_quarter,
    {{ quarter_start('year', 'quarter') }}                   as quarter_start_date,
    cast(git_pushes as bigint)                                     as git_pushes
from {{ source('github_innovation_graph', 'raw_git_pushes') }}
where git_pushes is not null
