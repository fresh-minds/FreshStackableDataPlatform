-- GOLD: open-source activity per European country per quarter, incl. per-capita
-- intensity and year-over-year growth.
select
    a.*,
    round(1000.0 * a.developers / nullif(a.population_2024, 0), 2)              as developers_per_1000_inhabitants,
    lag(a.developers, 4) over (partition by a.iso2_code order by a.year, a.quarter) as developers_same_quarter_prev_year,
    round(100.0 * (a.developers - lag(a.developers, 4) over (partition by a.iso2_code order by a.year, a.quarter))
          / nullif(lag(a.developers, 4) over (partition by a.iso2_code order by a.year, a.quarter), 0), 2)
                                                                                 as developers_yoy_growth_pct
from {{ ref('int_country_quarter_activity') }} a
