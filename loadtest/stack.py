"""Docker, Prometheus and logging helpers for the load tests."""
import csv
import json
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "loadtest" / "results"
GATEWAY = "http://127.0.0.1:8080"  # not "localhost": avoids a slow IPv6 lookup on Windows
PROMETHEUS = "http://127.0.0.1:9090"

SCALED = ("gateway", "retrieval", "embedding", "generation")  # the services that get replicas
WORKERS = 2  # ingestion workers, the same in every run
SAMPLE_SECONDS = 5
# Routes whose request counts show how evenly the load balancer spreads work.
SPREAD_ROUTES = {"gateway": "/query", "retrieval": "/retrieve",
                 "embedding": "/embed", "generation": "/generate"}
SAMPLE_COLUMNS = ["time", "container", "service", "cpu_percent", "cpu_limit_cores", "memory_mib"]
SIZE_IN_MIB = {"B": 1 / 2**20, "KiB": 1 / 1024, "MiB": 1.0, "GiB": 1024.0}


def log(message: str) -> None:
    """Print a line and keep it in the run log, which is part of the evidence."""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {message}"
    print(line, flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    with (RESULTS / "run_log.txt").open("a", encoding="utf-8") as out:
        out.write(line + "\n")


def docker(*args: str) -> str:
    """Run a docker command from the repo root and return its output."""
    done = subprocess.run(["docker", *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", check=False)
    if done.returncode:
        raise RuntimeError(f"docker {' '.join(args)} failed: {done.stderr.strip()[:300]}")
    return done.stdout


# ---- the stack ----

def start_stack(replicas: int) -> None:
    """Start everything with `replicas` copies of the scaled services.

    Always pass every --scale flag: a partial `up` resets the replica counts.
    """
    scale = [arg for name in SCALED for arg in ("--scale", f"{name}={replicas}")]
    docker("compose", "up", "-d", *scale, "--scale", f"ingestion-worker={WORKERS}")


def compose_containers() -> list[dict]:
    text = docker("compose", "ps", "--format", "json").strip()
    if text.startswith("["):  # older compose prints one array, newer prints one object a line
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines()]


def wait_until_ready(replicas: int, timeout: float = 300) -> None:
    """Wait until every scaled service has `replicas` healthy containers."""
    deadline = time.monotonic() + timeout
    while True:
        healthy = [c["Service"] for c in compose_containers()
                   if c["State"] == "running" and c.get("Health") == "healthy"]
        counts = {name: healthy.count(name) for name in SCALED}
        if all(count == replicas for count in counts.values()):
            return
        if time.monotonic() > deadline:
            raise RuntimeError(f"stack not ready after {timeout:.0f}s: {counts}")
        time.sleep(5)


def generation_mode() -> str:
    """LLM_MODE as the running generation container sees it ('live' or 'mock')."""
    return docker("compose", "exec", "-T", "generation", "printenv", "LLM_MODE").strip()


def index_points(collection: str = "policies_512_10") -> int:
    code = ("import httpx;print(httpx.get('http://qdrant:6333/collections/"
            f"{collection}').json()['result']['points_count'])")
    return int(docker("compose", "exec", "-T", "retrieval", "python", "-c", code).strip())


def log_machine() -> None:
    cpus, memory = docker("info", "--format", "{{.NCPU}}|{{.MemTotal}}").strip().split("|")
    log(f"Docker sees {cpus} CPUs and {int(memory) / 2**30:.1f} GiB of memory")


# ---- resource samples ----

def parse_mib(usage: str) -> float:
    """'65.71MiB / 7.583GiB' -> 65.71: the part before the slash, in MiB."""
    value, unit = re.fullmatch(r"([\d.]+)\s*([A-Za-z]+)", usage.split("/")[0].strip()).groups()
    return float(value) * SIZE_IN_MIB[unit]


def read_stats() -> list[dict]:
    out = docker("stats", "--no-stream", "--format", "{{json .}}")
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def container_info() -> dict[str, tuple[str, float]]:
    """{container name: (compose service, CPU limit in cores)} for running containers."""
    ids = docker("ps", "-q").split()
    template = ('{{.Name}}|{{index .Config.Labels "com.docker.compose.service"}}'
                "|{{.HostConfig.NanoCpus}}")
    info = {}
    for line in docker("inspect", "--format", template, *ids).splitlines():
        name, service, nano_cpus = line.split("|")
        info[name.lstrip("/")] = (service, int(nano_cpus) / 1e9)
    return info


def sample_row(stat: dict, info: dict, when: str) -> list:
    """One CSV row. CPU is in percent of one core (100 = one full core)."""
    service, cpu_limit = info.get(stat["Name"], ("unknown", 0.0))
    return [when, stat["Name"], service, float(stat["CPUPerc"].rstrip("%")),
            cpu_limit, round(parse_mib(stat["MemUsage"]), 1)]


def total_memory_mib() -> float:
    return sum(parse_mib(stat["MemUsage"]) for stat in read_stats())


def restart_counts() -> dict[str, int]:
    """How often each container was restarted. A rise during a run suggests an out-of-memory kill."""
    template = "{{.Name}}|{{.RestartCount}}"
    lines = docker("inspect", "--format", template, *docker("ps", "-q").split()).splitlines()
    return {name.lstrip("/"): int(count) for name, count in (line.split("|") for line in lines)}


class Sampler(threading.Thread):
    """Writes CPU and memory of every container to a CSV every few seconds."""

    def __init__(self, path: Path, interval: float = SAMPLE_SECONDS):
        super().__init__(daemon=True)
        self.path = path
        self.interval = interval
        self._stop_requested = threading.Event()

    def run(self) -> None:
        info = container_info()
        with self.path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(SAMPLE_COLUMNS)
            while True:
                try:
                    when = datetime.now().isoformat(timespec="seconds")
                    writer.writerows(sample_row(stat, info, when) for stat in read_stats())
                    handle.flush()
                except (RuntimeError, ValueError, KeyError) as exc:
                    log(f"WARNING: one resource sample failed: {exc}")
                if self._stop_requested.wait(self.interval):
                    return

    def stop(self) -> None:
        self._stop_requested.set()
        self.join(timeout=30)


# ---- request spread ----

def request_spread(seconds: int) -> dict[str, dict[str, float]]:
    """{service: {replica address: requests handled in the last `seconds`}} from Prometheus."""
    spread = {}
    for service, route in SPREAD_ROUTES.items():
        query = ('sum by (instance) (increase(http_requests_total'
                 f'{{service="{service}",route="{route}"}}[{seconds}s]))')
        reply = httpx.get(f"{PROMETHEUS}/api/v1/query", params={"query": query}, timeout=10)
        reply.raise_for_status()
        spread[service] = {item["metric"]["instance"]: round(float(item["value"][1]), 1)
                           for item in reply.json()["data"]["result"]}
    return spread
