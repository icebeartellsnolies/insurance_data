"""Per-container CPU and memory for Prometheus, read from the Docker API.

It talks to the socket proxy (read-only, container endpoints only), not the raw socket.
Labels: service (Compose service name) and container (container name).
"""
import os
import time

import httpx
from prometheus_client import Gauge, start_http_server

DOCKER_URL = os.environ.get("DOCKER_URL", "http://docker-socket-proxy:2375")
PORT = int(os.environ.get("EXPORTER_PORT", "9323"))
INTERVAL = float(os.environ.get("EXPORTER_INTERVAL_SECONDS", "15"))

CPU_PERCENT = Gauge("container_cpu_percent", "CPU use of a container, percent of one core",
                    ["service", "container"])
MEMORY_BYTES = Gauge("container_memory_bytes", "Memory in use by a container (excluding cache)",
                     ["service", "container"])


def cpu_percent(stats: dict) -> float:
    """Same formula as `docker stats`: container CPU delta over system CPU delta."""
    cpu, pre = stats["cpu_stats"], stats["precpu_stats"]
    cpu_delta = cpu["cpu_usage"]["total_usage"] - pre["cpu_usage"]["total_usage"]
    system_delta = cpu.get("system_cpu_usage", 0) - pre.get("system_cpu_usage", 0)
    if system_delta <= 0 or cpu_delta <= 0:
        return 0.0
    online = cpu.get("online_cpus") or len(cpu["cpu_usage"].get("percpu_usage") or [1])
    return cpu_delta / system_delta * online * 100


def memory_bytes(stats: dict) -> int:
    mem = stats["memory_stats"]
    # Subtract page cache so the number tracks what the service really holds.
    return mem.get("usage", 0) - mem.get("stats", {}).get("inactive_file", 0)


def collect(client: httpx.Client) -> None:
    containers = client.get(f"{DOCKER_URL}/containers/json").json()
    # Rebuild the series each pass, so removed containers stop reporting.
    CPU_PERCENT.clear()
    MEMORY_BYTES.clear()
    for container in containers:
        labels = container.get("Labels", {})
        service = labels.get("com.docker.compose.service", "unknown")
        name = container["Names"][0].lstrip("/")
        stats = client.get(f"{DOCKER_URL}/containers/{container['Id']}/stats",
                           params={"stream": "false"}).json()
        CPU_PERCENT.labels(service, name).set(cpu_percent(stats))
        MEMORY_BYTES.labels(service, name).set(memory_bytes(stats))


def main() -> None:
    start_http_server(PORT)
    with httpx.Client(timeout=10) as client:
        while True:
            try:
                collect(client)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                print(f"collect failed: {exc!r}", flush=True)
            time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
