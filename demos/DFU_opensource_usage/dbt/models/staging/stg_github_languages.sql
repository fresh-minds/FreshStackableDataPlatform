-- Programming-language usage (distinct pushers) per economy and quarter.
select
    upper(iso2_code)                                          as iso2_code,
    year,
    quarter,
    cast(year as varchar) || '-Q' || cast(quarter as varchar) as year_quarter,
    {{ quarter_start('year', 'quarter') }}                    as quarter_start_date,
    language,
    language_type,
    cast(num_pushers as bigint)                               as num_pushers
from {{ source('github_innovation_graph', 'raw_languages') }}
where num_pushers is not null
