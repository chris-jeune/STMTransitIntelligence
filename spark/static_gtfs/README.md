# static_gtfs — Owner: Christian

`static_loader.py`, run daily. Downloads https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip, hashes
it and, only when the hash is new, stores under `static/gtfs_version=<feed_version>/`: the original zip,
`manifest.json` and Parquet copies of the tables the jobs need (`stop_times` gets a pre-parsed `arrival_s`).
`static/versions.json` indexes every version with its validity; jobs use the newest version valid on a
service date (`transit_core.gtfs_static.select_version`). Never overwrites: a republished version name
with new content is kept as `<feed_version>-<sha prefix>`.

```
python spark/static_gtfs/static_loader.py --dir data [--source gtfs_stm.zip]   # local lake
python spark/static_gtfs/static_loader.py --bucket <bucket>                    # S3
```

`ScheduleCache` keeps versions in memory for the streaming job; `load_schedule_parquet` reads one version.
Archived versions (human record): [`gtfs_versions.md`](gtfs_versions.md).
