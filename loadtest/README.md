# loadtest — Owner: Anuli

Locust or k6 scripts that apply the same fixed load at each canary step (10% → 25% → 50% → 100%).

`locustfile.py`: each simulated user sends one request per second (`constant_throughput(1)`), so `--users N`
is N requests/second at every step regardless of latency. Routes are drawn with a fixed seed.

```
pip install locust
API_KEY=<the key> locust -f loadtest/locustfile.py --headless --users 5 --spawn-rate 5 --run-time 40m --host <InvokeUrl>
python scripts/canary.py run --minutes 10      # in a second terminal: 10 → 25 → 50 → 100%
```

The gateway requires the `x-api-key` header (`API_KEY`); its usage plan allows 10 requests/s and 20,000 a
day. 5 requests/s for 40 minutes is 12,000 requests, within that and within the API Gateway and Lambda free tiers. within the Lambda and API Gateway free tiers.
