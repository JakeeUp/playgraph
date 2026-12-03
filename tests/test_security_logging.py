import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware import SecurityMiddleware
from app.security_logging import OmitQueryString, log_path
from tests.security_helpers import MemoryRedis


def test_access_logs_omit_callback_assertions():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("localhost", "GET", "/auth/steam/callback?state=private", "1.1", 200), None)
    assert OmitQueryString().filter(record)
    assert "private" not in record.getMessage()
    assert "/auth/steam/callback" in record.getMessage()


@pytest.mark.parametrize("target", [
    "/auth/invite/credential",
    "/auth/invite/credential?state=assertion",
    "/auth%2Finvite%2Fcredential",
])
def test_access_logs_omit_invite_credentials(target):
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("localhost", "GET", target, "1.1", 200), None)
    assert OmitQueryString().filter(record)
    assert "credential" not in record.getMessage()
    assert "/auth/invite/[redacted]" in record.getMessage()


def test_redemption_queries_are_private_and_regular_paths_stay_useful():
    assert log_path("/auth/invite/redeem?link=credential") == "/auth/invite/redeem"
    assert log_path("/games/42?search=private") == "/games/42"
    assert log_path("/assets/social-preview.png") == "/assets/social-preview.png"


def test_error_logs_omit_invite_credentials(caplog):
    app = FastAPI()
    app.state.arq_pool = MemoryRedis()
    app.add_middleware(SecurityMiddleware)

    @app.get("/auth/invite/{token}")
    def broken(token: str):
        raise RuntimeError("unavailable")

    client = TestClient(app, base_url="http://localhost:8000")
    with caplog.at_level(logging.ERROR, logger="playgraph.security"):
        assert client.get("/auth/invite/credential").status_code == 500
    assert "credential" not in caplog.text
    assert "path=/auth/invite/[redacted]" in caplog.text
