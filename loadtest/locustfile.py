"""Fixed-rate load for the canary steps: RATE requests/second in total (default 2), the same at every step
(10% -> 25% -> 50% -> 100%) whatever v1 or v2's latency. Each simulated user waits for its answer, so the rate
is split over many users: each sends one request every users / RATE seconds, starting at a random point of that
interval so the requests don't bunch. With 60 users that is one request every 30 s per user, longer than the
gateway's 29 s cut, so even the slowest answer can't lower the rate (with 2 users, the Nov 30 promotion got
0.73 requests/s instead of 2: each user waited 5-13 s on v2).
Requests are spread over the contract's endpoints: reliability half the time, each other endpoint one tenth
(the stop endpoint uses a stop the segments endpoint returned for that route).

    pip install locust
    locust -f loadtest/locustfile.py --headless --users 60 --spawn-rate 10 --run-time 45m \
        --host https://<api-id>.execute-api.us-east-2.amazonaws.com/prod

API_KEY is required: the gateway answers 403 without the x-api-key header. ROUTES (comma-separated) overrides
the routes requested; they are drawn at random, with a fixed seed so two
runs send the same sequence. 404s for routes without data count as successes: the contract defines them.
"""

import os
import random
import time

from locust import HttpUser, task

ROUTES = os.getenv("ROUTES", "18,24,51,55,67,80,105,121,139,141,165,439,467,69,45").split(",")
RATE = float(os.getenv("RATE", "2"))  # requests/second, all users together
_rng = random.Random(6313)
STOPS: dict[str, str] = {}  # route -> a stop on it, learned from /segments answers


API_KEY = os.environ["API_KEY"]


def pace(users: int, rate: float = RATE) -> float:
    """Seconds between two requests of one user, so `users` users send `rate` requests/second together."""
    return max(users, 1) / rate


class Commuter(HttpUser):

    def on_start(self):
        self.client.headers["x-api-key"] = API_KEY
        self._pace = pace(self.environment.runner.target_user_count)
        # Locust runs a user's first task right after on_start, so the offset is slept here: otherwise all users
        # fire at once and the burst trips the gateway's throttle (burst 20 -> HTTP 429).
        time.sleep(random.uniform(0, self._pace))  # cooperative: Locust patches time.sleep for gevent
        self._last = time.monotonic()  # start of the request about to be sent

    def wait_time(self) -> float:
        """Until this user's next slot. A request slower than the pace starts the next one at once (no backlog)."""
        now = time.monotonic()
        self._last = max(self._last + self._pace, now)
        return self._last - now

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
