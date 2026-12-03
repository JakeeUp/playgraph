"""Logs don't need login assertions, invite credentials or query parameters."""

import logging
from urllib.parse import unquote


def log_path(target: str) -> str:
    path = target.split("?", 1)[0]
    decoded = unquote(path)
    if decoded.startswith("/auth/invite/") and decoded != "/auth/invite/redeem":
        return "/auth/invite/[redacted]"
    return path


class OmitQueryString(logging.Filter):
    def filter(self, record):
        # Uvicorn's access record is (client, method, target, version, status).
        if isinstance(record.args, tuple) and len(record.args) == 5 and isinstance(record.args[2], str):
            args = list(record.args)
            args[2] = log_path(args[2])
            record.args = tuple(args)
        return True


def configure_access_logging():
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, OmitQueryString) for item in logger.filters):
        logger.addFilter(OmitQueryString())
