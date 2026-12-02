"""Quarantine does not erase history or treat a text match as proof of intent."""
import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import insert

from app.catalog_moderation import decide, invalidate_discovery, scan_batch
from app.catalog_policy import VERSION, classify
from app.database import get_db
from app.models import Comment, Favorite, Game, GameExternalId, GameStatus, PlaytimeSnapshot, Review, User
from app.routers import catalog, explore, feed, library, news, reviews, social
from app.services import igdb
from app.trending import TRENDING_KEY, compute_trending, load_trending
from tests.security_helpers import MemoryRedis, auth_headers


@pytest.mark.parametrize("text,reason", [
    ("A hentai puzzle", "adult_context"), ("ＰＯＲＮ adventure", "adult_context"),
    ("Sexually explicit scenes", "adult_context"), ("A rape simulator", "sexual_violence"),
    ("Non-consensual sex", "sexual_violence"), ("Sexual assault", "sexual_violence"),
    ("Promotes white supremacy", "hate_context"), ("A neo-Nazi fantasy", "hate_context"),
    ("Racist propaganda", "hate_context"), ("Fight Nazis in occupied Europe", "hate_context"),
    ("A critical story about racism", "hate_context"),
])
def test_context_matches_are_review_candidates_not_automatic_guilty_verdicts(text, reason):
    assert classify("Synthetic game", text) == ("review", reason)


@pytest.mark.parametrize("text", ["Grape escape", "Scraper racing", "Race across Europe", "Anime romance",
                                        "LGBTQ relationships", "Mature horror with nudity", "An anti-war adventure"])
def test_neutral_subjects_and_substrings_are_not_adult_or_hate_labels(text):
    assert classify(text, None) == ("clear", None)


@pytest.mark.parametrize("slug", sorted(igdb.EXCLUDED_KEYWORD_SLUGS))
def test_explicit_provider_labels_are_hidden(slug):
    raw = {"id": 10, "name": "Synthetic", "keywords": [{"slug": slug}]}
    assert igdb.normalize_game(raw)["excluded"] is True


def test_policy_records_reason_and_keeps_operator_allow_through_updates(db):
    game = Game(name="Synthetic historical game", summary="Fight Nazis.")
    db.add(game)
    db.commit()
    assert game.excluded and game.moderation_status == "review"
    decide(db, game.id, "allow", "Depicts opposition to Nazi ideology, not promotion.")
    db.commit()
    game.summary = "Fight Nazis in a critical historical narrative."
    db.commit()
    assert not game.excluded and game.moderation_status == "allowed"
    assert game.moderation_reason == "hate_context"
    assert game.moderation_reviewed_at is not None
    assert "opposition" in game.moderation_note
    decide(db, game.id, "reset", "Recheck the changed edition.")
    db.commit()
    assert game.excluded and game.moderation_status == "review"


def test_operator_hide_and_provider_restrictions_survive_metadata_refresh(db):
    from app.igdb_catalog import apply_metadata
    game = Game(name="Synthetic safe game")
    db.add(game)
    db.commit()
    decide(db, game.id, "hide", "Confirmed promotion after reviewing the content.")
    db.commit()
    apply_metadata(db, game, igdb.normalize_game({"id": 10, "name": "Synthetic", "summary": "A harmless description."}))
    db.commit()
    assert game.excluded and game.moderation_override == "hide"
    decide(db, game.id, "reset", "Return to automated policy.")
    db.commit()
    apply_metadata(db, game, igdb.normalize_game({"id": 10, "name": "Synthetic", "themes": [42]}))
    db.commit()
    assert game.excluded and game.moderation_reason == "igdb_restricted"
    decide(db, game.id, "allow", "Provider label was reviewed and is incorrect.")
    db.commit()
    apply_metadata(db, game, igdb.normalize_game({"id": 10, "name": "Synthetic", "themes": [42]}))
    db.commit()
    assert not game.excluded and game.moderation_source == "igdb_restricted"


@pytest.mark.parametrize("decision,reason", [("bad", "reason"), ("allow", " "), ("hide", "x" * 1001)])
def test_invalid_decisions_do_not_mutate(db, decision, reason):
    game = Game(name="Safe")
    db.add(game)
    db.commit()
    with pytest.raises(ValueError):
        decide(db, game.id, decision, reason)
    assert not game.excluded and game.moderation_override is None


def test_audit_is_bounded_dry_by_default_and_resumes_without_deleting_history(db):
    # Core inserts stand in for existing rows which have not run the new write hook.
    db.execute(insert(Game.__table__), [{"id": n, "name": "Synthetic", "summary": "Fight Nazis.",
                                       "policy_version": 0} for n in range(1, 1001)])
    db.commit()
    first = scan_batch(db, limit=100)
    db.commit()
    assert first["review"] == 100 and first["more"]
    assert db.query(Game).filter(Game.policy_version == 0).count() == 1000
    assert not db.get(Game, 1).excluded
    applied = scan_batch(db, limit=100, apply=True)
    db.commit()
    assert applied["scanned"] == 100
    assert db.query(Game).filter(Game.policy_version == VERSION).count() == 100
    assert scan_batch(db, limit=100, apply=True)["scanned"] == 100
    db.commit()
    assert db.query(Game).filter(Game.policy_version == VERSION).count() == 200
    assert db.query(Game).count() == 1000


@pytest.fixture
def api(db):
    db.add_all([User(id=1, display_name="Owner"), User(id=2, display_name="Visitor"),
                Game(id=1, name="Synthetic suspect", summary="A story about racism.", steam_appid=10),
                Game(id=2, name="Synthetic safe", steam_appid=20)])
    db.flush()
    db.add_all([Review(id=11, user_id=1, game_id=1, rating=4, body="Preserve this review"),
                Review(id=12, user_id=1, game_id=2, rating=4, body="Safe review"),
                Comment(id=21, review_id=11, user_id=2, body="Preserve this comment"),
                Favorite(user_id=1, game_id=1, position=1), GameStatus(user_id=1, game_id=1, status="playing"),
                PlaytimeSnapshot(user_id=1, game_id=1, playtime_minutes=120)])
    db.commit()
    app = FastAPI()
    for router in (catalog.router, reviews.router, feed.router, social.router, explore.router, library.router):
        app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    store = MemoryRedis()
    app.state.arq_pool = store
    with TestClient(app, base_url="http://localhost:8000") as client:
        client.store = store
        yield client


def test_quarantined_games_cannot_leak_through_public_discovery_or_direct_links(api, db):
    assert api.get("/games").json()["total"] == 1
    for path in ("/games/1", "/games/1/reviews", "/reviews/11", "/reviews/11/comments"):
        assert api.get(path).status_code == 404
        assert api.get(path, headers=auth_headers(api.store, 2)).status_code == 404
    for path in ("/feed", "/users/1"):
        response = api.get(path)
        assert response.status_code == 200
        assert "Synthetic suspect" not in response.text
    public = api.get("/users/1").json()
    assert public["favorites"] == [] and public["room"]["playing"] == [] and public["banner_game"] is None
    assert {row["game"]["id"] for row in compute_trending(db)["games"]} == {2}
    assert db.get(Review, 11).body == "Preserve this review"
    assert db.get(Comment, 21).body == "Preserve this comment"
    assert db.query(PlaytimeSnapshot).filter_by(game_id=1).one().playtime_minutes == 120


@pytest.mark.parametrize("path,payload", [("/games/1/reviews", {"rating": 4, "body": "New review"}),
    ("/reviews/11/comments", {"body": "New comment"}), ("/reviews/11/like", None), ("/reviews/11/repost", None)])
def test_quarantine_blocks_new_public_participation(api, path, payload):
    assert api.post(path, json=payload, headers=auth_headers(api.store, 2)).status_code == 404


def test_owner_can_still_read_library_and_own_review(api):
    headers = auth_headers(api.store, 1)
    response = api.get("/me/library", headers=headers)
    assert response.status_code == 200 and "Synthetic suspect" in response.text
    assert api.get("/me/games/1/review", headers=headers).json()["id"] == 11


def test_allowing_a_false_positive_restores_public_routes_and_clears_caches(api, db):
    assert api.get("/games").json()["total"] == 1
    decide(db, 1, "allow", "Critical depiction, not promotion.")
    db.commit()
    asyncio.run(invalidate_discovery(api.store))
    assert api.get("/games").json()["total"] == 2
    assert api.get("/games/1").status_code == 200
    assert api.get("/games/1/reviews").json()[0]["id"] == 11


def test_saved_trends_and_steam_headlines_do_not_bypass_a_new_exclusion(api, db, monkeypatch):
    payload = {"games": [{"game": {"id": 1}}, {"game": {"id": 2}}], "reviews": [{"game": {"id": 1}}]}
    asyncio.run(api.store.set(TRENDING_KEY, json.dumps(payload)))
    filtered = asyncio.run(load_trending(api.store, db))
    assert filtered == {"games": [{"game": {"id": 2}}], "reviews": []}
    monkeypatch.setattr(news, "SessionLocal", lambda: db)
    assert news._without_restricted([{"appid": 10}, {"appid": 20}]) == [{"appid": 20}]


def test_external_search_and_import_cannot_bypass_quarantine_or_expose_private_notes(api, db, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "demo_mode", False)

    class Provider:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def search(self, *args, **kwargs):
            return [igdb.normalize_game({"id": 99, "name": "Synthetic", "summary": "Fight Nazis."})]

        async def import_game(self, *args):
            return (await self.search())[0]

    monkeypatch.setattr(catalog, "IGDBClient", Provider)
    headers = auth_headers(api.store, 2)
    assert api.get("/games/search?q=synthetic", headers=headers).json()["external"] == []
    assert api.post("/games/import", json={"igdb_id": 99}, headers=headers).status_code == 404
    assert db.query(Game).count() == 2
    db.add(GameExternalId(game_id=1, provider="igdb", external_id="99"))
    decide(db, 1, "allow", "Private operator reasoning.")
    db.commit()
    # The saved provider response is rechecked against current operator decisions.
    response = api.get("/games/search?q=synthetic", headers=headers)
    assert response.json()["external"][0]["game_id"] == 1
    assert "Private operator reasoning" not in response.text
    assert "moderation" not in api.get("/games/1").text
    decide(db, 1, "hide", "Confirmed issue.")
    db.commit()
    assert api.get("/games/search?q=synthetic", headers=headers).json()["external"] == []


def test_cli_decision_is_dry_by_default_and_requires_reason(api, db, monkeypatch, capsys):
    from app import catalog_moderation, database
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    monkeypatch.setattr("sys.argv", ["moderation", "decide", "--game-id", "1", "--decision", "allow",
                                    "--reason", "Critical depiction."])
    asyncio.run(catalog_moderation.main())
    assert json.loads(capsys.readouterr().out)["applied"] is False
    assert db.get(Game, 1).excluded and db.get(Game, 1).moderation_override is None
    monkeypatch.setattr("sys.argv", ["moderation", "decide", "--game-id", "1", "--decision", "allow", "--apply"])
    with pytest.raises(SystemExit):
        asyncio.run(catalog_moderation.main())
    assert db.get(Game, 1).moderation_override is None
    monkeypatch.setattr("sys.argv", ["moderation", "status"])
    asyncio.run(catalog_moderation.main())
    assert json.loads(capsys.readouterr().out)["policy_version"] == VERSION
