-- License usage (distinct pushers) classified into license families.
select
    upper(iso2_code)                                          as iso2_code,
    year,
    quarter,
    cast(year as varchar) || '-Q' || cast(quarter as varchar) as year_quarter,
    {{ quarter_start('year', 'quarter') }}                    as quarter_start_date,
    spdx_license,
    case
        when spdx_license in ('MIT', 'MIT-0', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', '0BSD',
                              'ISC', 'Unlicense', 'Zlib', 'BSL-1.0', 'CC0-1.0', 'WTFPL') then 'Permissive'
        when spdx_license like 'GPL-%' or spdx_license like 'AGPL-%' or spdx_license like 'LGPL-%'
          or spdx_license like 'MPL-%' or spdx_license like 'EUPL-%' or spdx_license like 'EPL-%'
          or spdx_license like 'CC-BY-SA-%' then 'Copyleft'
        when spdx_license is null or spdx_license in ('', 'NOASSERTION', 'NONE') then 'Unspecified'
        else 'Other'
    end                                                       as license_family,
    cast(num_pushers as bigint)                               as num_pushers
from {{ source('github_innovation_graph', 'raw_licenses') }}
where num_pushers is not null
