-- Grain check: one row per country per quarter.
select iso2_code, year, quarter, count(*) as n
from {{ ref('mart_oss_country_quarter') }}
group by 1, 2, 3
having count(*) > 1
