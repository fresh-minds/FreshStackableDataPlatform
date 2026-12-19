-- Typed, conformed organizations counts per economy and quarter.
select
    upper(iso2_code)                                         as iso2_code,
    year,
    quarter,
    cast(year as varchar) || '-Q' || cast(quarter as varchar) as year_quarter,
    {{ quarter_start('year', 'quarter') }}                   as quarter_start_date,
    cast(organizations as bigint)                                     as organizations
from {{ source('github_innovation_graph', 'raw_organizations') }}
where organizations is not null
