# WHO data files

Website imports now download directly from WHO through `ETL/download_who.py`.
They do not read the reconstructed measurements below. Indicator links come
from PostgreSQL, reviewed CSV associations, or a WHO catalogue result explicitly
selected by the user. Selected links are saved in PostgreSQL.

`python ETL/download_who.py --doid DOID:1612` downloads live observations to
`who_live_observations.csv` and imports them into MongoDB. Add `--download-only`
to save without importing. The CSV includes WHO source IDs, population fields,
source URLs and UTC download timestamps. A failed download does not replace the
CSV or import snapshot measurements. The live file is generated only by a
successful WHO download; its absence means it has not been downloaded here.

## Reconstructed offline snapshot

These CSV inputs were reconstructed from the project's existing database exports:

- `who_statistics.csv`: `indicator_code,location_type,location,year,value`
- `final_mappings.csv`: `doid,indicator_code`

`final_mappings.csv` contains 118 original mappings, joined to disease and
indicator names from `sql/disease_wiki.sql`. `who_statistics.csv` contains
226,139 distinct WHO observations recovered from
`nosql/disease_wiki.observations.json`. Observations shared by several disease
mappings appear once in the WHO CSV; joining the mappings restores the original
251,775 disease-linked records.

This is the existing project snapshot, covering observations for 46 diseases and
93 indicators, rather than a new WHO download. MongoDB document IDs are omitted;
missing/NaN measurements are represented by empty CSV fields. Every exported
measurement is retained, including records with repeated indicator/place/year
keys but different values. Population dimensions absent from the export cannot
be recovered.

At least one file must also include `indicator_name`. Mappings may include
`disease_name,relationship,relationship_type`; WHO rows may include `low,high`
and source population dimensions.

The offline pipeline reads these files; website imports use their reviewed
associations but download observations from WHO. New diseases can be linked
through the website's **Find a WHO indicator** search without editing a CSV.
Creating files alone does not provide statistics for every disease.

Running `python ETL/prepare_mdb.py` separately generates
`mongodb_observations.csv` in this directory.
