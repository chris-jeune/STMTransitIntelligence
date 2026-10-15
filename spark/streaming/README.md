# streaming (speed layer) — Owner: Christian

Spark Structured Streaming, 1-minute trigger, checkpointed. Reads new raw snapshots, joins the schedule,
computes live delays, flags anomalies against Baselines, writes LiveState / Anomalies / Alerts to DynamoDB.
