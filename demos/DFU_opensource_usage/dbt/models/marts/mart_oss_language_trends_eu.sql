-- GOLD: top programming languages across the EU27 over time (distinct pushers).
with agg as (
    select
        s.year, s.quarter, s.year_quarter, s.quarter_start_date, s.language,
        sum(s.num_pushers) as pushers
    from {{ ref('stg_github_languages') }} s
    join {{ ref('dfu_european_countries') }} c on c.iso2_code = s.iso2_code and c.eu_member
    group by 1, 2, 3, 4, 5
),
latest as (select max(year * 10 + quarter) as yq from agg),
top_languages as (
    select agg.language
    from agg cross join latest
    where agg.year * 10 + agg.quarter = latest.yq
    order by agg.pushers desc
    limit 10
)
select
    agg.*,
    rank() over (partition by agg.year, agg.quarter order by agg.pushers desc) as rank_in_quarter
from agg
join top_languages t on t.language = agg.language
