"""Create the read-only Grafana login for the grader, and check a Grafana address as that user.

  python -m scripts.grafana_access create-viewer [--url http://127.0.0.1:3000]
  python -m scripts.grafana_access check --url https://<name>.trycloudflare.com

create-viewer asks for the admin password (or reads GRAFANA_ADMIN_PASSWORD), then makes a user
called "viewer" with the Viewer role. Run it again to reset that user's password. The viewer
password comes from GRAFANA_VIEWER_PASSWORD, or is generated and printed once.
check logs in as the viewer, so run it against the public address, not only the local one.
"""
import argparse
import getpass
import os
import secrets
import sys

import httpx

LOCAL_URL = "http://127.0.0.1:3000"
VIEWER = "viewer"
DASHBOARDS = ("Overview", "Pipeline stages and LLM cost", "Resources and Qdrant", "Logs")
QUESTIONS_LAST_HOUR = 'sum(increase(http_requests_total{service="gateway",route="/query"}[1h]))'
GATEWAY_LOGS_LAST_HOUR = 'count_over_time({service="gateway"}[1h])'


# ---- creating the viewer (talks to Grafana as admin) ----

def find_user(client: httpx.Client, login: str) -> dict | None:
    reply = client.get("/api/users/lookup", params={"loginOrEmail": login})
    if reply.status_code == 404:
        return None
    reply.raise_for_status()
    return reply.json()


def create_viewer(client: httpx.Client, password: str) -> str:
    """Make the viewer, or reset its password if it exists. Returns "created" or "updated"."""
    user = find_user(client, VIEWER)
    if user is None:
        body = {"name": "Grader", "login": VIEWER, "email": "viewer@example.invalid",
                "password": password}
        reply = client.post("/api/admin/users", json=body)
        reply.raise_for_status()
        user_id, outcome = reply.json()["id"], "created"
    else:
        user_id, outcome = user["id"], "updated"
        client.put(f"/api/admin/users/{user_id}/password",
                   json={"password": password}).raise_for_status()
    # New users get the organisation's default role. Make the role explicit.
    client.patch(f"/api/org/users/{user_id}", json={"role": "Viewer"}).raise_for_status()
    return outcome


# ---- checking the address (talks to Grafana as the viewer) ----

def check_health(client: httpx.Client) -> tuple[bool, str]:
    reply = client.get("/api/health")
    return reply.is_success, f"Grafana answers (HTTP {reply.status_code})"


def check_login(client: httpx.Client) -> tuple[bool, str]:
    reply = client.get("/api/user")
    ok = reply.is_success and reply.json().get("login") == VIEWER
    return ok, f"logged in as {VIEWER}" if ok else f"login failed (HTTP {reply.status_code})"


def check_read_only(client: httpx.Client) -> tuple[bool, str]:
    reply = client.get("/api/user/orgs")
    roles = {org["role"] for org in reply.json()} if reply.is_success else set()
    return roles == {"Viewer"}, f"organisation role: {', '.join(sorted(roles)) or 'unknown'}"


def check_dashboards(client: httpx.Client) -> tuple[bool, str]:
    reply = client.get("/api/search", params={"type": "dash-db"})
    found = {item["title"] for item in reply.json()} if reply.is_success else set()
    missing = [title for title in DASHBOARDS if title not in found]
    return not missing, ("all four dashboards are visible" if not missing
                         else f"missing dashboards: {', '.join(missing)}")


def query_result(client: httpx.Client, datasource: str, path: str, query: str) -> list[dict]:
    """The result list of an instant query sent through Grafana's datasource proxy."""
    reply = client.get(f"/api/datasources/proxy/uid/{datasource}{path}", params={"query": query})
    reply.raise_for_status()
    return reply.json()["data"]["result"]


def check_metrics(client: httpx.Client) -> tuple[bool, str]:
    result = query_result(client, "prometheus", "/api/v1/query", QUESTIONS_LAST_HOUR)
    questions = float(result[0]["value"][1]) if result else 0.0
    return questions > 0, (f"Prometheus: {questions:.0f} questions in the last hour" if questions
                           else "Prometheus has no questions from the last hour: send a few first")


def check_logs(client: httpx.Client) -> tuple[bool, str]:
    result = query_result(client, "loki", "/loki/api/v1/query", GATEWAY_LOGS_LAST_HOUR)
    return bool(result), ("Loki holds gateway logs from the last hour" if result
                          else "Loki has no gateway logs from the last hour: send a few questions first")


CHECKS = (check_health, check_login, check_read_only, check_dashboards, check_metrics, check_logs)


def run_checks(client: httpx.Client) -> bool:
    """Run every check, print one line each, and return True if all passed."""
    passed = True
    for check in CHECKS:
        try:
            ok, message = check(client)
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            ok, message = False, f"{check.__name__} could not finish: {exc!r}"
        print(f"{'PASS' if ok else 'FAIL'}  {message}")
        passed = passed and ok
    return passed


# ---- command line ----

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["create-viewer", "check"])
    parser.add_argument("--url", help=f"Grafana address (create-viewer defaults to {LOCAL_URL})")
    args = parser.parse_args(argv)

    if args.command == "create-viewer":
        admin_password = (os.environ.get("GRAFANA_ADMIN_PASSWORD")
                          or getpass.getpass("Grafana admin password: "))
        password = os.environ.get("GRAFANA_VIEWER_PASSWORD") or secrets.token_urlsafe(12)
        with httpx.Client(base_url=args.url or LOCAL_URL, auth=("admin", admin_password),
                          timeout=30) as client:
            outcome = create_viewer(client, password)
        print(f"Viewer {outcome}. Login: {VIEWER} / {password}")
        return 0

    if not args.url:
        parser.error("check needs --url")
    password = os.environ.get("GRAFANA_VIEWER_PASSWORD") or getpass.getpass("Viewer password: ")
    with httpx.Client(base_url=args.url.rstrip("/"), auth=(VIEWER, password), timeout=30) as client:
        return 0 if run_checks(client) else 1


if __name__ == "__main__":
    sys.exit(main())
