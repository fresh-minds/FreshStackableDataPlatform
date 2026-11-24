select * from {{ ref('mart_oss_country_quarter') }}
where developers < 0 or repositories < 0 or organizations < 0 or git_pushes < 0
