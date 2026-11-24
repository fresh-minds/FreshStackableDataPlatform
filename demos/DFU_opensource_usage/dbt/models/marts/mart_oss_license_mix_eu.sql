-- GOLD: license-family mix across the EU27 per quarter (share of pushers).
with agg as (
    select
        l.year, l.quarter, l.year_quarter, l.quarter_start_date, l.license_family,
        sum(l.num_pushers) as pushers
    from {{ ref('stg_github_licenses') }} l
    join {{ ref('dfu_european_countries') }} c on c.iso2_code = l.iso2_code and c.eu_member
    group by 1, 2, 3, 4, 5
)
select
    agg.*,
    round(100.0 * pushers / sum(pushers) over (partition by year, quarter), 2) as share_pct
from agg
