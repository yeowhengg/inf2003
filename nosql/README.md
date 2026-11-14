# NoSQL dataset

`disease_wiki.observations.json` is the original MongoDB Extended JSON WHO observations export. Import manually using `mongoimport --jsonArray` into `disease_wiki.observations`; create the non-unique compound index with `mongosh`. Both commands are in `../README.md`. The imported documents may include NaN measurements and repeated dimension keys; the API filters/flags these appropriately.
