"""Operator decisions and durable audit progress must survive background refreshes."""
import asyncio
import json

import pytest
from pydantic import SecretStr
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app import catalog_moderation, catalog_sync, database
from app.catalog_moderation import decide
from app.config import settings
from app.igdb_catalog import apply_metadata
from app.models import CatalogRestrictionState, Game, GameExternalId
from app.services import igdb
from tests.security_helpers import MemoryRedis


@pytest.mark.parametrize("decision,original,summary,status,excluded", [
    ("allow", "Original harmless description.", "Fight Nazis in occupied Europe.", "allowed", False),
    ("hide", "A critical story about racism.", "A harmless updated description.", "hidden", True),
])
def test_stale_metadata_session_cannot_undo_operator_decision(db, decision, original, summary, status, excluded):
    game = Game(name="Synthetic historical adventure", summary=original)
    db.add(game)
    db.commit()
    game_id = game.id
    with Session(db.get_bind(), expire_on_commit=False) as stale:
        cached = stale.get(Game, game_id)
        assert cached.moderation_override is None
        decide(db, game_id, decision, "Reviewed the context directly.")
        db.commit()
        apply_metadata(stale, cached, igdb.normalize_game({"id": 51, "name": "Synthetic", "summary": summary + " Updated."}))
        stale.commit()
    db.expire_all()
    saved = db.get(Game, game_id)
    assert saved.moderation_override == decision
    assert saved.moderation_status == status
    assert saved.excluded is excluded
    assert saved.moderation_note == "Reviewed the context directly."


def test_stale_text_refresh_cannot_clear_new_provider_restriction(db):
    game = Game(name="Synthetic game", summary="A story about racism.")
    db.add(game)
    db.commit()
    game_id = game.id
    with Session(db.get_bind(), expire_on_commit=False) as stale:
        cached = stale.get(Game, game_id)
        assert cached.moderation_source is None
        game.moderation_source = "igdb_restricted"
        db.commit()
        cached.summary = "An updated harmless description."
        stale.commit()
    db.expire_all()
    saved = db.get(Game, game_id)
    assert saved.moderation_source == "igdb_restricted"
    assert saved.excluded and saved.moderation_status == "hidden"
    assert saved.moderation_reason == "igdb_restricted"


@pytest.mark.parametrize("field,value", [("name", "Synthetic Nazi story"), ("summary", "A story about racism.")])
def test_stale_unrelated_update_cannot_clear_new_context_match(db, field, value):
    game = Game(name="Synthetic adventure", summary="A harmless description.")
    db.add(game)
    db.commit()
    game_id = game.id
    with Session(db.get_bind(), expire_on_commit=False) as stale:
        cached = stale.get(Game, game_id)
        assert not cached.excluded
        setattr(game, field, value)
        db.commit()
        assert game.excluded
        cached.cover_image_id = "syntheticcover"
        stale.commit()
    db.expire_all()
    saved = db.get(Game, game_id)
    assert getattr(saved, field) == value
    assert saved.cover_image_id == "syntheticcover"
    assert saved.excluded and saved.moderation_status == "review"
    assert saved.moderation_reason == "hate_context"


@pytest.mark.parametrize("decision,initial,status", [("reset", None, "review"), ("allow", "allow", "allowed")])
def test_explicit_same_value_decision_replaces_concurrent_override(db, decision, initial, status):
    game = Game(name="Synthetic game", summary="A critical story about racism.")
    db.add(game)
    db.commit()
    game_id = game.id
    if initial:
        decide(db, game_id, initial, "First review.")
        db.commit()
    with Session(db.get_bind(), expire_on_commit=False) as stale:
        cached = stale.get(Game, game_id)
        assert cached.moderation_override == initial
        decide(db, game_id, "hide", "Another operator reviewed the game.")
        db.commit()
        decide(stale, game_id, decision, "Latest explicit operator decision.")
        stale.commit()
    db.expire_all()
    saved = db.get(Game, game_id)
    assert saved.moderation_override == (None if decision == "reset" else decision)
    assert saved.moderation_status == status
    assert saved.excluded is (decision == "reset")
    assert saved.moderation_note == "Latest explicit operator decision."


def test_moderation_invalidation_does_not_swallow_generation_failure():
    class Store(MemoryRedis):
        async def incr(self, key):
            raise RedisError("Synthetic generation update failure")

    with pytest.raises(RedisError, match="generation update failure"):
        asyncio.run(catalog_moderation.invalidate_discovery(Store()))


@pytest.mark.parametrize("slug,reason", [
    ("sexual-violence", "sexual_violence"), ("rape", "sexual_violence"),
    ("non-consensual-sex", "sexual_violence"), ("nazism", "hate_context"),
    ("white-supremacy", "hate_context"), ("racism", "hate_context"),
])
def test_provider_keyword_only_context_is_quarantined(db, slug, reason):
    details = igdb.normalize_game({"id": 51, "name": "Synthetic adventure",
                                   "keywords": [{"slug": slug}]})
    game = Game(name=details["name"])
    db.add(game)
    apply_metadata(db, game, details)
    db.commit()
    assert game.excluded
    assert game.moderation_status == "review"
    assert game.moderation_reason == reason
    assert game.moderation_source == f"review:{reason}"


def test_failed_provider_page_rolls_back_metadata_and_its_checkpoint(db, monkeypatch):
    game = Game(name="Synthetic adventure", summary="Original description.")
    game.external_ids.append(GameExternalId(provider="igdb", external_id="51"))
    db.add_all([game, CatalogRestrictionState(id=1, phase="metadata", after_id=0)])
    db.commit()
    game_id = game.id
    calls = []

    class Provider:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def catalog_page(self, **params):
            calls.append(params["after_id"])
            if len(calls) == 2:
                raise igdb.IGDBError("Synthetic provider outage")
            return {"games": [igdb.normalize_game({"id": 51, "name": "Synthetic",
                                                    "summary": "A story about racism."})],
                    "excluded_ids": [], "after_id": 51, "complete": False}

    monkeypatch.setattr(settings, "igdb_client_id", "test-client")
    monkeypatch.setattr(settings, "igdb_client_secret", SecretStr("test-secret"))
    monkeypatch.setattr(settings, "igdb_catalog_sync_enabled", True)
    monkeypatch.setattr(catalog_sync, "SessionLocal", lambda **kwargs: db)
    monkeypatch.setattr(catalog_sync, "has_disk_space", lambda db: True)
    monkeypatch.setattr(catalog_sync, "RESTRICT_PAGES", 2)
    monkeypatch.setattr(igdb, "IGDBClient", lambda **kwargs: Provider())
    result = asyncio.run(catalog_sync.exclude_restricted_catalog({"redis": MemoryRedis()}))
    assert result["status"] == "retry" and calls == [0, 51]
    saved = db.get(Game, game_id)
    assert saved.summary == "Original description." and not saved.excluded
    state = db.get(CatalogRestrictionState, 1)
    assert state.phase == "metadata" and state.after_id == 0


@pytest.mark.parametrize("cache_fails", [False, True])
def test_cli_apply_saves_decision_even_if_cache_invalidation_fails(db, monkeypatch, capsys, cache_fails):
    game = Game(name="Synthetic game", summary="A critical story about racism.")
    db.add(game)
    db.commit()
    game_id = game.id

    class Store(MemoryRedis):
        async def __aenter__(self):
            if cache_fails:
                raise RedisError("Synthetic cache outage")
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    monkeypatch.setattr("redis.asyncio.Redis.from_url", lambda *args, **kwargs: Store())
    monkeypatch.setattr("sys.argv", ["moderation", "decide", "--game-id", str(game_id),
                                    "--decision", "allow", "--reason", "Critical depiction.", "--apply"])
    if cache_fails:
        with pytest.raises(SystemExit, match="Saved, but cache refresh failed"):
            asyncio.run(catalog_moderation.main())
    else:
        asyncio.run(catalog_moderation.main())
        assert json.loads(capsys.readouterr().out)["applied"] is True
    saved = db.get(Game, game_id)
    assert saved.moderation_override == "allow" and not saved.excluded


@pytest.mark.parametrize("game_id,reason", [(999, "Reviewed."), (1, "Invalid\x00reason")])
def test_cli_rejects_missing_game_and_nul_reason(db, monkeypatch, game_id, reason):
    db.add(Game(id=1, name="Synthetic safe game"))
    db.commit()
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    monkeypatch.setattr("sys.argv", ["moderation", "decide", "--game-id", str(game_id),
                                    "--decision", "hide", "--reason", reason, "--apply"])
    with pytest.raises(SystemExit) as error:
        asyncio.run(catalog_moderation.main())
    assert error.value.code == 2
    assert not db.get(Game, 1).excluded
