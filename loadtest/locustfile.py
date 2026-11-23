"""Fixed-rate load for the canary steps: every simulated user sends one request per second, so
`--users N` gives N requests/second at every step (10% -> 25% -> 50% -> 100%), whatever v1 or v2's latency.

    pip install locust
    locust -f loadtest/locustfile.py --headless --users 5 --spawn-rate 5 --run-time 10m \
        --host https://<api-id>.execute-api.us-east-2.amazonaws.com/prod

API_KEY is required: the gateway answers 403 without the x-api-key header. ROUTES (comma-separated) overrides
the routes requested; they are drawn at random, with a fixed seed so two
runs send the same sequence. 404s for routes without data count as successes: the contract defines them.
"""

import os
import random

from locust import HttpUser, constant_throughput, task

ROUTES = os.getenv("ROUTES", "18,24,51,55,67,80,105,121,139,141,165,439,467,69,45").split(",")
_rng = random.Random(6313)


API_KEY = os.environ["API_KEY"]


class Commuter(HttpUser):
    wait_time = constant_throughput(1)

    def on_start(self):
        self.client.headers["x-api-key"] = API_KEY

    @task
    def reliability(self):
        route = _rng.choice(ROUTES)
        with self.client.get(f"/routes/{route}/reliability", name="/routes/{id}/reliability",
                             catch_response=True) as r:
            if r.status_code in (200, 404):
                r.success()
            else:
                r.failure(f"HTTP {r.status_code}")
