"""FastAPI app factory and service-to-service calls."""
import time
import uuid

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from common.logs import log, request_id_var, setup_logging

REQUEST_ID_HEADER = "X-Request-ID"

REQUESTS = Counter("http_requests_total", "HTTP requests handled",
                   ["service", "route", "method", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency in seconds",
                    ["service", "route"])
STAGE_SECONDS = Histogram("stage_duration_seconds", "Time spent in each pipeline stage",
                          ["stage"])
SERVICE_NAME = ""


def elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


async def track_request(request: Request, call_next):
    """Give every request an ID and log how long it took."""
    request_id = request.headers.get(REQUEST_ID_HEADER, "")[:64] or uuid.uuid4().hex
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
    finally:
        elapsed = time.perf_counter() - started
        # Use the route template (e.g. /query), not the raw path, so labels stay bounded.
        route_obj = request.scope.get("route")
        route = getattr(route_obj, "path", "unmatched")
        if route not in ("/health", "/metrics"):
            REQUESTS.labels(SERVICE_NAME, route, request.method, str(status)).inc()
            LATENCY.labels(SERVICE_NAME, route).observe(elapsed)
            log("request", path=request.url.path, status=status,
                duration_ms=round(elapsed * 1000, 1))
        request_id_var.reset(token)


def healthy() -> dict:
    return {"status": "ok"}


def create_app(service: str, lifespan=None, health=healthy) -> FastAPI:
    global SERVICE_NAME
    SERVICE_NAME = service
    setup_logging(service)
    app = FastAPI(title=service, lifespan=lifespan)
    app.middleware("http")(track_request)
    app.get("/health")(health)

    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


def error_detail(response: httpx.Response) -> str:
    try:
        return str(response.json()["detail"])
    except (ValueError, KeyError, TypeError):
        return response.text[:200]


RETRY_BACKOFF_SECONDS = 0.5


def call_service(client: httpx.Client, method: str, url: str, *,
                 retries: int = 0, **kwargs) -> dict:
    """Call another service, forwarding the request ID.

    `retries` extra attempts are made after a timeout or connection error, with a
    short backoff. Only pass retries > 0 for calls that are safe to repeat.
    """
    headers = {REQUEST_ID_HEADER: request_id_var.get()}
    for attempt in range(retries + 1):
        last = attempt == retries
        try:
            response = client.request(method, url, headers=headers, **kwargs)
            break
        except httpx.TimeoutException as exc:
            if last:
                raise HTTPException(504, f"Timeout calling {url}") from exc
        except httpx.HTTPError as exc:
            if last:
                raise HTTPException(503, f"Cannot reach {url}") from exc
        time.sleep(RETRY_BACKOFF_SECONDS * 2 ** attempt)
    if response.is_error:
        raise HTTPException(response.status_code, error_detail(response))
    return response.json()


def post_service(client: httpx.Client, url: str, **kwargs) -> dict:
    return call_service(client, "POST", url, **kwargs)


def get_service(client: httpx.Client, url: str, **kwargs) -> dict:
    return call_service(client, "GET", url, **kwargs)
