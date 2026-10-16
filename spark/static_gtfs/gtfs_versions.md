# Archived static GTFS versions

The zips are **not** stored in git (size; data, not source). Each version is kept locally and, once the
bucket exists, in `s3://<bucket>/static/gtfs_version=<feed_version>/`. This manifest records what was
archived so any copy can be checked against it (`sha256sum gtfs_stm.zip`, or `certutil -hashfile gtfs_stm.zip SHA256` on Windows).

| feed_version | Valid (feed_info) | Periods inside (calendar.txt) | Downloaded | Size (bytes) | SHA-256 | Local copy | S3 |
|---|---|---|---|---|---|---|---|
| `20261007130000_26N` | 2026-08-24 → 2027-01-03 | `26S` 2026-08-24 → 2026-10-25 (48 services, 74,353 trips); `26N` 2026-10-26 → 2027-01-03 (104 services, 157,434 trips) | 2026-10-16 | 66,986,453 | `50c8481c9f67de7815c5c8ac64c541b6ecfbc730e9db1be641215e94ac63503e` | Christian's laptop | not uploaded |

Source: https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip

## `20261007130000_26N` contents

`agency`, `calendar`, `calendar_dates`, `directions`, `feed_info`, `route_patterns`, `routes`, `shapes`,
`stop_times` (326 MB unzipped), `stops`, `translations`, `trips`. 210 routes (206 bus, 4 metro), 231,787 trips.

Differs from the file list in `docs/stm-data-analysis.md` §3.1: no `frequencies.txt`, no fare files;
metro routes 1, 2, 4, 5 have timetabled trips in `stop_times.txt` (13,824 trips).
