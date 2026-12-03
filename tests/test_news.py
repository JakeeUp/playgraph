import asyncio
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import BackgroundTasks, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import settings
from app.routers import news as news_router
from app.services import news, steam_news
from app.models import Game, PlaytimeSnapshot, Review, User
from tests.security_helpers import MemoryRedis


def iso(seconds_ago: float) -> str:
    return datetime.fromtimestamp(time.time() - seconds_ago, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(autouse=True)
def fresh_news(monkeypatch):
    """Each test starts with nothing saved."""
    news_router._memory.clear()
    monkeypatch.setattr(news_router, "_locks", {name: asyncio.Lock() for name in news_router.REFRESH})
    yield
    news_router._memory.clear()


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(news_router, "SessionLocal", lambda: db)
    app = FastAPI()
    app.include_router(news_router.router)
    return TestClient(app)


@pytest.fixture
def upstream(monkeypatch):
    """Answer APITube requests from a handler and record what was sent."""
    sent, reply = [], {"status": 200, "json": {"results": []}}
    real_client = httpx.Client

    def handle(request):
        sent.append(request)
        return httpx.Response(reply["status"], json=reply["json"])

    monkeypatch.setattr(news.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs))
    monkeypatch.setattr(settings, "apitube_api_key", SecretStr("apitube-test-key"))
    return sent, reply


@pytest.fixture
def steam(monkeypatch):
    """Answer Steam news requests per appid; public review games are fixed."""
    sent, posts, status = [], {}, {"code": 200}
    real_client = httpx.AsyncClient

    def handle(request):
        sent.append(request)
        appid = int(request.url.params["appid"])
        return httpx.Response(status["code"], json={"appnews": {"appid": appid, "newsitems": posts.get(appid, [])}})

    monkeypatch.setattr(steam_news.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs))
    monkeypatch.setattr(news_router, "_public_games", lambda limit: [(730, "Counter-Strike 2"), (39210, "FINAL FANTASY XIV Online")])
    monkeypatch.setattr(news_router, "STARTER_GAMES", ())
    return sent, posts, status


def test_empty_community_still_gets_real_starter_headlines(client, steam, monkeypatch):
    sent, posts, _ = steam
    monkeypatch.setattr(settings, "apitube_api_key", SecretStr(""))
    monkeypatch.setattr(news_router, "_public_games", lambda limit: [])
    monkeypatch.setattr(news_router, "STARTER_GAMES", ((730, "Counter-Strike 2"),))
    posts[730] = [post("Real developer announcement")]
    body = client.get("/news").json()
    assert body["items"][0]["title"] == "Real developer announcement"
    assert len(sent) == 1


def test_starter_news_deduplicates_public_games_and_bounds_requests(client, steam, monkeypatch):
    sent, _, _ = steam
    monkeypatch.setattr(settings, "apitube_api_key", SecretStr(""))
    monkeypatch.setattr(news_router, "STARTER_GAMES", ((730, "Duplicate"), (620, "Portal 2")))
    monkeypatch.setattr(news_router, "STEAM_GAMES", 2)
    assert client.get("/news").status_code == 200
    assert sorted(int(request.url.params["appid"]) for request in sent) == [730, 39210]


def post(title, seconds_ago=3600, contents="", url=None):
    return {"title": title, "url": url or f"https://steamstore-a.akamaihd.net/news/externalpost/steam_community_announcements/{abs(hash(title))}",
            "date": int(time.time() - seconds_ago), "contents": contents, "feed_type": 1}


def test_without_an_apitube_key_only_steam_is_asked(client, upstream, steam, monkeypatch):
    sent, _ = upstream
    steam_sent, posts, _ = steam
    monkeypatch.setattr(settings, "apitube_api_key", SecretStr(""))
    posts[730] = [post("Counter-Strike 2 Update")]
    body = client.get("/news").json()
    assert [item["title"] for item in body["items"]] == ["Counter-Strike 2 Update"]
    assert sent == [] and len(steam_sent) == 2
    assert steam_sent[0].url.params["feeds"] == "steam_community_announcements"


def test_key_travels_only_in_the_header_and_sources_are_gaming_outlets(client, upstream, steam):
    sent, _ = upstream
    client.get("/news")
    request = sent[0]
    assert request.headers["X-API-Key"] == "apitube-test-key"
    assert "apitube-test-key" not in str(request.url)
    assert request.url.params["source.domain"] == "pcgamer.com,eurogamer.net,rockpapershotgun.com"
    assert request.url.params["sort.by"] == "published_at"
    assert request.url.params["per_page"] == "10"


def test_only_https_links_survive_and_titles_are_deduplicated(client, upstream, steam):
    _, reply = upstream
    reply["json"] = {"results": [
        {"href": "https://www.pcgamer.com/a", "title": "Big  reveal", "description": "(Image credit: Valve) " + "x" * 400,
         "published_at": iso(60), "source": {"domain": "pcgamer.com"}},
        {"href": "https://www.eurogamer.net/b", "title": "big reveal", "published_at": iso(60), "source": {"domain": "eurogamer.net"}},
        {"href": "javascript:alert(1)", "title": "Script link", "published_at": iso(60)},
        {"href": "http://pcgamer.com/c", "title": "Plain http", "published_at": iso(60)},
        {"href": "https://pcgamer.com/d", "title": "", "published_at": iso(60)},
        "not an article",
    ]}
    items = client.get("/news").json()["items"]
    assert [item["url"] for item in items] == ["https://www.pcgamer.com/a"]
    assert items[0]["title"] == "Big reveal"
    assert items[0]["source"] == "pcgamer.com"
    assert items[0]["summary"].startswith("xxx")  # the photo caption is dropped
    assert len(items[0]["summary"]) == 280 and items[0]["summary"].endswith("…")


def test_images_are_kept_only_from_the_outlets_image_hosts(client, upstream, steam):
    _, reply = upstream
    reply["json"] = {"results": [
        {"href": f"https://pcgamer.com/{name}", "title": name, "image": image, "published_at": iso(index)}
        for index, (name, image) in enumerate([
            ("A", "https://cdn.mos.cms.futurecdn.net/a.jpg"),
            ("B", "https://assetsio.gnwcdn.com/b.jpg"),
            ("C", "https://tracker.example.com/pixel.gif"),
            ("D", "http://cdn.mos.cms.futurecdn.net/d.jpg"),
            ("E", "https://evilfuturecdn.net/e.jpg"),
            ("F", None)])]}
    images = [item["image"] for item in client.get("/news").json()["items"]]
    assert images == ["https://cdn.mos.cms.futurecdn.net/a.jpg", "https://assetsio.gnwcdn.com/b.jpg",
                      None, None, None, None]


def test_steam_posts_become_plain_text_with_a_rebuilt_image(client, upstream, steam):
    _, posts, _ = steam
    posts[39210] = [post("Fall Guys event", contents=(
        "[p]\\[ MISC ] Join &amp; play[/p][img src=\"{STEAM_CLAN_IMAGE}/4459756/7a47abc.jpg\"][/img]"
        "<script>x</script>[url=https://evil.example]link[/url]"))]
    posts[730] = [post("No image", url="http://insecure.example/post"), post("Kept, no image", contents="[b]Patch[/b]")]
    items = client.get("/news").json()["items"]
    by_title = {item["title"]: item for item in items}
    assert set(by_title) == {"Fall Guys event", "Kept, no image"}
    fall = by_title["Fall Guys event"]
    assert fall["image"] == "https://clan.fastly.steamstatic.com/images/4459756/7a47abc.jpg"
    assert fall["summary"] == "[ MISC ] Join & play x link"
    assert fall["source"] == "FINAL FANTASY XIV Online" and fall["appid"] == 39210
    assert by_title["Kept, no image"]["image"] is None


def test_sources_merge_newest_first_old_news_is_dropped_and_pages_follow(client, upstream, steam, monkeypatch):
    _, reply = upstream
    _, posts, _ = steam
    monkeypatch.setattr(news_router, "PAGE", 2)
    reply["json"] = {"results": [
        {"href": "https://pcgamer.com/new", "title": "Outlet new", "published_at": iso(100)},
        {"href": "https://pcgamer.com/old", "title": "Outlet from July", "published_at": iso(news_router.MAX_AGE + 60)}]}
    posts[730] = [post("Steam newest", seconds_ago=10), post("Steam older", seconds_ago=5000)]
    first = client.get("/news").json()
    assert [item["title"] for item in first["items"]] == ["Steam newest", "Outlet new"]
    assert first["next"] == 2
    second = client.get("/news", params={"offset": 2}).json()
    assert [item["title"] for item in second["items"]] == ["Steam older"]
    assert second["next"] is None


def test_each_source_is_fetched_once_per_refresh_window(client, upstream, steam, monkeypatch):
    sent, _ = upstream
    steam_sent, _, _ = steam
    clock = [time.time()]
    monkeypatch.setattr(news_router.time, "time", lambda: clock[0])
    for _ in range(5):
        assert client.get("/news").status_code == 200
    assert len(sent) == 1 and len(steam_sent) == 2
    clock[0] += news_router.REFRESH["steam"]
    client.get("/news")
    assert len(sent) == 1 and len(steam_sent) == 4
    clock[0] += news_router.REFRESH["apitube"]
    client.get("/news")
    assert len(sent) == 2


def test_news_selection_uses_only_public_reviews_not_private_library_stats(db, monkeypatch):
    db.add_all([User(id=1, display_name="Public"), User(id=2, display_name="Private", profile_visibility="private"),
        User(id=3, display_name="Followers", profile_visibility="followers"),
        Game(id=1, name="Only privately owned", steam_appid=10),
        Game(id=2, name="Reviewed in public", steam_appid=20),
        Game(id=3, name="Private review", steam_appid=30),
        Game(id=4, name="Followers review", steam_appid=40),
        Game(id=5, name="Software", steam_appid=431960), Game(id=6, name="Non-Steam")])
    db.flush()
    db.add_all([PlaytimeSnapshot(user_id=1, game_id=1, playtime_minutes=999999),
        PlaytimeSnapshot(user_id=2, game_id=1, playtime_minutes=999999),
        Review(user_id=1, game_id=2, rating=4), Review(user_id=2, game_id=3, rating=4),
        Review(user_id=3, game_id=4, rating=4), Review(user_id=1, game_id=5, rating=4),
        Review(user_id=1, game_id=6, rating=4)])
    db.commit()
    monkeypatch.setattr(news_router, 'SessionLocal', lambda: db)
    assert news_router._public_games(30) == [(20, 'Reviewed in public')]
    db.get(User, 1).profile_visibility = 'private'
    db.commit()
    assert news_router._public_games(30) == []


def test_public_news_order_and_limit_are_review_based(db, monkeypatch):
    db.add(User(id=1, display_name="Public"))
    db.add_all([Game(id=1, name='First', steam_appid=10), Game(id=2, name='Second', steam_appid=20)])
    db.flush()
    db.add_all([Review(user_id=1, game_id=1, rating=4, created_at=datetime(2026, 1, 1, tzinfo=UTC)),
        Review(user_id=1, game_id=2, rating=4, created_at=datetime(2026, 2, 1, tzinfo=UTC))])
    db.commit()
    monkeypatch.setattr(news_router, 'SessionLocal', lambda: db)
    assert news_router._public_games(1) == [(20, 'Second')]


def test_news_retires_cached_private_library_selection():
    store = MemoryRedis()
    old_key = f'{news_router.PREFIX}:news:steam'
    asyncio.run(store.set(old_key, json.dumps({'items': [{'title': 'Old private selection'}], 'fetched_at': time.time()})))
    async def public_news():
        return []
    assert asyncio.run(news_router._latest(store, 'steam', public_news)) == []


def test_a_failed_refresh_serves_old_headlines_and_waits_before_retrying(client, upstream, steam, monkeypatch):
    sent, reply = upstream
    clock = [time.time()]
    monkeypatch.setattr(news_router.time, "time", lambda: clock[0])
    reply["json"] = {"results": [{"href": "https://pcgamer.com/a", "title": "Kept", "published_at": iso(60)}]}
    client.get("/news")

    clock[0] += news_router.REFRESH["apitube"]
    reply["status"] = 429
    for _ in range(3):
        response = client.get("/news")
        assert response.status_code == 200
        assert [item["title"] for item in response.json()["items"]] == ["Kept"]
    assert len(sent) == 2  # one failed attempt, then the cooldown holds

    clock[0] += news_router.RETRY
    client.get("/news")
    assert len(sent) == 3


def test_one_steam_game_failing_keeps_the_others(client, upstream, steam, monkeypatch):
    _, posts, _ = steam
    posts[39210] = [post("Still here")]
    real_parse = steam_news.parse

    def parse(payload, appid, name):
        if appid == 730:
            raise ValueError("bad payload")
        return real_parse(payload, appid, name)
    monkeypatch.setattr(steam_news, "parse", parse)
    assert [item["title"] for item in client.get("/news").json()["items"]] == ["Still here"]


def test_everything_failing_with_nothing_saved_is_a_plain_502_that_waits(client, upstream, steam):
    sent, reply = upstream
    steam_sent, _, status = steam
    reply["status"], status["code"] = 401, 500
    response = client.get("/news")
    assert response.status_code == 502
    assert "apitube-test-key" not in response.text
    assert client.get("/news").status_code == 502
    assert len(sent) == 1 and len(steam_sent) == 2


def test_saved_headlines_do_not_wait_for_a_refresh_or_its_lock():
    async def run():
        key = f"{news_router.PREFIX}:news:steam:public-curated-v2"
        news_router._memory[key] = {"items": [{"title": "Saved"}],
                                   "fetched_at": time.time() - news_router.REFRESH["steam"] - 1}
        started, release = asyncio.Event(), asyncio.Event()

        async def refresh():
            started.set()
            await release.wait()
            return [{"title": "Updated"}]

        background = BackgroundTasks()
        assert await asyncio.wait_for(news_router._latest(None, "steam", refresh, background), 1) == [{"title": "Saved"}]
        assert not started.is_set()
        task = asyncio.create_task(background())
        try:
            await asyncio.wait_for(started.wait(), 1)
            another = BackgroundTasks()
            assert await asyncio.wait_for(news_router._latest(None, "steam", refresh, another), 1) == [{"title": "Saved"}]
            assert another.tasks == []
        finally:
            release.set()
            await task
        assert await news_router._latest(None, "steam", refresh) == [{"title": "Updated"}]

    asyncio.run(run())


def test_one_cold_source_does_not_delay_another_sources_saved_headlines(monkeypatch):
    monkeypatch.setattr(news, "configured", lambda: True)

    async def run():
        key = f"{news_router.PREFIX}:news:steam:public-curated-v2"
        news_router._memory[key] = {"items": [{"title": "Saved"}], "fetched_at": time.time()}
        refresh = AsyncMock(return_value=[{"title": "Outlet"}])
        monkeypatch.setattr(news_router, "_apitube", refresh)
        background = BackgroundTasks()
        results = await asyncio.wait_for(news_router.latest_sources(None, background), 1)
        assert results == [[{"title": "Saved"}], None]
        refresh.assert_not_awaited()
        await background()
        assert await news_router.latest_sources(None) == [[{"title": "Saved"}], [{"title": "Outlet"}]]
        refresh.assert_awaited_once()

    asyncio.run(run())


def test_concurrent_saved_responses_coalesce_their_background_refreshes():
    async def run():
        key = f"{news_router.PREFIX}:news:steam:public-curated-v2"
        news_router._memory[key] = {"items": [], "fetched_at": time.time() - news_router.REFRESH["steam"] - 1}
        refresh = AsyncMock(return_value=[{"title": "New"}])
        backgrounds = [BackgroundTasks() for _ in range(5)]
        assert await asyncio.gather(*(news_router._latest(None, "steam", refresh, task) for task in backgrounds)) == [[], [], [], [], []]
        await asyncio.gather(*(task() for task in backgrounds))
        refresh.assert_awaited_once()
        assert not news_router._locks["steam"].locked()

    asyncio.run(run())


def test_background_refresh_never_extends_the_saved_copy_retention(monkeypatch):
    monkeypatch.setattr(news, "configured", lambda: False)

    async def run():
        key = f"{news_router.PREFIX}:news:steam:public-curated-v2"
        news_router._memory[key] = {"items": [{"title": "Expired"}], "fetched_at": time.time() - news_router.KEEP - 1}
        monkeypatch.setattr(news_router, "_steam", AsyncMock(side_effect=TimeoutError))
        assert await news_router.latest_sources(None, BackgroundTasks()) == [None]
        assert "failed_at" in news_router._memory[key]

    asyncio.run(run())


def test_cached_news_still_filters_later_moderation_decisions(client, steam, db, monkeypatch):
    monkeypatch.setattr(news, "configured", lambda: False)
    db.add(Game(id=1, name="Hidden", steam_appid=730, excluded=True))
    db.commit()
    key = f"{news_router.PREFIX}:news:steam:public-curated-v2"
    news_router._memory[key] = {"items": [{"title": "Now hidden", "appid": 730, "published_at": iso(60)}],
                               "fetched_at": time.time()}
    assert client.get("/news").json()["items"] == []


@pytest.mark.parametrize("environment,demo,warm", [("production", False, True), ("production", True, False), ("development", False, False)])
def test_news_warms_without_blocking_startup_and_stops_before_the_pool_closes(monkeypatch, environment, demo, warm):
    import app.main as main

    async def run():
        started, cancelled = asyncio.Event(), asyncio.Event()
        pool = SimpleNamespace(aclose=AsyncMock())
        target = SimpleNamespace(state=SimpleNamespace())

        async def refresh(store):
            assert store is pool
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                pool.aclose.assert_not_awaited()
                cancelled.set()

        monkeypatch.setattr(settings, "environment", environment)
        monkeypatch.setattr(settings, "demo_mode", demo)
        monkeypatch.setattr(main, "require_current_schema", lambda engine: None)
        monkeypatch.setattr(main, "create_pool", AsyncMock(return_value=pool))
        monkeypatch.setattr(main, "MemoryStore", lambda: pool)
        monkeypatch.setattr(news_router, "latest_sources", refresh)
        async with main.lifespan(target):
            if warm:
                await asyncio.wait_for(started.wait(), 1)
            else:
                await asyncio.sleep(0)
            assert started.is_set() is warm
            pool.aclose.assert_not_awaited()
        assert cancelled.is_set() is warm
        pool.aclose.assert_awaited_once()

    asyncio.run(run())
