"""Worker process: takes ingestion jobs off the queue and runs them.

Start with:  python -m services.ingestion.worker
"""
from prometheus_client import start_http_server
from rq import SimpleWorker

from common.logs import setup_logging
from services.ingestion.queueing import get_queue

# How often a worker looks for jobs whose worker died. The default is ten minutes.
MAINTENANCE_SECONDS = 60
# Workers serve no API, so their metrics get a separate port for Prometheus to scrape.
METRICS_PORT = 9100


def main() -> None:
    setup_logging("ingestion-worker")
    start_http_server(METRICS_PORT)
    queue = get_queue()
    # SimpleWorker runs jobs in this process (no child per job). The scheduler is what
    # re-queues a failed job after its retry delay.
    worker = SimpleWorker([queue], connection=queue.connection,
                          maintenance_interval=MAINTENANCE_SECONDS)
    worker.work(with_scheduler=True)


if __name__ == "__main__":
    main()
