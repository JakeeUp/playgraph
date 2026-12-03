"""Permanent redirects from retired hostnames to the canonical origin.

The beta moved from playgraph-beta.fly.dev to playgraph.games. Links to the old
host (resumes, posts, bookmarks) would otherwise hit TrustedHostMiddleware and
get "Invalid host header". This sits outside that check and answers requests for
a retired host with a 308 to the same path and query on APP_BASE_URL.

The target origin is fixed configuration, never taken from the request, so this
cannot be used as an open redirect.
"""

from starlette.datastructures import Headers
from starlette.responses import RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def parse_hosts(value: str) -> frozenset[str]:
    """Comma separated hostnames, lowercased, ports and blanks dropped."""
    return frozenset(h.strip().lower().split(":")[0] for h in value.split(",") if h.strip())


class LegacyHostRedirect:
    def __init__(self, app: ASGIApp, hosts: frozenset[str], target_origin: str) -> None:
        self.app = app
        self.hosts = hosts
        self.target = target_origin.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self.hosts:
            host = Headers(scope=scope).get("host", "").split(":")[0].lower()
            if host in self.hosts:
                raw = scope.get("raw_path") or scope["path"].encode()
                path = raw.decode("latin-1")
                if not path.startswith("/"):
                    path = "/" + path
                query = scope.get("query_string", b"").decode("latin-1")
                url = self.target + path + (f"?{query}" if query else "")
                await RedirectResponse(url, status_code=308)(scope, receive, send)
                return
        await self.app(scope, receive, send)
