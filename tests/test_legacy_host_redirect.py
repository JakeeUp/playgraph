from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.legacy_host import LegacyHostRedirect, parse_hosts

OLD = "playgraph-beta.fly.dev"


def make_client(base_url: str) -> TestClient:
    app = FastAPI()

    @app.get("/mocktest/")
    def mocktest():
        return {"ok": True}

    # Same order as app/main.py: the redirect wraps the host check.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["playgraph.games"])
    app.add_middleware(LegacyHostRedirect, hosts=parse_hosts(OLD), target_origin="https://playgraph.games")
    return TestClient(app, base_url=base_url)


def test_old_host_redirects_to_same_path_and_query():
    r = make_client(f"https://{OLD}").get("/mocktest/?tab=reviews", follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "https://playgraph.games/mocktest/?tab=reviews"


def test_old_host_with_port_and_capitals_still_redirects():
    r = make_client("https://PlayGraph-Beta.fly.dev:443").get("/app", follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "https://playgraph.games/app"


def test_canonical_host_is_served_normally():
    r = make_client("https://playgraph.games").get("/mocktest/")
    assert r.status_code == 200


def test_unknown_host_is_still_rejected():
    r = make_client("https://evil.example").get("/mocktest/", follow_redirects=False)
    assert r.status_code == 400


def test_double_slash_path_stays_on_canonical_host():
    r = make_client(f"https://{OLD}").get("//evil.example/x", follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"].startswith("https://playgraph.games/")


def test_parse_hosts_drops_blanks_and_ports():
    assert parse_hosts(" A.example:8080, ,b.example ") == {"a.example", "b.example"}
    assert parse_hosts("") == frozenset()
