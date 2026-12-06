"""Worker process: takes ingestion jobs off the queue and runs them.

Start with:  python -m services.ingestion.worker
"""
from rq import SimpleWorker

from common.logs import setup_logging
from services.ingestion.queueing import get_queue

# How often a worker looks for jobs whose worker died. The default is ten minutes.
MAINTENANCE_SECONDS = 60


def main() -> None:
    setup_logging("ingestion-worker")
    queue = get_queue()
    # SimpleWorker runs jobs in this process (no child per job). The scheduler is what
    # re-queues a failed job after its retry delay.
    worker = SimpleWorker([queue], connection=queue.connection,
                          maintenance_interval=MAINTENANCE_SECONDS)
    worker.work(with_scheduler=True)


if __name__ == "__main__":
    main()
