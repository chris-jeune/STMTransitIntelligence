# loadtest — Owner: Anuli

Locust or k6 scripts that apply the same fixed load at each canary step (10% → 25% → 50% → 100%).

`locustfile.py`: each simulated user sends one request per second (`constant_throughput(1)`), so `--users N`
is N requests/second at every step regardless of latency. Routes are drawn with a fixed seed.

```
pip install locust
API_KEY=<the key> locust -f loadtest/locustfile.py --headless --users 2 --spawn-rate 2 --run-time 45m --host <InvokeUrl>
python scripts/canary.py run --minutes 10      # in a second terminal: 10 → 25 → 50 → 100%
```

The gateway requires the `x-api-key` header (`API_KEY`); its usage plan allows 10 requests/s and 20,000 a
day. The canary uses 2 requests/s (2 users): at the 50% step v2 gets ~1 request/s × ~9 s ≈ 9 concurrent calls,
under its cap of 20; 45 minutes is ~5,400 requests, well within the API Gateway and Lambda free tiers.
