# static_gtfs — Owner: Christian

Daily check of https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip. Downloads only on change and
stores each version separately under `static/gtfs_version=<version>/` (zip + Parquet). Never overwrites:
realtime data is joined against the version valid on its service date.

Archived versions (feed version, validity, SHA-256): [`gtfs_versions.md`](gtfs_versions.md).
