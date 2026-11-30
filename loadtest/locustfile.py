"""Fixed-rate load for the canary steps: every simulated user sends one request per second, so
`--users N` gives N requests/second at every step (10% -> 25% -> 50% -> 100%), whatever v1 or v2's latency.
Requests are spread over the contract's endpoints: reliability half the time, each other endpoint one tenth
(the stop endpoint uses a stop the segments endpoint returned for that route).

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
STOPS: dict[str, str] = {}  # route -> a stop on it, learned from /segments answers


API_KEY = os.environ["API_KEY"]


class Commuter(HttpUser):
    wait_time = constant_throughput(1)

    def on_start(self):
        self.client.headers["x-api-key"] = API_KEY

    def _get(self, path: str, name: str):
        with self.client.get(path, name=name, catch_response=True) as r:
            if r.status_code in (200, 404):
                r.success()
            else:
                r.failure(f"HTTP {r.status_code}")
            return r

    @task(5)
    def reliability(self):
        self._get(f"/routes/{_rng.choice(ROUTES)}/reliability", "/routes/{id}/reliability")

    @task(1)
    def live(self):
        self._get(f"/routes/{_rng.choice(ROUTES)}/live", "/routes/{id}/live")

    @task(1)
    def segments(self):
        route = _rng.choice(ROUTES)
        r = self._get(f"/routes/{route}/segments", "/routes/{id}/segments")
        if r.status_code == 200 and r.json().get("segments"):
            STOPS.setdefault(route, r.json()["segments"][0]["from_stop_id"])

    @task(1)
    def stop(self):
        if STOPS:
            route = _rng.choice(sorted(STOPS))
            self._get(f"/routes/{route}/stops/{STOPS[route]}/reliability", "/routes/{id}/stops/{stop}/reliability")
        else:
            self.segments()

    @task(1)
    def crowding(self):
        self._get(f"/routes/{_rng.choice(ROUTES)}/crowding", "/routes/{id}/crowding")

    @task(1)
    def prediction_accuracy(self):
        self._get(f"/routes/{_rng.choice(ROUTES)}/prediction-accuracy", "/routes/{id}/prediction-accuracy")
