import httpx
import pytest

from scripts import grafana_access as access


class FakeGrafana:
    """Answers Grafana's API from a table of (method, path) -> (status, body)."""

    def __init__(self, routes: dict):
        self.routes, self.calls = routes, []

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            self.calls.append((request.method, request.url.path))
            status, body = self.routes[(request.method, request.url.path)]
            return httpx.Response(status, json=body)
        return httpx.Client(base_url="http://grafana", transport=httpx.MockTransport(handler))


def test_viewer_is_created_when_missing_and_given_the_viewer_role():
    grafana = FakeGrafana({("GET", "/api/users/lookup"): (404, {}),
                           ("POST", "/api/admin/users"): (200, {"id": 7}),
                           ("PATCH", "/api/org/users/7"): (200, {})})
    assert access.create_viewer(grafana.client(), "secret") == "created"
    assert grafana.calls[-1] == ("PATCH", "/api/org/users/7")


def test_existing_viewer_gets_a_new_password_instead_of_a_second_user():
    grafana = FakeGrafana({("GET", "/api/users/lookup"): (200, {"id": 7}),
                           ("PUT", "/api/admin/users/7/password"): (200, {}),
                           ("PATCH", "/api/org/users/7"): (200, {})})
    assert access.create_viewer(grafana.client(), "secret") == "updated"
    assert ("POST", "/api/admin/users") not in grafana.calls


def viewer_routes(changes: dict | None = None) -> dict:
    routes = {
        ("GET", "/api/health"): (200, {"database": "ok"}),
        ("GET", "/api/user"): (200, {"login": "viewer"}),
        ("GET", "/api/user/orgs"): (200, [{"role": "Viewer"}]),
        ("GET", "/api/search"): (200, [{"title": title} for title in access.DASHBOARDS]),
        ("GET", "/api/datasources/proxy/uid/prometheus/api/v1/query"):
            (200, {"data": {"result": [{"value": [0, "42.4"]}]}}),
        ("GET", "/api/datasources/proxy/uid/loki/loki/api/v1/query"):
            (200, {"data": {"result": [{"value": [0, "9"]}]}}),
    }
    routes.update(changes or {})
    return routes


def test_every_check_passes_for_a_working_viewer(capsys):
    assert access.run_checks(FakeGrafana(viewer_routes()).client())
    assert capsys.readouterr().out.count("PASS") == len(access.CHECKS)


@pytest.mark.parametrize("route, reply", [
    (("GET", "/api/user/orgs"), (200, [{"role": "Editor"}])),
    (("GET", "/api/search"), (200, [{"title": "Overview"}])),
    (("GET", "/api/user"), (401, {})),
    (("GET", "/api/datasources/proxy/uid/prometheus/api/v1/query"),
     (200, {"data": {"result": []}})),
    (("GET", "/api/datasources/proxy/uid/loki/loki/api/v1/query"),
     (200, {"data": {"result": []}})),
])
def test_a_problem_is_reported_and_fails_the_run(route, reply, capsys):
    assert not access.run_checks(FakeGrafana(viewer_routes({route: reply})).client())
    assert "FAIL" in capsys.readouterr().out


def test_missing_dashboards_are_named():
    client = FakeGrafana(viewer_routes({("GET", "/api/search"): (200, [{"title": "Overview"}])})).client()
    ok, message = access.check_dashboards(client)
    assert not ok and "Logs" in message and "Overview" not in message


def test_an_unreachable_server_fails_instead_of_crashing(capsys):
    def refuse(request):
        raise httpx.ConnectError("no route")
    client = httpx.Client(base_url="http://grafana", transport=httpx.MockTransport(refuse))
    assert not access.run_checks(client)
    assert capsys.readouterr().out.count("FAIL") == len(access.CHECKS)
