# contracts — Owner: Jeff

`openapi.yaml`: the API contract shared by v1 and v2, designed on SwaggerHub and exported here.
Every response field must exist in both versions, so a client cannot tell which one served a request.

`publish.py`, installed by both apps: the spec's `servers` (the public API Gateway URL) and its `x-api-key`
header scheme, so SwaggerHub's "Try it out" can call the live service; CORS for browsers; the `route_id`
format (1–6 letters or digits, else 422). `scripts/generate_openapi.py` regenerates `openapi.yaml` with the
same additions. Calling the API needs the key: get it from a team member, never from the repo.
