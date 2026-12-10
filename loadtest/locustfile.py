"""What a load-test user does: ask an answerable question through the gateway.

Started by loadtest/run_matrix.py. The think time is the same in every run, so runs are
comparable. Any reply other than 200 is a failure; an abstention still counts as a success.
"""
import json
import random
from pathlib import Path

from locust import HttpUser, between, task

QUESTIONS = json.loads((Path(__file__).parent / "results" / "pool.json").read_text(encoding="utf-8"))
REQUEST_TIMEOUT_SECONDS = 70  # the gateway itself gives up on a service after 60


class Customer(HttpUser):
    host = "http://127.0.0.1:8080"
    wait_time = between(1, 2)

    @task
    def ask(self) -> None:
        question = random.choice(QUESTIONS)
        with self.client.post("/query", json={"question": question}, name="/query",
                              timeout=REQUEST_TIMEOUT_SECONDS, catch_response=True) as reply:
            if reply.status_code != 200:
                reply.failure(f"HTTP {reply.status_code}")
