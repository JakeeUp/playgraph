import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.beta import NOT_INVITED
from app.config import settings
from app.database import engine
from app.migrations import require_current_schema
from app.demo import DemoGuard
from app.legacy_host import LegacyHostRedirect, parse_hosts
from app.memory_store import MemoryStore
from app.routers import accounts, auth, catalog, demo, explore, feed, library, news, psn, reviews, social
from app.middleware import SecurityMiddleware
from app.queue_codec import QUEUE_NAME, deserialize, serialize
from app.security_logging import configure_access_logging

configure_access_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    require_current_schema(engine)
    # One shared arq/Redis connection pool for the app's lifetime, used to
    # enqueue jobs (like the Steam sync) from request handlers. Created here
    # instead of per-request so we're not opening a new Redis connection on
    # every single API call.
    if settings.demo_mode:
        # No Redis, no worker: sessions and limits live in this one process.
        app.state.arq_pool = MemoryStore()
    else:
        app.state.arq_pool = await create_pool(
            RedisSettings.from_dsn(settings.redis_url.get_secret_value()), job_serializer=serialize,
            job_deserializer=deserialize, default_queue_name=QUEUE_NAME,
        )
    # Warm public headlines without holding startup or the first visitor behind providers.
    news_warmup = (asyncio.create_task(news.latest_sources(app.state.arq_pool))
                   if settings.environment == "production" and not settings.demo_mode else None)
    try:
        yield
    finally:
        if news_warmup is not None:
            news_warmup.cancel()
            await asyncio.gather(news_warmup, return_exceptions=True)
        await app.state.arq_pool.aclose()


STATIC_DIR = Path(__file__).parent / "static"
# The interview demo, built into the image by the Dockerfile. Absent in a
# plain checkout, where /mocktest simply does not exist.
MOCKTEST_DIR = Path(__file__).parent.parent / "mocktest"

app = FastAPI(
    title="PlayGraph",
    description="Letterboxd for video games - linked-account playtime, genre "
    "breakdowns, and reviews backed by verified play data.",
    lifespan=lifespan,
    docs_url="/docs" if settings.environment == "development" else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.environment == "development" else None,
    # Developer tooling must not persist bearer tokens in browser storage.
    swagger_ui_parameters={"persistAuthorization": False},
)


class CompressionMiddleware:
    """Gzip text responses, except under /auth/.

    Auth responses carry the CSRF token and login state, and they are small, so
    they stay uncompressed rather than give a compression side channel anything
    to measure. Fonts and images are already compressed and are skipped by type.
    """

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=6)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/auth/"):
            return await self.app(scope, receive, send)
        return await self.gzip(scope, receive, send)


# Added first so it runs innermost: the security middleware still sees and sets
# headers on the final, compressed response.
app.add_middleware(CompressionMiddleware)
app.add_middleware(DemoGuard)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(settings.app_base_url).hostname],
                   www_redirect=False)
# Outside the host check, so links to a retired hostname redirect instead of 400.
app.add_middleware(LegacyHostRedirect, hosts=parse_hosts(settings.legacy_hosts),
                   target_origin=settings.app_base_url)
app.add_middleware(SecurityMiddleware)


@app.exception_handler(StarletteHTTPException)
async def browser_login_error(request: Request, exc: StarletteHTTPException):
    if request.url.path == "/auth/steam/callback" and request.query_params.get("ui") == "1":
        if exc.status_code == 403 and exc.detail == NOT_INVITED:
            # Signed in somewhere the invite wasn't opened: offer to paste it here.
            return RedirectResponse("/auth/join", status_code=303)
        return RedirectResponse("/app?login_error=1", status_code=303)
    if request.url.path == "/auth/steam/connect/callback":
        # A browser lands here from Steam; show the account page, never raw JSON.
        return RedirectResponse("/account?steam=failed", status_code=303)
    if (exc.status_code == 404 and request.method in {"GET", "HEAD"} and "endpoint" not in request.scope
            and "text/html" in request.headers.get("accept", "")):
        # A person followed a bad link, so show a page. A 404 from a real route,
        # like a missing game, stays JSON for the app that asked.
        return FileResponse(STATIC_DIR / "404.html", status_code=404)
    return await http_exception_handler(request, exc)

app.include_router(auth.router)
app.include_router(accounts.router)
app.include_router(library.router)
app.include_router(reviews.router)
app.include_router(catalog.router)
app.include_router(feed.router)
app.include_router(news.router)
app.include_router(psn.router)
app.include_router(demo.router)
app.include_router(social.router)
app.include_router(explore.router)

app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/app", status_code=307)


@app.get("/app", include_in_schema=False)
def web_app():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/join", include_in_schema=False)
def join_shortcut():
    return RedirectResponse("/auth/join", status_code=307)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/account", include_in_schema=False)
def account_page():
    return FileResponse(STATIC_DIR / "account.html")


def mount_mocktest(target: FastAPI, directory: Path) -> bool:
    """Serve the mock-data demo at /mocktest/ when it was built.

    It is the same static build as the public demo: sample data, a stand-in
    API that answers in the browser, nothing sent to this server's API and
    nothing read from the real database. It is unlisted, not secret: nothing on
    the site links to it and search engines are told not to index it.
    """
    if not (directory / "index.html").is_file():
        return False

    @target.get("/mocktest", include_in_schema=False)
    def mocktest_root():
        return RedirectResponse("/mocktest/", status_code=308)

    target.mount("/mocktest", StaticFiles(directory=directory, html=True), name="mocktest")
    return True


mount_mocktest(app, MOCKTEST_DIR)
