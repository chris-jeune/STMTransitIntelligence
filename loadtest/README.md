# loadtest — Owner: Anuli

Locust or k6 scripts that apply the same fixed load at each canary step (10% → 25% → 50% → 100%).

`locustfile.py`: `RATE` requests/second in total (default 2), spread over the contract's endpoints. Each
simulated user waits for its answer, so the rate is split over many users: each sends one request every
`users / RATE` seconds. Use enough users that this interval is longer than the slowest answer (60 users: 30 s,
above the gateway's 29 s cut); then the rate is the same at every step whatever v1 or v2's latency. With 2 users
each sending once a second, the rate fell to 0.73 requests/s whenever v2 answered (5–13 s). Routes are drawn
with a fixed seed.

```
pip install locust
API_KEY=<the key> locust -f loadtest/locustfile.py --headless --users 60 --spawn-rate 10 --run-time 45m --host <InvokeUrl>
python scripts/canary.py run --minutes 10      # in a second terminal: 10 → 25 → 50 → 100%
```

The gateway requires the `x-api-key` header (`API_KEY`); its usage plan allows 10 requests/s and 20,000 a
day. The canary uses 2 requests/s: at the 50% step v2 gets ~1 request/s × ~9 s ≈ 9 concurrent calls, under its
cap of 20; 45 minutes is ~5,400 requests, well within the API Gateway and Lambda free tiers.
