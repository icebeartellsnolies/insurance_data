"""Turn the raw load-test files into graphs and result tables.

  python -m loadtest.plot

Reads loadtest/results/raw/. Writes loadtest/results/graphs/*.png and loadtest/results/table.md.
"""
import csv
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to files, no window
import matplotlib.pyplot as plt  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "results"
RAW = RESULTS / "raw"
GRAPHS = RESULTS / "graphs"
SERVICES = ("traefik", "gateway", "retrieval", "embedding", "generation", "qdrant")
NEAR_LIMIT_PERCENT = 80


def run_files(suffix: str):
    """(replicas, users, path) for every raw file ending in `suffix`, such as '_stats.csv'."""
    for path in sorted(RAW.glob(f"r*_u*{suffix}")):
        match = re.fullmatch(rf"r(\d+)_u(\d+){re.escape(suffix)}", path.name)
        if match:
            yield int(match[1]), int(match[2]), path


def load_stats() -> dict[tuple[int, int], dict]:
    """Locust totals per (replicas, users)."""
    runs = {}
    for replicas, users, path in run_files("_stats.csv"):
        with path.open(encoding="utf-8", newline="") as handle:
            total = next(row for row in csv.DictReader(handle) if row["Name"] == "Aggregated")
        requests = int(total["Request Count"])
        failures = int(total["Failure Count"])
        seconds = requests / float(total["Requests/s"]) if requests else 0.0
        runs[(replicas, users)] = {
            "requests": requests,
            # Failed requests return in milliseconds, so only successful ones count as throughput.
            "throughput": (requests - failures) / seconds if seconds else 0.0,
            "total_rate": float(total["Requests/s"]),
            "average_ms": float(total["Average Response Time"]),
            "p95_ms": float(total["95%"]),
            "error_percent": 100 * failures / requests if requests else 0.0,
        }
    return runs


def load_resources() -> dict[tuple[int, int], dict[str, dict]]:
    """Per run and service, the busiest container: peak CPU as % of its limit, peak memory in MiB."""
    peaks = {}
    for replicas, users, path in run_files("_docker.csv"):
        services = peaks.setdefault((replicas, users), {})
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                limit = float(row["cpu_limit_cores"])
                cpu = float(row["cpu_percent"]) / limit if limit else 0.0  # 100 % = limit reached
                peak = services.setdefault(row["service"], {"cpu": 0.0, "memory": 0.0})
                peak["cpu"] = max(peak["cpu"], cpu)
                peak["memory"] = max(peak["memory"], float(row["memory_mib"]))
    return peaks


def load_spread() -> dict[tuple[int, int], dict]:
    return {(replicas, users): json.loads(path.read_text(encoding="utf-8"))
            for replicas, users, path in run_files("_spread.json")}


def save(fig, filename: str) -> None:
    GRAPHS.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(GRAPHS / filename, dpi=150)
    plt.close(fig)


def line_chart(runs: dict, key: str, ylabel: str, title: str, filename: str) -> None:
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for replicas in sorted({r for r, _ in runs}):
        points = sorted((users, run[key]) for (r, users), run in runs.items() if r == replicas)
        ax.plot(*zip(*points), marker="o", label=f"{replicas} replica(s)")
    ax.set(xlabel="Concurrent users", ylabel=ylabel, title=title)
    ax.grid(alpha=0.3)
    ax.legend()
    save(fig, filename)


def cpu_chart(resources: dict, users: int) -> None:
    counts = sorted(r for r, u in resources if u == users)
    width = 0.8 / len(counts)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for i, replicas in enumerate(counts):
        peaks = resources[(replicas, users)]
        heights = [peaks.get(service, {"cpu": 0.0})["cpu"] for service in SERVICES]
        ax.bar([x + i * width for x in range(len(SERVICES))], heights, width,
               label=f"{replicas} replica(s)")
    ax.axhline(100, color="red", linestyle="--", linewidth=1)  # the container's CPU limit
    ax.set_xticks([x + width * (len(counts) - 1) / 2 for x in range(len(SERVICES))], SERVICES)
    ax.set(ylabel="Peak CPU, % of the container's limit",
           title=f"Busiest container per service at {users} users (dashed = limit)")
    ax.legend()
    save(fig, "cpu_per_service.png")


def speedup_chart(runs: dict, users: int) -> None:
    counts = sorted(r for r, u in runs if u == users)
    base = counts[0]
    baseline = runs[(base, users)]["throughput"]
    fig, ax = plt.subplots(figsize=(6, 4.5))
    ax.plot(counts, [runs[(r, users)]["throughput"] / baseline for r in counts],
            marker="o", label="measured")
    ax.plot(counts, [r / base for r in counts], linestyle="--", label="ideal")
    ax.set(xlabel="Replicas", ylabel=f"Successful throughput compared with {base} replica(s)",
           title=f"Speed-up at {users} users")
    ax.set_xticks(counts)
    ax.grid(alpha=0.3)
    ax.legend()
    save(fig, "speedup.png")


def results_table(runs: dict) -> list[str]:
    lines = ["| Replicas | Users | Requests | Successful (req/s) | All requests (req/s) | Average (ms) | P95 (ms) | Errors (%) |",
             "|---|---|---|---|---|---|---|---|"]
    for (replicas, users), r in sorted(runs.items()):
        lines.append(f"| {replicas} | {users} | {r['requests']} | {r['throughput']:.1f} "
                     f"| {r['total_rate']:.1f} | {r['average_ms']:.0f} | {r['p95_ms']:.0f} | {r['error_percent']:.1f} |")
    return lines


def resource_table(resources: dict) -> list[str]:
    lines = ["| Replicas | Users | " + " | ".join(SERVICES) + " |",
             "|---|---|" + "---|" * len(SERVICES)]
    for (replicas, users), peaks in sorted(resources.items()):
        cells = [f"{peaks[s]['cpu']:.0f}% / {peaks[s]['memory']:.0f}" if s in peaks else "-"
                 for s in SERVICES]
        lines.append(f"| {replicas} | {users} | " + " | ".join(cells) + " |")
    return lines


def spread_table(spread: dict, users: int) -> list[str]:
    """Each replica's share of the requests, busiest first (even spread: equal shares)."""
    services = list(next(iter(spread.values())))
    lines = ["| Replicas | " + " | ".join(services) + " |", "|---|" + "---|" * len(services)]
    for (replicas, u), by_service in sorted(spread.items()):
        if u != users:
            continue
        cells = []
        for service in services:
            counts = sorted(by_service[service].values(), reverse=True)
            total = sum(counts) or 1
            cells.append("/".join(f"{100 * c / total:.0f}" for c in counts) or "-")
        lines.append(f"| {replicas} | " + " | ".join(cells) + " |")
    return lines


def bottleneck_hints(resources: dict, users: int) -> list[str]:
    lines = []
    for replicas in sorted(r for r, u in resources if u == users):
        peaks = resources[(replicas, users)]
        busiest = max(SERVICES, key=lambda s: peaks.get(s, {"cpu": 0.0})["cpu"])
        cpu = peaks.get(busiest, {"cpu": 0.0})["cpu"]
        if cpu >= NEAR_LIMIT_PERCENT:
            lines.append(f"- {replicas} replica(s): {busiest} reached {cpu:.0f}% of its CPU limit.")
        else:
            lines.append(f"- {replicas} replica(s): no service above {cpu:.0f}% of its CPU limit "
                         f"(highest: {busiest}). Check Traefik, the host CPU (Locust shares it) "
                         "and the request spread.")
    return lines


def main() -> None:
    runs = load_stats()
    if not runs:
        raise SystemExit(f"No Locust results in {RAW}")
    resources, spread = load_resources(), load_spread()
    top_users = max(users for _, users in runs)

    line_chart(runs, "throughput", "Successful requests per second", "Throughput (successful requests only)", "throughput.png")
    line_chart(runs, "p95_ms", "P95 latency (ms)", "P95 latency", "p95_latency.png")
    line_chart(runs, "error_percent", "Failed requests (%)", "Error rate", "error_rate.png")
    cpu_chart(resources, top_users)
    speedup_chart(runs, top_users)

    lines = ["# Load test results (generated by loadtest/plot.py)", "",
             "Mock LLM. Locust shares the host with Docker.", "",
             *results_table(runs), "",
             "## Peak per service: CPU as % of the container's limit / memory in MiB",
             "Busiest container of each service, highest of the 5-second samples.", "",
             *resource_table(resources), "",
             f"## Closest to its CPU limit at {top_users} users", "",
             *bottleneck_hints(resources, top_users)]
    if spread:
        lines += ["", f"## Request spread at {top_users} users (share per replica, busiest first)", "",
                  *spread_table(spread, top_users)]
    (RESULTS / "table.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
