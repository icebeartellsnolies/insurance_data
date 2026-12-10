"""Run the load-test matrix: every replica count by every user level.

  python -m loadtest.run_matrix                                  # 1, 2, 4 replicas x 1, 10, 25, 50, 100 users
  python -m loadtest.run_matrix --replicas 1 --users 1 25 100    # a smaller run, or resume

Needs LLM_MODE=mock in .env and refuses to run against the real LLM. For each replica
count it starts the stack and waits until every copy is healthy. For each user level it runs
Locust headless while sampling `docker stats`, then saves the request spread from Prometheus.
Files go to loadtest/results/raw/ and are overwritten when a level is rerun.
"""
import argparse
import json
import math
import subprocess
import sys
import time

import httpx

from loadtest import stack
from loadtest.stack import GATEWAY, RESULTS, log
from scripts.run_eval import ABSTENTION_CATEGORIES, load_questions

RAW = RESULTS / "raw"
POOL = RESULTS / "pool.json"
EXPECTED_POINTS = 72
DISCOVERY_SECONDS = 30  # Prometheus finds new replicas on its next DNS refresh


def build_pool(client: httpx.Client) -> list[str]:
    """Answerable questions the system really answers.

    A question that scores low abstains before the LLM, which would hide the LLM stage
    from the test. Each question is asked once, so this must only run in mock mode.
    """
    pool = []
    for q in load_questions():
        if q["category"] in ABSTENTION_CATEGORIES:
            continue
        reply = client.post(f"{GATEWAY}/query", json={"question": q["question"]})
        reply.raise_for_status()
        if reply.json()["abstained"]:
            log(f"{q['id']} left out of the pool: the system abstains on it")
        else:
            pool.append(q["question"])
    POOL.write_text(json.dumps(pool, indent=2), encoding="utf-8")
    log(f"question pool: {len(pool)} questions")
    return pool


def load_pool(client: httpx.Client) -> list[str]:
    if POOL.exists():
        return json.loads(POOL.read_text(encoding="utf-8"))
    return build_pool(client)


def warm_up(client: httpx.Client, pool: list[str], replicas: int) -> None:
    """A few requests first, so models and connections are loaded before anything is measured."""
    for question in pool[: replicas * 4]:
        client.post(f"{GATEWAY}/query", json={"question": question}).raise_for_status()


def check_index(expected: int) -> None:
    points = stack.index_points()
    if points != expected:
        raise SystemExit(f"The index holds {points} points, expected {expected}. "
                         "Ask your teammate before going on.")
    log(f"index check: {points} points")


def run_locust(replicas: int, users: int, spawn_seconds: int, measure_seconds: int) -> int:
    """Run Locust headless. Returns the seconds the run lasted."""
    prefix = RAW / f"r{replicas}_u{users}"
    spawn_rate = max(users / spawn_seconds, 1)  # users started per second
    run_seconds = math.ceil(users / spawn_rate) + measure_seconds
    command = [sys.executable, "-m", "locust", "-f", "loadtest/locustfile.py", "--headless",
               "--users", str(users), "--spawn-rate", f"{spawn_rate:g}",
               "--run-time", f"{run_seconds}s",
               "--reset-stats",  # statistics restart once all users are running: no warm-up
               "--csv", str(prefix), "--exit-code-on-error", "0"]
    with open(f"{prefix}_locust.log", "wb") as output:
        done = subprocess.run(command, cwd=stack.ROOT, stdout=output, stderr=subprocess.STDOUT)
    if done.returncode:
        raise RuntimeError(f"locust exited with {done.returncode}; see {prefix}_locust.log")
    return run_seconds


def run_level(replicas: int, users: int, args: argparse.Namespace) -> None:
    log(f"--- {replicas} replica(s), {users} user(s) ---")
    restarts_before = stack.restart_counts()
    sampler = stack.Sampler(RAW / f"r{replicas}_u{users}_docker.csv")
    sampler.start()
    try:
        run_seconds = run_locust(replicas, users, args.spawn_seconds, args.measure_seconds)
    finally:
        sampler.stop()

    try:
        spread = stack.request_spread(run_seconds + 20)
        (RAW / f"r{replicas}_u{users}_spread.json").write_text(json.dumps(spread, indent=2), encoding="utf-8")
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log(f"WARNING: no request spread for this run: {exc}")

    for name, count in stack.restart_counts().items():
        if count > restarts_before.get(name, 0):
            log(f"WARNING: {name} restarted during this run (possible out-of-memory kill). "
                "Report it; do not hide it.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--replicas", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--users", type=int, nargs="+", default=[1, 10, 25, 50, 100])
    parser.add_argument("--spawn-seconds", type=int, default=30, help="time to start all users")
    parser.add_argument("--measure-seconds", type=int, default=150, help="measured time after that")
    parser.add_argument("--pause-seconds", type=int, default=30, help="rest between levels")
    parser.add_argument("--expected-points", type=int, default=EXPECTED_POINTS)
    args = parser.parse_args(argv)

    RAW.mkdir(parents=True, exist_ok=True)
    stack.log_machine()
    with httpx.Client(timeout=120) as client:
        for number, replicas in enumerate(args.replicas):
            log(f"=== {replicas} replica(s) of gateway, retrieval, embedding and generation ===")
            stack.start_stack(replicas)
            stack.wait_until_ready(replicas)
            if stack.generation_mode() != "mock":
                raise SystemExit("generation is not in mock mode. Set LLM_MODE=mock in .env "
                                 "and run again: this test must not spend Groq tokens.")
            if number == 0:
                check_index(args.expected_points)
            log(f"memory in use after start: {stack.total_memory_mib():.0f} MiB")
            time.sleep(DISCOVERY_SECONDS)
            pool = load_pool(client)
            warm_up(client, pool, replicas)
            for users in args.users:
                run_level(replicas, users, args)
                time.sleep(args.pause_seconds)  # let queues drain
        check_index(args.expected_points)
    return 0


if __name__ == "__main__":
    sys.exit(main())
