# ADR-005: InfluxDB 3 Core, verified by a spike in M0

Status: accepted (provisional until the M0 spike passes)
Date: 2026-11-29
Decision owner: project owner (delegated the final call to Claude; to be reviewed with mentor)

## Context

We store raw readings, features, predictions and later vision results as time series. The
guide names InfluxDB, and the version choice matters: InfluxDB 2.x and 3.x differ in query
language, storage engine, licensing and limits. Queries range from "latest value per motor"
(seconds) to "utilisation trend for Line 1" (days or weeks).

Concepts:
- A **time-series database** is optimised for appending timestamped values and querying them by time range.
- **Retention** means old data is deleted automatically after a set period.
- **Downsampling** means storing coarser aggregates (for example hourly averages) for long-term trends.
- **Compaction** means merging many small storage files into fewer large ones, so queries over
  long ranges stay fast.

## Options considered

| Label | Option | License | Pros | Cons |
|---|---|---|---|---|
| Best-quality | InfluxDB 3 Enterprise | Commercial | Compaction (fast long-range queries), high availability, read replicas, role-based access control | Paid; the free tier is for at-home use only, not company work |
| **Balanced (chosen)** | InfluxDB 3 Core (3.11.x per official notes; 3.12 announced) | MIT / Apache 2.0 | Actively developed; **SQL** (a transferable skill) plus InfluxQL; retention per database; official Python client | No compactor in Core; documented query limit of about 72 hours (file-based, 432 files by default; sources conflict on whether it is still enforced); at most 5 databases |
| Simplest | InfluxDB 2.9 OSS | MIT | Mature, built-in UI, downsampling tasks, no query-range limit | Maintenance mode; its query language (Flux) is in maintenance, so we would use InfluxQL; not the product's future |

## Decision

Use InfluxDB 3 Core, with the **first M0 storage task being a verification spike**:
1. Write 7 days of back-dated simulated readings for 3 motors.
2. Run a 7-day hourly-average query and a "latest value" query.
3. Record the results and timings in this ADR.

If the 7-day query fails or is impractically slow, switch to InfluxDB 2.9 OSS before building on it.
At that point only the storage code would be affected.

Storage access is wrapped in one small repository module (`write_readings`, `latest`, `range_agg`),
so the rest of the code never sees the database client.

## Why this (and not the alternatives)

- Not Enterprise: its license is commercial, and the free tier doesn't cover company work.
- Not 2.9 by default: it is in maintenance mode and its query language (Flux) is being
  retired; SQL in 3 Core is the more durable skill and the product's direction.
- The risk in 3 Core is the long-range query limit. Its effect on us is uncertain (sources conflict),
  so we measure it in a one-hour spike instead of guessing.

## When to revisit

- The spike fails: switch to 2.9 (cost: under a day during M0).
- Long-range analytics become slow at real data volumes: downsample into a separate table,
  or move to Enterprise or TimescaleDB. Cost: about 2–5 days thanks to the repository module.

## Consequences

- Good: open license, SQL, active development.
- Bad: no compaction; long-range trends must rely on downsampled tables.
- Follow-up: retention and downsampling policy in M1.

## References

- Core query docs (72-hour note): https://docs.influxdata.com/influxdb3/core/get-started/query/
- Community thread on the limit: https://community.influxdata.com/t/influxdb-3-core-seems-to-ignore-the-72-hour-query-time-range-limit/57443
- Enterprise at-home announcement and limit update: https://community.influxdata.com/t/announcing-influxdb-3-enterprise-free-for-at-home-use-and-an-update-on-influxdb-3-core-s-72-hour-limitation/56109
- Core release notes: https://docs.influxdata.com/influxdb3/core/release-notes/
- Q3 2026 recap (3.12): https://www.influxdata.com/blog/q3-recap-influxdb/
- 2.x release notes: https://docs.influxdata.com/influxdb/v2/reference/release-notes/influxdb/
- endoflife.date: https://endoflife.date/influxdb
