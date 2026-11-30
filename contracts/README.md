# contracts — Owner: Jeff

`openapi.yaml`: the API contract shared by v1 and v2 (version 0.3.0), designed on SwaggerHub and exported here.
Every response field must exist in both versions, so a client cannot tell which one served a request.
`schemas.py` holds the response models; `endpoints.py` registers the six endpoints on both apps and builds
every response from tool results, so v1 and v2 can only differ in `explanation`. RequestLog is the one table
not served: each item names the version that answered.

| Endpoint | Table | Response |
|---|---|---|
| `GET /routes/{route_id}/reliability` | RouteSummary, Alerts, Anomalies, LiveState, Crowding, PredictionAccuracy | `ReliabilityResponse` |
| `GET /routes/{route_id}/live` | LiveState | `LiveResponse` (200 with an empty list when no bus is in service) |
| `GET /routes/{route_id}/stops/{stop_id}/reliability` | Baselines | `StopReliabilityResponse` |
| `GET /routes/{route_id}/segments` | SegmentDelays | `SegmentDelaysResponse` (top 10, sample-weighted) |
| `GET /routes/{route_id}/crowding` | Crowding | `CrowdingResponse` |
| `GET /routes/{route_id}/prediction-accuracy` | PredictionAccuracy | `PredictionAccuracyResponse` |

`publish.py`, installed by both apps: the spec's `servers` (the public API Gateway URL) and its `x-api-key`
header scheme, so SwaggerHub's "Try it out" can call the live service; CORS for browsers; the `route_id`
format (1–6 letters or digits) and `stop_id` format (1–10), else 422. `scripts/generate_openapi.py` regenerates `openapi.yaml` with the
same additions. Calling the API needs the key: get it from a team member, never from the repo.
